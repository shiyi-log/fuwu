"""AWS 账号身份核验与 Lightsail 实例只读查询。"""

from __future__ import annotations

import os
import re
import time
from contextlib import closing, contextmanager
from typing import Any, Mapping

from botocore.config import Config
from botocore.exceptions import ClientError, ConnectTimeoutError, ReadTimeoutError
from botocore.session import Session

from .errors import ReleaseError

# 只允许 Lightsail 商用区域，端点清单见 https://docs.aws.amazon.com/general/latest/gr/lightsail.html
LIGHTSAIL_REGIONS: tuple[str, ...] = (
    "ap-east-1", "ap-northeast-1", "ap-northeast-2", "ap-south-1",
    "ap-southeast-1", "ap-southeast-2", "ap-southeast-3", "ap-southeast-5",
    "ca-central-1", "eu-central-1", "eu-north-1", "eu-south-2",
    "eu-west-1", "eu-west-2", "eu-west-3", "sa-east-1",
    "us-east-1", "us-east-2", "us-west-2",
)
_MAX_PAGES = 50
_QUERY_SECONDS = 15
_CONFIG = Config(
    connect_timeout=3, read_timeout=5, retries={"total_max_attempts": 1},
    signature_version="v4", ignore_configured_endpoint_urls=True,
)


def _invalid_response() -> ReleaseError:
    return ReleaseError("aws_response_invalid", "AWS 返回的数据不完整，请稍后重试。", 502)


def _timeout() -> ReleaseError:
    return ReleaseError("aws_timeout", "AWS 请求超时，请稍后重试。", 504)


def _request_error(service: str, code: str) -> ReleaseError:
    if code in {"ExpiredToken", "ExpiredTokenException", "RequestExpired"}:
        return ReleaseError("aws_credentials_expired", "AWS 临时凭据已过期，请更新凭据。", 422)
    if code in {"InvalidClientTokenId", "SignatureDoesNotMatch", "InvalidSignatureException",
                "UnrecognizedClientException", "AuthFailure", "InvalidAccessKeyId"}:
        return ReleaseError("aws_credentials_invalid", "AWS 身份验证失败，请核对密钥与临时令牌。", 422)
    if code in {"AccessDenied", "AccessDeniedException", "UnauthorizedOperation", "UnauthenticatedException"}:
        message = ("请检查该账号在所选区域的 lightsail:GetInstances 权限。"
                   if service == "lightsail" else "AWS 拒绝身份核验，请检查账号与区域设置。")
        return ReleaseError("aws_access_denied", message, 403)
    if code in {"Throttling", "ThrottlingException", "TooManyRequestsException", "RequestLimitExceeded"}:
        return ReleaseError("aws_throttled", "AWS 请求过于频繁，请稍后重试。", 429)
    if code in {"RequestTimeout", "RequestTimeoutException"}:
        return _timeout()
    return ReleaseError("aws_unavailable", "AWS 服务暂时不可用，请稍后重试。", 502)


@contextmanager
def _client(service: str, credentials: Mapping[str, str], region: str):
    if region not in LIGHTSAIL_REGIONS:
        raise ReleaseError("aws_region_invalid", "请选择支持 Lightsail 的 AWS 区域。", 422)
    access = credentials.get("accessKeyId")
    secret = credentials.get("secretAccessKey")
    token = credentials.get("sessionToken")
    if not all(isinstance(key, str) and key.strip() for key in (access, secret)):
        raise ReleaseError("aws_credentials_invalid", "请提供完整的 AWS 访问密钥。", 422)
    try:
        # 每个请求使用独立会话，禁止自动采用主机上的默认账号、S3 凭据或自定义端点。
        session = Session()
        config_store = session.get_component("config_store")
        config_store.set_config_variable("profile", None)
        config_store.set_config_variable("config_file", os.devnull)
        config_store.set_config_variable("credentials_file", os.devnull)
        with closing(session.create_client(
            service, region_name=region, endpoint_url=f"https://{service}.{region}.amazonaws.com",
            aws_access_key_id=access, aws_secret_access_key=secret, aws_session_token=token or None,
            config=_CONFIG,
        )) as client:
            yield client
    except ReleaseError:
        raise
    except ClientError as error:
        # SDK 异常可能带有请求数据，接口和审计只能使用固定错误信息。
        raise _request_error(service, error.response.get("Error", {}).get("Code", "")) from None
    except (ConnectTimeoutError, ReadTimeoutError, TimeoutError):
        raise _timeout() from None
    except Exception:
        raise _request_error(service, "") from None


def verify_identity(credentials: Mapping[str, str], region: str) -> dict[str, str]:
    """只返回经 STS 确认的账号 ID 与调用方 ARN。"""
    with _client("sts", credentials, region) as client:
        response = client.get_caller_identity()
    if not isinstance(response, dict):
        raise _invalid_response()
    account, arn = response.get("Account"), response.get("Arn")
    if (not isinstance(account, str) or not re.fullmatch(r"[0-9]{12}", account)
            or not isinstance(arn, str) or len(arn) > 2048
            or not re.fullmatch(rf"arn:aws:(?:iam|sts)::{account}:[!-~]+", arn)):
        raise _invalid_response()
    return {"accountId": account, "arn": arn}


def _text(record: Any, field: str) -> str:
    value = record.get(field) if isinstance(record, dict) else None
    return value if isinstance(value, str) else ""


def _instance(record: Any) -> dict[str, str]:
    if not isinstance(record, dict):
        raise _invalid_response()
    return {
        "name": _text(record, "name"),
        "state": _text(record.get("state"), "name"),
        "publicIpAddress": _text(record, "publicIpAddress"),
        "privateIpAddress": _text(record, "privateIpAddress"),
        "availabilityZone": _text(record.get("location"), "availabilityZone"),
        "blueprintName": _text(record, "blueprintName"),
        "bundleId": _text(record, "bundleId"),
    }


def list_instances(credentials: Mapping[str, str], region: str) -> list[dict[str, str]]:
    """收齐所有分页后才交付结果，避免将不完整列表显示成全量实例。"""
    deadline = time.monotonic() + _QUERY_SECONDS
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    params: dict[str, str] = {}
    with _client("lightsail", credentials, region) as client:
        for _ in range(_MAX_PAGES):
            if time.monotonic() >= deadline:
                raise _timeout()
            response = client.get_instances(**params)
            if not isinstance(response, dict) or not isinstance(response.get("instances"), list):
                raise _invalid_response()
            items.extend(_instance(record) for record in response["instances"])
            token = response.get("nextPageToken")
            if token is None or token == "":
                return items
            if not isinstance(token, str) or token in seen:
                raise _invalid_response()
            seen.add(token)
            params = {"pageToken": token}
    raise ReleaseError("aws_pagination_limit", "Lightsail 结果页数超过查询上限，请联系管理员。", 502)
