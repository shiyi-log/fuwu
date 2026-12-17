"""AWS 账号身份核验与 Lightsail 实例查询、创建和主机身份核对。"""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import math
import os
import re
import time
from contextlib import closing, contextmanager
from typing import Any, Callable, Iterator, Mapping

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
_UBUNTU = {"ubuntu_24_04": "Ubuntu 24.04 LTS", "ubuntu_22_04": "Ubuntu 22.04 LTS"}
_HOST_ALGORITHMS = {"ssh-ed25519", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521", "ssh-rsa"}
_CONFIG = Config(
    connect_timeout=5, read_timeout=9, retries={"total_max_attempts": 1},
    signature_version="v4", ignore_configured_endpoint_urls=True,
)


def _invalid_response() -> ReleaseError:
    return ReleaseError("aws_response_invalid", "AWS 返回的数据不完整，请稍后重试。", 502)


def _timeout() -> ReleaseError:
    return ReleaseError("aws_timeout", "AWS 请求超时，请稍后重试。", 504)


def _request_error(service: str, code: str, operation: str = "") -> ReleaseError:
    if code in {"ExpiredToken", "ExpiredTokenException", "RequestExpired"}:
        return ReleaseError("aws_credentials_expired", "AWS 临时凭据已过期，请更新凭据。", 422)
    if code in {"InvalidClientTokenId", "SignatureDoesNotMatch", "InvalidSignatureException",
                "UnrecognizedClientException", "AuthFailure", "InvalidAccessKeyId"}:
        return ReleaseError("aws_credentials_invalid", "AWS 身份验证失败，请核对密钥与临时令牌。", 422)
    if code in {"AccessDenied", "AccessDeniedException", "UnauthorizedOperation", "UnauthenticatedException"}:
        if service != "lightsail":
            message = "AWS 拒绝身份核验，请检查账号与区域设置。"
        elif operation == "CreateInstances":
            message = "请检查该账号在所选区域的 lightsail:CreateInstances 和 lightsail:TagResource 权限。"
        elif operation in {"GetInstances", "GetRegions", "GetBlueprints", "GetBundles", "GetInstanceAccessDetails"}:
            message = f"请检查该账号在所选区域的 lightsail:{operation} 权限。"
        else:
            message = "请检查该账号在所选区域执行此 Lightsail 操作的权限。"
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
        raise _request_error(service, error.response.get("Error", {}).get("Code", ""), error.operation_name) from None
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


def _public_ipv4(value: str) -> bool:
    if not isinstance(value, str):
        return False
    try:
        address = ipaddress.IPv4Address(value)
    except ValueError:
        return False
    return address.is_global and not address.is_multicast


def _instance_ref(record: dict, region: str, item: dict[str, str]) -> str:
    """将实例身份、名称和连接地址绑定到同一份快照，不向前端返回实例 ARN。"""
    arn = _text(record, "arn")
    name = item["name"]
    if (not re.fullmatch(rf"arn:aws:lightsail:{re.escape(region)}:[0-9]{{12}}:[Ii]nstance/[A-Za-z0-9-]+", arn)
            or not name.strip() or not name.isprintable() or item["state"] != "running"):
        return ""
    if any("windows" in _text(record, key).casefold() for key in ("blueprintId", "blueprintName", "bundleId")):
        return ""
    address = item["publicIpAddress"]
    if not _public_ipv4(address):
        return ""
    return hashlib.sha256(f"{arn}\0{name}\0{address}".encode()).hexdigest()


def _instance(record: Any, region: str) -> dict[str, str]:
    if not isinstance(record, dict):
        raise _invalid_response()
    tags = record.get("tags")
    tokens = [_text(tag, "value") for tag in tags if _text(tag, "key") == "fuwu-id"] if isinstance(tags, list) else []
    item = {
        "name": _text(record, "name"),
        "state": _text(record.get("state"), "name"),
        "publicIpAddress": _text(record, "publicIpAddress"),
        "privateIpAddress": _text(record, "privateIpAddress"),
        "availabilityZone": _text(record.get("location"), "availabilityZone"),
        "blueprintName": _text(record, "blueprintName"),
        "bundleId": _text(record, "bundleId"),
        "managedToken": tokens[0] if len(tokens) == 1 and re.fullmatch(r"[0-9a-f]{32}", tokens[0]) else "",
    }
    item["instanceRef"] = _instance_ref(record, region, item)
    return item


def _rows(response: Any, field: str) -> list[dict]:
    rows = response.get(field) if isinstance(response, dict) else None
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise _invalid_response()
    return rows


def _pages(operation: Callable, field: str, deadline: float, **params: Any) -> Iterator[dict]:
    """复用分页校验，避免重复令牌或超时导致调用方拿到部分结果。"""
    seen: set[str] = set()
    for _ in range(_MAX_PAGES):
        if time.monotonic() >= deadline:
            raise _timeout()
        response = operation(**params)
        yield from _rows(response, field)
        token = response.get("nextPageToken")
        if token is None or token == "":
            return
        if not isinstance(token, str) or token in seen:
            raise _invalid_response()
        seen.add(token)
        params["pageToken"] = token
    raise ReleaseError("aws_pagination_limit", "Lightsail 结果页数超过查询上限，请联系管理员。", 502)


def list_instances(credentials: Mapping[str, str], region: str) -> list[dict[str, str]]:
    """收齐所有分页后才交付结果，避免将不完整列表显示成全量实例。"""
    deadline = time.monotonic() + _QUERY_SECONDS
    with _client("lightsail", credentials, region) as client:
        return [_instance(record, region) for record in _pages(client.get_instances, "instances", deadline)]


def creation_options(credentials: Mapping[str, str], region: str) -> dict[str, list]:
    """在选定区域实时筛选普通 Ubuntu 实例可用的双栈套餐。"""
    deadline = time.monotonic() + _QUERY_SECONDS
    with _client("lightsail", credentials, region) as client:
        regions = _rows(client.get_regions(includeAvailabilityZones=True), "regions")
        zones = sorted({
            zone["zoneName"] for location in regions if location.get("name") == region
            for zone in _rows(location, "availabilityZones")
            if zone.get("state") == "available" and re.fullmatch(rf"{re.escape(region)}[a-z]", _text(zone, "zoneName"))
        })
        ids = {
            _text(row, "blueprintId")
            for row in _pages(client.get_blueprints, "blueprints", deadline, includeInactive=False)
            if row.get("isActive") is True and row.get("type") == "os"
            and row.get("platform") == "LINUX_UNIX" and not row.get("appCategory")
        }
        blueprints = [{"id": key, "name": name} for key, name in _UBUNTU.items() if key in ids]
        bundles = []
        defaults = []
        for row in _pages(client.get_bundles, "bundles", deadline, includeInactive=False):
            key, price, platforms = _text(row, "bundleId"), row.get("price"), row.get("supportedPlatforms")
            if (not key or row.get("isActive") is not True or row.get("supportedAppCategories")
                    or not isinstance(platforms, list) or "LINUX_UNIX" not in platforms
                    or row.get("publicIpv4AddressCount") != 1
                    or type(price) not in (int, float) or not math.isfinite(price) or price <= 0):
                continue
            bundle = {"id": key, "name": _text(row, "name") or key, "price": price}
            cpu, ram = row.get("cpuCount"), row.get("ramSizeInGb")
            if (type(cpu) is int and cpu > 0 and type(ram) in (int, float) and math.isfinite(ram) and ram > 0):
                bundle.update(cpuCount=cpu, ramSizeInGb=ram)
                # 通用双栈系列的规格以 AWS 实时数据为准，避免误选同规格的计算优化或高频套餐。
                if (cpu == 2 and ram == 4 and row.get("instanceType") == "medium"
                        and re.fullmatch(r"medium_[0-9]+_[0-9]+", key)):
                    defaults.append(bundle)
            bundles.append(bundle)
    bundles.sort(key=lambda item: (item["price"], item["id"]))
    if defaults:
        min(defaults, key=lambda item: (item["price"], item["id"] != "medium_3_0", item["id"]))["isDefault"] = True
    return {"zones": zones, "blueprints": blueprints, "bundles": bundles}


def create_instance(credentials: Mapping[str, str], region: str, *, name: str, zone: str, blueprint: str,
                    bundle: str, user_data: str, token: str) -> None:
    """只提交一次单台创建请求，后续按实例标签确认实际创建结果。"""
    if (not all(isinstance(value, str) and value.strip() for value in (name, zone, region, blueprint, bundle, token))
            or not re.fullmatch(r"[0-9a-f]{32}", token) or blueprint not in _UBUNTU
            or not re.fullmatch(rf"{re.escape(region)}[a-z]", zone)):
        raise ReleaseError("invalid_lightsail_options", "请检查 Lightsail 实例创建参数。", 422)
    try:
        with _client("lightsail", credentials, region) as client:
            response = client.create_instances(
                instanceNames=[name], availabilityZone=zone, blueprintId=blueprint, bundleId=bundle,
                userData=user_data, ipAddressType="dualstack", tags=[{"key": "fuwu-id", "value": token}],
            )
        operations = _rows(response, "operations")
        if not operations:
            raise _invalid_response()
    except ReleaseError as error:
        if error.status >= 500:
            raise ReleaseError(error.code, "无法确认创建结果，请先在 Lightsail 核对实例，避免重复创建。", error.status) from None
        raise
    if any(row.get("status") == "Failed" or row.get("errorCode") for row in operations):
        raise ReleaseError("lightsail_create_failed", "Lightsail 未能创建实例，请在 AWS 控制台核对结果。", 502)


def _host_key(record: Any) -> str:
    algorithm = _text(record, "algorithm")
    value = _text(record, "publicKey").strip()
    if not value or not value.isprintable():
        return ""
    # AWS 可能返回 OpenSSH 公钥整行，也可能只返回公钥编码。丢弃注释并核对公钥中的算法名。
    parts = value.split()
    if not algorithm and len(parts) > 1:
        algorithm = parts[0]
    if algorithm not in _HOST_ALGORITHMS:
        return ""
    if len(parts) == 1:
        encoded = parts[0]
    elif parts[0] == algorithm:
        encoded = parts[1]
    else:
        return ""
    try:
        raw = base64.b64decode(encoded, validate=True)
    except ValueError:
        return ""
    header = len(algorithm).to_bytes(4, "big") + algorithm.encode()
    if not raw.startswith(header) or len(raw) <= len(header) + 4:
        return ""
    return f"{algorithm} {encoded}"


def instance_hosts(credentials: Mapping[str, str], region: str, name: str, host: str) -> str:
    """仅取与所选实例匹配的 SSH 主机公钥，不保存或返回 AWS 临时登录凭据。"""
    with _client("lightsail", credentials, region) as client:
        response = client.get_instance_access_details(instanceName=name, protocol="ssh")
    details = response.get("accessDetails") if isinstance(response, dict) else None
    if not isinstance(details, dict) or details.get("protocol", "ssh") != "ssh":
        raise _invalid_response()
    if details.get("instanceName") != name or details.get("ipAddress") != host or not _public_ipv4(host):
        raise ReleaseError("lightsail_instance_changed", "实例名称或地址已变化，请刷新实例列表。", 409)
    keys = details.get("hostKeys")
    lines = [f"{host} {key}\n" for row in keys if (key := _host_key(row))] if isinstance(keys, list) else []
    if not lines:
        raise ReleaseError("lightsail_host_keys_unavailable", "Lightsail 尚未提供有效的 SSH 主机公钥，请稍后重试。", 409)
    return "".join(lines)
