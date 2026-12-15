"""不访问外网，使用模拟 HTTP 响应验证 AWS 客户端行为。"""

import os
import unittest
from unittest.mock import Mock, call, patch

from botocore.awsrequest import AWSResponse
from botocore.exceptions import ClientError, ReadTimeoutError

from fuwu_service import aws_client
from fuwu_service.errors import ReleaseError

_KEYS = {"accessKeyId": "EXAMPLEACCESS", "secretAccessKey": "private-canary", "sessionToken": "temporary-canary"}
_ACCOUNT = "123456789012"
_ARN = f"arn:aws:sts::{_ACCOUNT}:assumed-role/readonly/session"
_REGION = "ap-southeast-1"


class AwsClientTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {
            "AWS_EC2_METADATA_DISABLED": "true",
            "AWS_CONFIG_FILE": os.devnull,
            "AWS_SHARED_CREDENTIALS_FILE": os.devnull,
            "AWS_PROFILE": "unused",
            "AWS_ACCESS_KEY_ID": "environment-access",
            "AWS_SECRET_ACCESS_KEY": "environment-secret",
            "AWS_SESSION_TOKEN": "environment-session",
            "AWS_ENDPOINT_URL": "https://unused.invalid",
            "AWS_ENDPOINT_URL_LIGHTSAIL": "https://unused.invalid",
        }, clear=True))
        self.send = self.enterContext(patch("botocore.httpsession.URLLib3Session.send"))
        self.send.side_effect = AssertionError("不应发送真实 AWS 请求")

    def client(self):
        session = self.enterContext(patch.object(aws_client, "Session"))
        return session.return_value.create_client.return_value

    def test_sdk_uses_only_selected_regional_endpoints_and_explicit_credentials(self):
        def reply(request):
            raw = Mock()
            if request.url.startswith("https://sts."):
                body = (f"<GetCallerIdentityResponse><GetCallerIdentityResult><Account>{_ACCOUNT}</Account>"
                        f"<Arn>{_ARN}</Arn></GetCallerIdentityResult></GetCallerIdentityResponse>").encode()
            else:
                body = b'{"instances":[]}'
            raw.stream.return_value = [body]
            return AWSResponse(request.url, 200, {}, raw)

        self.send.side_effect = reply
        self.assertEqual(aws_client.verify_identity(_KEYS, _REGION), {"accountId": _ACCOUNT, "arn": _ARN})
        self.assertEqual(aws_client.list_instances({
            "accessKeyId": "OTHERACCESS", "secretAccessKey": "other-canary",
        }, "eu-south-2"), [])
        self.assertEqual(self.send.call_count, 2)
        sts, lightsail = [item.args[0] for item in self.send.call_args_list]
        self.assertEqual(sts.url, f"https://sts.{_REGION}.amazonaws.com/")
        self.assertIn(b"Credential=EXAMPLEACCESS/", sts.headers["Authorization"])
        self.assertEqual(sts.headers["X-Amz-Security-Token"], b"temporary-canary")
        self.assertEqual(lightsail.url, "https://lightsail.eu-south-2.amazonaws.com/")
        self.assertIn(b"Credential=OTHERACCESS/", lightsail.headers["Authorization"])
        self.assertNotIn("X-Amz-Security-Token", lightsail.headers)
        self.assertTrue(lightsail.headers["X-Amz-Target"].endswith(b".GetInstances"))

    def test_rejects_unknown_region_or_incomplete_credentials_without_fallback(self):
        self.assertEqual(len(set(aws_client.LIGHTSAIL_REGIONS)), 19)
        for operation in (aws_client.verify_identity, aws_client.list_instances):
            for credentials, region, code in (
                (_KEYS, "ap-east-1.invalid", "aws_region_invalid"), (_KEYS, "", "aws_region_invalid"),
                ({}, _REGION, "aws_credentials_invalid"), ({"secretAccessKey": "only"}, _REGION, "aws_credentials_invalid"),
            ):
                with self.subTest(operation=operation.__name__, region=region), self.assertRaises(ReleaseError) as exc:
                    operation(credentials, region)
                self.assertEqual((exc.exception.status, exc.exception.code), (422, code))
        self.send.assert_not_called()

    def test_rejects_inconsistent_sts_identity(self):
        client = self.client()
        for result in (None, {}, {"Account": "123", "Arn": _ARN},
                       {"Account": "111122223333", "Arn": _ARN}, {"Account": _ACCOUNT, "Arn": "private-canary"}):
            client.get_caller_identity.return_value = result
            with self.assertRaises(ReleaseError) as exc:
                aws_client.verify_identity(_KEYS, _REGION)
            self.assertEqual(exc.exception.code, "aws_response_invalid")
            self.assertNotIn("canary", str(exc.exception))

    def test_pagination_returns_only_public_fields(self):
        client = self.client()
        client.get_instances.side_effect = [
            {"instances": [{"name": "demo", "state": {"name": "running", "code": 16},
                            "location": {"availabilityZone": "ap-southeast-1a"}, "bundleId": "nano",
                            "publicIpAddress": "192.0.2.1", "privateIpAddress": "10.0.0.1",
                            "blueprintName": "Linux", "tags": [{"key": "note", "value": "private-canary"}]}],
             "nextPageToken": "next"},
            {"instances": [{"name": "stopped", "location": None, "state": None}]},
        ]
        self.assertEqual(aws_client.list_instances(_KEYS, _REGION), [
            {"name": "demo", "state": "running", "availabilityZone": "ap-southeast-1a", "bundleId": "nano",
             "publicIpAddress": "192.0.2.1", "privateIpAddress": "10.0.0.1", "blueprintName": "Linux"},
            {"name": "stopped", "state": "", "availabilityZone": "", "bundleId": "",
             "publicIpAddress": "", "privateIpAddress": "", "blueprintName": ""},
        ])
        self.assertEqual(client.get_instances.call_args_list, [call(), call(pageToken="next")])
        client.close.assert_called_once()

    def test_bad_pages_never_return_partial_results(self):
        client = self.client()
        first = {"instances": [{"name": "demo"}], "nextPageToken": "one"}
        for page in (first, {}, {"instances": {}}, {"instances": [None]}, {"instances": [], "nextPageToken": 1}):
            client.get_instances.side_effect = [first, page]
            with self.assertRaises(ReleaseError) as exc:
                aws_client.list_instances(_KEYS, _REGION)
            self.assertEqual(exc.exception.code, "aws_response_invalid")
        with patch.object(aws_client, "_MAX_PAGES", 1):
            client.get_instances.side_effect = [first]
            with self.assertRaises(ReleaseError) as exc:
                aws_client.list_instances(_KEYS, _REGION)
            self.assertEqual(exc.exception.code, "aws_pagination_limit")
        with patch.object(aws_client, "time") as clock:
            clock.monotonic.side_effect = [0, 1, 60]
            client.get_instances.side_effect = [first]
            with self.assertRaises(ReleaseError) as exc:
                aws_client.list_instances(_KEYS, _REGION)
            self.assertEqual(exc.exception.code, "aws_timeout")

    def test_sdk_errors_are_sanitized(self):
        client = self.client()
        for code, expected, status in (
            ("AccessDeniedException", "aws_access_denied", 403), ("ThrottlingException", "aws_throttled", 429),
            ("SignatureDoesNotMatch", "aws_credentials_invalid", 422), ("ExpiredToken", "aws_credentials_expired", 422),
            ("RequestTimeout", "aws_timeout", 504), ("Unknown", "aws_unavailable", 502),
        ):
            client.get_instances.side_effect = ClientError(
                {"Error": {"Code": code, "Message": "private-canary"}}, "GetInstances",
            )
            with self.subTest(code=code), self.assertRaises(ReleaseError) as exc:
                aws_client.list_instances(_KEYS, _REGION)
            self.assertEqual((exc.exception.code, exc.exception.status), (expected, status))
            self.assertNotIn("canary", str(exc.exception))
        for error, status in ((ReadTimeoutError(endpoint_url="private-canary"), 504), (OSError("private-canary"), 502)):
            client.get_caller_identity.side_effect = error
            with self.assertRaises(ReleaseError) as exc:
                aws_client.verify_identity(_KEYS, _REGION)
            self.assertEqual(exc.exception.status, status)
            self.assertNotIn("canary", str(exc.exception))
