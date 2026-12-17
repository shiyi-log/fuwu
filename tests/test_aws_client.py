"""不访问外网，使用模拟 HTTP 响应验证 AWS 客户端行为。"""

import base64
import json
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
_INSTANCE = {
    "arn": f"arn:aws:lightsail:{_REGION}:{_ACCOUNT}:Instance/abc-123",
    "name": "demo", "state": {"name": "running"}, "publicIpAddress": "1.1.1.1", "blueprintName": "Ubuntu",
}
_TOKEN = "ab" * 16
_CREATE = {
    "name": "demo", "zone": f"{_REGION}a", "blueprint": "ubuntu_24_04", "bundle": "nano_3_0",
    "user_data": "#!/bin/sh\necho private-canary", "token": _TOKEN,
}
_ED25519 = base64.b64encode(b"\0\0\0\x0bssh-ed25519\0\0\0\x20" + bytes(range(32))).decode()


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
             "publicIpAddress": "192.0.2.1", "privateIpAddress": "10.0.0.1", "blueprintName": "Linux",
             "instanceRef": "", "managedToken": ""},
            {"name": "stopped", "state": "", "availabilityZone": "", "bundleId": "",
             "publicIpAddress": "", "privateIpAddress": "", "blueprintName": "", "instanceRef": "", "managedToken": ""},
        ])
        self.assertEqual(client.get_instances.call_args_list, [call(), call(pageToken="next")])
        client.close.assert_called_once()

    def test_only_unique_well_formed_management_tag_is_retained(self):
        client = self.client()
        tag = {"key": "fuwu-id", "value": _TOKEN}
        other = {"key": "other", "value": "private-canary"}
        client.get_instances.return_value = {"instances": [
            {**_INSTANCE, "tags": tags} for tags in (
                [other, tag], [other], None, [tag, tag], [{**tag, "value": "private-canary"}],
            )
        ]}
        rows = aws_client.list_instances(_KEYS, _REGION)
        self.assertEqual([row["managedToken"] for row in rows], [_TOKEN, "", "", "", ""])
        self.assertNotIn("private-canary", str(rows))

    def test_creation_options_filter_by_region_blueprint_and_public_ipv4_with_pagination(self):
        client = self.client()
        client.get_regions.return_value = {"regions": [
            {"name": _REGION, "availabilityZones": [
                {"zoneName": f"{_REGION}b", "state": "available"},
                {"zoneName": f"{_REGION}a", "state": "available"},
                {"zoneName": f"{_REGION}c", "state": "unavailable"},
                {"zoneName": "us-east-1a", "state": "available"},
            ]},
            {"name": "us-east-1", "availabilityZones": [{"zoneName": "us-east-1b", "state": "available"}]},
        ]}
        blueprint = {"blueprintId": "ubuntu_22_04", "name": "Ubuntu", "type": "os", "platform": "LINUX_UNIX",
                     "isActive": True}
        client.get_blueprints.side_effect = [
            {"blueprints": [blueprint, {**blueprint, "blueprintId": "ubuntu_20_04"}], "nextPageToken": "bp"},
            {"blueprints": [{**blueprint, "blueprintId": "ubuntu_24_04"}]},
        ]
        bundle = {"bundleId": "nano_3_0", "name": "Nano", "isActive": True, "price": 5.0,
                  "supportedPlatforms": ["LINUX_UNIX"], "publicIpv4AddressCount": 1}
        client.get_bundles.side_effect = [
            {"bundles": [{**bundle, "bundleId": "micro_3_0", "name": "Micro", "price": 7.0},
                         {**bundle, "supportedPlatforms": ["WINDOWS"]}, {**bundle, "isActive": False},
                         {**bundle, "supportedAppCategories": ["LfR"]}, {**bundle, "publicIpv4AddressCount": 0},
                         {**bundle, "price": float("nan")}, {**bundle, "price": True}], "nextPageToken": "size"},
            {"bundles": [bundle]},
        ]
        self.assertEqual(aws_client.creation_options(_KEYS, _REGION), {
            "zones": [f"{_REGION}a", f"{_REGION}b"],
            "blueprints": [{"id": "ubuntu_24_04", "name": "Ubuntu 24.04 LTS"},
                           {"id": "ubuntu_22_04", "name": "Ubuntu 22.04 LTS"}],
            "bundles": [{"id": "nano_3_0", "name": "Nano", "price": 5.0},
                        {"id": "micro_3_0", "name": "Micro", "price": 7.0}],
        })
        client.get_regions.assert_called_once_with(includeAvailabilityZones=True)
        self.assertEqual(client.get_blueprints.call_args_list, [
            call(includeInactive=False), call(includeInactive=False, pageToken="bp"),
        ])
        self.assertEqual(client.get_bundles.call_args_list, [
            call(includeInactive=False), call(includeInactive=False, pageToken="size"),
        ])
        client.get_blueprints.side_effect = None
        client.get_bundles.side_effect = None
        client.get_blueprints.return_value = {"blueprints": [
            {**blueprint, "isActive": False}, {**blueprint, "type": "app"},
            {**blueprint, "platform": "WINDOWS"}, {**blueprint, "appCategory": "LfR"},
        ]}
        client.get_bundles.return_value = {"bundles": []}
        self.assertEqual(aws_client.creation_options(_KEYS, _REGION)["blueprints"], [])
        client.get_bundles.return_value = {"bundles": [bundle], "nextPageToken": "loop"}
        with self.assertRaises(ReleaseError) as exc:
            aws_client.creation_options(_KEYS, _REGION)
        self.assertEqual(exc.exception.code, "aws_response_invalid")

    def test_default_bundle_uses_current_regular_dual_stack_specs_and_lowest_price(self):
        client = self.client()
        client.get_regions.return_value = {"regions": []}
        client.get_blueprints.return_value = {"blueprints": []}
        regular = {"bundleId": "medium_3_0", "name": "Medium", "instanceType": "medium",
                   "cpuCount": 2, "ramSizeInGb": 4.0, "price": 24, "isActive": True,
                   "supportedPlatforms": ["LINUX_UNIX"], "publicIpv4AddressCount": 1}

        def defaults(*rows):
            client.get_bundles.return_value = {"bundles": list(rows)}
            bundles = aws_client.creation_options(_KEYS, _REGION)["bundles"]
            return [item for item in bundles if item.get("isDefault")]

        special = [
            {**regular, "bundleId": "medium_ipv6_3_0", "publicIpv4AddressCount": 0, "price": 20},
            {**regular, "bundleId": "c_large_1_0", "instanceType": "large", "price": 15},
            {**regular, "bundleId": "medium_hf_1_0", "price": 14},
            {**regular, "bundleId": "medium_4_0", "instanceType": "high_frequency", "price": 12},
            {**regular, "bundleId": "medium_5_0", "ramSizeInGb": 8, "price": 11},
            {**regular, "bundleId": "medium_6_0", "cpuCount": 1, "price": 10},
            {**regular, "bundleId": "medium_7_0", "cpuCount": "2", "price": 9},
        ]
        self.assertEqual(defaults(*special), [])
        alternate = {**regular, "bundleId": "medium_2_0"}
        self.assertEqual(defaults(*special, alternate, regular), [
            {"id": "medium_3_0", "name": "Medium", "cpuCount": 2, "ramSizeInGb": 4.0,
             "price": 24, "isDefault": True}
        ])
        cheaper = {**alternate, "price": 22}
        self.assertEqual(defaults(regular, cheaper)[0]["id"], "medium_2_0")

    def test_create_submits_one_dualstack_instance_and_never_retries(self):
        def reply(request):
            raw = Mock()
            raw.stream.return_value = [b'{"operations":[{"status":"Started"}]}']
            return AWSResponse(request.url, 200, {}, raw)

        self.send.side_effect = reply
        self.assertIsNone(aws_client.create_instance(_KEYS, _REGION, **_CREATE))
        self.send.assert_called_once()
        request = self.send.call_args.args[0]
        self.assertTrue(request.headers["X-Amz-Target"].endswith(b".CreateInstances"))
        self.assertEqual(json.loads(request.body), {
            "instanceNames": ["demo"], "blueprintId": "ubuntu_24_04", "bundleId": "nano_3_0",
            "availabilityZone": f"{_REGION}a", "ipAddressType": "dualstack",
            "userData": _CREATE["user_data"], "tags": [{"key": "fuwu-id", "value": _TOKEN}],
        })
        self.send.reset_mock()
        self.send.side_effect = ReadTimeoutError(endpoint_url="private-canary")
        with self.assertRaises(ReleaseError) as exc:
            aws_client.create_instance(_KEYS, _REGION, **_CREATE)
        self.assertEqual(exc.exception.code, "aws_timeout")
        self.assertIn("避免重复创建", str(exc.exception))
        self.assertNotIn("canary", str(exc.exception))
        self.send.assert_called_once()

    def test_create_rejects_bad_options_and_sanitizes_errors(self):
        client = self.client()
        for changes in ({"zone": "us-east-1a"}, {"token": "wrong"}, {"token": None}, {"blueprint": "ubuntu_20_04"}):
            with self.assertRaises(ReleaseError) as exc:
                aws_client.create_instance(_KEYS, _REGION, **{**_CREATE, **changes})
            self.assertEqual(exc.exception.status, 422)
        client.create_instances.assert_not_called()
        client.create_instances.side_effect = [
            {"operations": [{"status": "Failed", "errorDetails": "private-canary"}]},
            {"operations": []},
            ClientError({"Error": {"Code": "AccessDeniedException", "Message": "private-canary"}}, "CreateInstances"),
        ]
        for code in ("lightsail_create_failed", "aws_response_invalid", "aws_access_denied"):
            with self.assertRaises(ReleaseError) as exc:
                aws_client.create_instance(_KEYS, _REGION, **_CREATE)
            self.assertEqual(exc.exception.code, code)
            self.assertNotIn("GetInstances", str(exc.exception))
            self.assertNotIn("canary", str(exc.exception))
            if code == "aws_access_denied":
                self.assertIn("lightsail:CreateInstances", str(exc.exception))
                self.assertIn("lightsail:TagResource", str(exc.exception))

    def test_host_keys_are_bound_to_exact_name_and_ip_and_ignore_temporary_credentials(self):
        client = self.client()
        key = {"algorithm": "ssh-ed25519", "publicKey": _ED25519}
        details = {"instanceName": "demo", "ipAddress": "1.1.1.1", "protocol": "ssh",
                   "privateKey": "private-canary", "certKey": "temporary-canary", "hostKeys": [key]}
        for host_key in (key, {**key, "publicKey": f"ssh-ed25519 {_ED25519} private-canary\n"},
                         {"publicKey": f"ssh-ed25519 {_ED25519}"}):
            client.get_instance_access_details.return_value = {
                "accessDetails": {**details, "hostKeys": [host_key]},
            }
            self.assertEqual(aws_client.instance_hosts(_KEYS, _REGION, "demo", "1.1.1.1"),
                             f"1.1.1.1 ssh-ed25519 {_ED25519}\n")
            client.get_instance_access_details.assert_called_with(instanceName="demo", protocol="ssh")
        for changes, code in (
            ({"instanceName": "other"}, "lightsail_instance_changed"),
            ({"ipAddress": "1.0.0.1"}, "lightsail_instance_changed"),
            ({"protocol": "rdp"}, "aws_response_invalid"),
            ({"hostKeys": []}, "lightsail_host_keys_unavailable"),
            ({"hostKeys": [{**key, "algorithm": "ssh-rsa"}]}, "lightsail_host_keys_unavailable"),
            ({"hostKeys": [{**key, "publicKey": "not-base64"}]}, "lightsail_host_keys_unavailable"),
            ({"hostKeys": [{**key, "publicKey": f"ssh-ed25519 {_ED25519}\n* ssh-ed25519 {_ED25519}"}]},
             "lightsail_host_keys_unavailable"),
        ):
            client.get_instance_access_details.return_value = {"accessDetails": {**details, **changes}}
            with self.assertRaises(ReleaseError) as exc:
                aws_client.instance_hosts(_KEYS, _REGION, "demo", "1.1.1.1")
            self.assertEqual(exc.exception.code, code)
            self.assertNotIn("canary", str(exc.exception))

    def test_instance_ref_binds_identity_name_and_public_ip_without_exposing_arn(self):
        client = self.client()
        client.get_instances.return_value = {"instances": [
            _INSTANCE, {**_INSTANCE, "privateIpAddress": "10.0.0.1"},
            {**_INSTANCE, "arn": _INSTANCE["arn"].replace("abc-123", "abc-456")},
            {**_INSTANCE, "arn": _INSTANCE["arn"].replace(_ACCOUNT, "123456789013")},
            {**_INSTANCE, "name": "other"}, {**_INSTANCE, "publicIpAddress": "1.0.0.1"},
        ]}
        rows = aws_client.list_instances(_KEYS, _REGION)
        self.assertNotIn("arn", str(rows))
        refs = [row["instanceRef"] for row in rows]
        for value in refs:
            self.assertRegex(value, r"^[a-f0-9]{64}$")
        self.assertEqual(refs[0], refs[1])
        self.assertEqual(len(set(refs)), len(refs) - 1)

    def test_unusable_instances_are_visible_without_deployment_references(self):
        client = self.client()
        changes = [
            {"arn": ""}, {"arn": _INSTANCE["arn"].replace(_REGION, "us-east-1")},
            {"name": ""}, {"state": {"name": "stopped"}}, {"state": None},
            {"blueprintName": "Windows Server 2022"}, {"blueprintId": "windows_server_2019"},
            {"bundleId": "nano_WINDOWS"},
        ]
        changes.extend({"publicIpAddress": address} for address in (
            None, "", "example.org", "127.0.0.1", "10.0.0.1", "169.254.169.254", "100.64.0.1", "192.0.2.1",
            "224.0.0.1", "255.255.255.255", "2001:4860:4860::8888",
        ))
        client.get_instances.return_value = {"instances": [{**_INSTANCE, **change} for change in changes]}
        rows = aws_client.list_instances(_KEYS, _REGION)
        self.assertEqual([row["instanceRef"] for row in rows], [""] * len(changes))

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
