"""AWS 账号管理的离线接口、持久化和并发回归。"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fuwu_service import aws_accounts, aws_client
from fuwu_service.accounts import ROLE_CATALOG
from fuwu_service.api import handle_api
from fuwu_service.core import MemoryObjectStore, RBAC, ReleaseError, ReleaseService, SQLiteRepository


class AwsAccountTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.directory = self.root / "aws"
        self.file = self.directory / "accounts.json"
        self.enterContext(patch.dict(os.environ, {"FUWU_AWS_ACCOUNTS_DIR": str(self.directory)}))
        self.admin = self.enterContext(patch("fuwu_service.api.administration_store")).return_value
        self.identity = {"accountId": "123456789012", "arn": "arn:aws:iam::123456789012:user/mock"}
        self.verify = self.enterContext(patch.object(aws_client, "verify_identity", return_value=self.identity))
        self.instances = self.enterContext(patch.object(aws_client, "list_instances", return_value=[]))
        self.store = MemoryObjectStore()
        self.service = ReleaseService(SQLiteRepository(), self.store, staging_dir=self.root / "stage")
        self.addCleanup(self.service.repository.conn.close)
        self.rbac = RBAC({"admin": ["aws.accounts.manage"], "staff": ["settings.manage", "release.storage.deploy"]})
        self.fields = {"name": "测试", "region": "ap-northeast-1"}
        self.credentials = {"accessKeyId": "DUMMY" + "X" * 15, "secretAccessKey": "s" * 40, "sessionToken": "t" * 120}

    def call(self, method="GET", suffix="", *, body=None, query=None, token="admin", secure=True):
        status, response = handle_api(self.service, self.rbac, method=method, path="/api/aws-accounts" + suffix,
                                     authorization="Bearer " + token if token else None, query=query or {},
                                     body=body or {}, request_id="caller-data", request_secure=secure)
        for text in (*self.credentials.values(), "caller-data"):
            self.assertNotIn(text, json.dumps(response))
            self.assertNotIn(text, str(self.admin.record.call_args))
        return status, response

    def create(self, **changes):
        status, data = self.call("POST", body={**self.fields, **self.credentials, **changes})
        self.assertEqual(status, 201, data)
        return data

    def test_scope_and_transport(self):
        self.assertIn("aws.accounts.manage", ROLE_CATALOG["superadmin"]["permissions"])
        self.assertNotIn("aws.accounts.manage", ROLE_CATALOG["release-manager"]["permissions"])
        key = "/" + "a" * 32
        for method, suffix in (("GET", ""), ("POST", ""), ("PATCH", key), ("POST", key + "/verify"),
                               ("GET", key + "/instances"), ("DELETE", key)):
            with self.subTest(method=method, suffix=suffix):
                self.assertEqual(self.call(method, suffix, token="")[0], 401)
                self.assertEqual(self.call(method, suffix, token="staff")[0], 403)
                self.assertEqual(self.call(method, suffix, secure=False)[0], 400)
        self.assertEqual(self.call("DELETE")[0], 405)
        self.assertEqual(self.call("GET", key)[0], 405)
        self.assertEqual(self.call("DELETE", key, body={"secret": "invalid"})[0], 422)
        self.assertEqual(self.call("GET", key + "/instances", query={"endpoint": "invalid"})[0], 422)
        self.verify.assert_not_called()
        self.instances.assert_not_called()
        self.assertFalse(self.directory.exists())

    def test_lifecycle_and_region_isolation(self):
        status, empty = self.call()
        self.assertEqual((status, empty["items"]), (200, []))
        self.assertIn("ap-east-1", empty["regions"])
        first = self.create()
        self.assertEqual(first["accountId"], self.identity["accountId"])
        self.assertTrue(first["temporary"])
        self.assertEqual(self.directory.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)
        new_credentials = {"accessKeyId": "B" * 20, "secretAccessKey": "z" * 40}
        self.verify.return_value = {"accountId": "123456789013", "arn": "arn:aws:iam::123456789013:user/test"}
        second = self.create(name="其他", **new_credentials, sessionToken="")
        self.assertFalse(second["temporary"])
        self.assertEqual(self.call()[1]["items"], [first, second])
        self.instances.return_value = [{"name": "demo"}]
        url = "/" + second["id"] + "/instances"
        self.assertEqual(self.call("GET", url, query={"region": "us-east-1"}), (200, {"items": [{"name": "demo"}]}))
        self.instances.assert_called_once_with(new_credentials, "us-east-1")
        self.assertEqual(self.call("GET", url, query={"region": "unknown"})[0], 422)
        self.instances.assert_called_once()
        self.verify.return_value = self.identity
        key = "/" + first["id"]
        self.assertEqual(self.call("PATCH", key, body={"name": "修改", "region": "us-east-2"})[0], 200)
        self.verify.assert_called_with(self.credentials, "us-east-2")
        edited = self.call()[1]["items"][0]
        result = self.call("POST", key + "/verify")[1]
        self.assertEqual(result["updatedAt"], edited["updatedAt"])
        self.assertEqual(result["name"], "修改")
        status, rotated = self.call("PATCH", key, body={**self.fields, **new_credentials})
        self.assertEqual(status, 200)
        self.assertFalse(rotated["temporary"])
        self.assertNotIn(self.credentials["sessionToken"], self.file.read_text())
        self.assertEqual(self.call("DELETE", key), (200, {"deleted": True}))
        self.assertEqual(self.call("POST", key + "/verify")[0], 404)
        self.assertEqual(self.call()[1]["items"], [second])
        self.assertIs(self.service.store, self.store)

    def test_validation_rejects_unexpected_fields(self):
        for fields in ({"name": ""}, {"name": []}, {"name": "a" * 65}, {"region": {}}, {"region": "xx-test-1"},
                       {"accessKeyId": "xx"}, {"secretAccessKey": "a\nb"}, {"sessionToken": None},
                       {"endpoint": "untrusted"}, {"requestId": "caller-data"}, {"name": self.credentials["accessKeyId"]}):
            with self.subTest(fields=list(fields)):
                self.assertEqual(self.call("POST", body={**self.fields, **self.credentials, **fields})[0], 422)
        self.verify.assert_not_called()
        self.assertFalse(self.file.exists())

    def test_deployment_rechecks_selected_account_region_and_instance(self):
        first = self.create()["id"]
        self.verify.return_value = {"accountId": "123456789013", "arn": "arn:aws:iam::123456789013:user/test"}
        credentials = {"accessKeyId": "B" * 20, "secretAccessKey": "z" * 40}
        second = self.create(name="其他", **credentials, sessionToken="")["id"]
        region = "us-east-1"
        arn = f"arn:aws:lightsail:{region}:123456789012:Instance/abc-123"
        source = {"arn": arn, "name": "demo", "state": {"name": "running"}, "publicIpAddress": "1.1.1.1"}
        row = aws_client._instance(source, region)
        self.instances.return_value = [row]
        status, data = self.call("GET", f"/{first}/instances", query={"region": region})
        self.assertEqual(status, 200)
        ref = data["items"][0]["instanceRef"]
        self.assertEqual(aws_accounts.deployment_instance(first, region, ref), row)
        self.assertEqual(self.instances.call_count, 2)
        self.instances.assert_called_with(self.credentials, region)
        for key, selected_region, current in (
            (first, region, []), (first, region, [row, row]),
            (first, region, [aws_client._instance({**source, "arn": arn.replace("abc-123", "abc-456")}, region)]),
            (first, region, [aws_client._instance({**source, "publicIpAddress": "1.0.0.1"}, region)]),
            (first, region, [aws_client._instance({**source, "state": {"name": "stopped"}}, region)]),
            (first, "us-east-2", []),
            (second, region, [aws_client._instance({**source, "arn": arn.replace("9012", "9013")}, region)]),
        ):
            self.instances.return_value = current
            with self.subTest(key=key, region=selected_region, current=current), self.assertRaises(ReleaseError) as exc:
                aws_accounts.deployment_instance(key, selected_region, ref)
            self.assertEqual((exc.exception.code, exc.exception.status), ("lightsail_instance_changed", 409))
            self.instances.assert_called_with(credentials if key == second else self.credentials, selected_region)

    def test_deployment_invalid_parameters_and_missing_account_skip_aws(self):
        key = self.create()["id"]
        region = "us-east-1"
        ref = "a" * 64
        for args in ((None, region, ref), ("wrong", region, ref), (key, "unknown", ref),
                     (key, region, ""), (key, region, "A" * 64), (key, region, [])):
            with self.subTest(args=args), self.assertRaises(ReleaseError) as exc:
                aws_accounts.deployment_instance(*args)
            self.assertEqual(exc.exception.status, 422)
        aws_accounts.remove_account(key)
        with self.assertRaises(ReleaseError) as exc:
            aws_accounts.deployment_instance(key, region, ref)
        self.assertEqual((exc.exception.code, exc.exception.status), ("aws_account_not_found", 404))
        self.instances.assert_not_called()

    def test_bad_replacement_does_not_change_existing_file(self):
        key = "/" + self.create()["id"]
        before = self.file.read_bytes()
        self.assertEqual(self.call("PATCH", key, body={**self.fields, "sessionToken": "replacement"})[0], 422)
        self.assertEqual(self.call("POST", body={**self.fields, **self.credentials})[0], 409)
        self.verify.return_value = {**self.identity, "accountId": "000000000000"}
        self.assertEqual(self.call("PATCH", key, body={**self.fields, **self.credentials})[1]["code"], "aws_account_mismatch")
        self.verify.side_effect = ReleaseError("aws_credentials_invalid", "验证失败", 422)
        self.assertEqual(self.call("PATCH", key, body={**self.fields, **self.credentials})[0], 422)
        self.assertEqual(self.call("POST", key + "/verify")[0], 422)
        self.assertEqual(before, self.file.read_bytes())

    def test_concurrent_delete_during_sts_verification_is_not_reverted(self):
        key = "/" + self.create()["id"]

        def delete_while_waiting(*_):
            aws_accounts.remove_account(key[1:])
            return self.identity

        self.verify.side_effect = delete_while_waiting
        self.assertEqual(self.call("POST", key + "/verify")[1]["code"], "aws_account_conflict")
        self.assertEqual(self.call()[1]["items"], [])

    def test_unreadable_storage_and_atomic_failure(self):
        key = "/" + self.create()["id"]
        original = self.file.read_bytes()
        with patch("fuwu_service.aws_accounts.os.replace", side_effect=OSError("private-data")):
            self.assertEqual(self.call("DELETE", key)[0], 503)
        self.assertEqual(self.file.read_bytes(), original)
        self.assertEqual(list(self.directory.iterdir()), [self.file])
        self.file.chmod(0o644)
        self.assertEqual(self.call()[0], 503)
        self.file.chmod(0o600)
        self.file.write_text("{")
        self.assertEqual(self.call()[0], 503)
        self.file.rename(self.directory / "other")
        self.file.symlink_to("other")
        self.assertEqual(self.call()[0], 503)
        self.directory.rename(self.root / "other-dir")
        self.directory.symlink_to(self.root / "other-dir", target_is_directory=True)
        self.assertEqual(self.call()[0], 503)
