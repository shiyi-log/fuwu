"""在临时目录生成独立部署密钥，所有 AWS 与远端登录均使用本地模拟。"""

import os
import subprocess
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from fuwu_service import aws_accounts, aws_client, deployments, managed_servers, ssh_deploy
from fuwu_service.api import handle_api
from fuwu_service.core import MemoryObjectStore, RBAC, ReleaseError, ReleaseService, SQLiteRepository


class ManagedServerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.aws = self.root / "accounts"
        self.enterContext(patch.dict(os.environ, {
            "FUWU_AWS_ACCOUNTS_DIR": str(self.aws),
            "FUWU_DEPLOY_TARGETS_FILE": str(self.root / "targets.json"),
        }))
        self.admin = self.enterContext(patch("fuwu_service.api.administration_store")).return_value
        self.service = self.new_service()
        self.repo = self.service.repository
        self.repo.ensure_project("demo", repository="owner/demo")
        self.permissions = ["aws.accounts.manage", "release.storage.read", "release.storage.deploy"]
        self.rbac = RBAC({"admin": self.permissions, "other": self.permissions, "aws": self.permissions[:1],
                          "no-aws": self.permissions[1:], "no-read": self.permissions[::2], "no-deploy": self.permissions[:2]})
        self.credentials = {"accessKeyId": "DUMMY" + "X" * 15, "secretAccessKey": "mock-key-" * 4}
        self.verify = self.enterContext(patch.object(aws_client, "verify_identity", return_value={
            "accountId": "123456789012", "arn": "arn:aws:iam::123456789012:user/demo",
        }))
        self.region = "ap-southeast-1"
        self.account = aws_accounts.save_account({**self.credentials, "name": "测试", "region": self.region})["id"]
        self.body = {"region": self.region, "name": "server-01", "project": "demo", "channel": "stable",
                     "blueprint": "ubuntu_24_04", "bundle": "nano_3_0", "zone": self.region + "a",
                     "price": 5, "requestId": "e" * 32}
        self.options = self.enterContext(patch.object(aws_client, "creation_options", return_value={
            "zones": [self.body["zone"]], "blueprints": [{"id": "ubuntu_24_04", "name": "Ubuntu"}],
            "bundles": [{"id": "nano_3_0", "name": "Nano", "price": 5.0}],
        }))
        self.create = self.enterContext(patch.object(aws_client, "create_instance", return_value=None))
        self.instances = self.enterContext(patch.object(aws_client, "list_instances", return_value=[]))
        self.hosts = self.enterContext(patch.object(aws_client, "instance_hosts", return_value="1.1.1.1 ssh-ed25519 mock\n"))
        self.login = self.enterContext(patch.object(managed_servers, "login_ready", return_value=True))
        self.probe = self.enterContext(patch.object(deployments, "login_ready", return_value=True))

    def new_service(self):
        repo = SQLiteRepository(self.root / "release.sqlite3")
        self.addCleanup(repo.conn.close)
        return ReleaseService(repo, MemoryObjectStore(), staging_dir=self.root / "stage")

    def call(self, path="lightsail/servers", *, token="admin", body=None, secure=True, account=None, region=None):
        create = path == "lightsail/servers"
        result = handle_api(
            self.service, self.rbac, method="POST" if create else "GET",
            path=f"/api/aws-accounts/{account or self.account}/{path}",
            authorization="Bearer " + token if token else None, request_secure=secure,
            query={} if create else {"region": region or self.region},
            body=(self.body if body is None else body) if create else {}, request_id="untrusted-header",
        )
        for private in (*self.credentials.values(), "PRIVATE KEY", "managedToken", "untrusted-header", str(self.aws)):
            self.assertNotIn(private, str([result, self.admin.record.call_args, self.repo.list_audit("demo")]))
        return result

    def provision(self):
        self.assertEqual(self.call(), (202, {"name": self.body["name"], "region": self.region, "status": "submitted"}))
        return self.describe()

    def describe(self):
        token = self.create.call_args.kwargs["token"]
        self.item = {
            "name": self.body["name"], "publicIpAddress": "1.1.1.1", "state": "running",
            "managedToken": token, "instanceRef": "d" * 64,
        }
        # 每次模拟云请求都生成新对象，避免把上次的登录状态误当成 AWS 返回值。
        self.instances.side_effect = lambda *_: [self.item.copy()]
        return self.aws / "servers" / token

    def discover(self, **kwargs):
        code, response = self.call("instances", **kwargs)
        self.assertEqual(code, 200, response)
        self.assertNotIn(self.item["managedToken"], str(response))
        return response["items"][0]

    def test_all_permissions_and_project_scope_required(self):
        for path in ("lightsail/options", "lightsail/servers"):
            for token, code in (("", 401), ("no-aws", 403), ("no-read", 403), ("no-deploy", 403)):
                with self.subTest(path=path, token=token):
                    self.assertEqual(self.call(path, token=token)[0], code)
            self.assertEqual(self.call(path, secure=False)[0], 400)
        with patch.object(self.rbac, "require_project", side_effect=ReleaseError("forbidden", "scope", 403)):
            self.assertEqual(self.call()[0], 403)
        self.repo.update_project("demo", {"active": False})
        self.assertEqual(self.call()[0], 404)
        self.options.assert_not_called()
        self.create.assert_not_called()
        self.assertFalse((self.aws / "servers").exists())

    def test_create_only_from_reconfirmed_live_options(self):
        self.assertEqual(self.call("lightsail/options"), (200, self.options.return_value))
        self.options.assert_called_once_with(self.credentials, self.region)
        for change in ({"userData": "ignored"}, {"name": "-bad"}, {"name": "x" * 64},
                       {"requestId": "x"}, {"price": True}, {"zone": []}, {"price": "5"}):
            with self.subTest(change=change):
                self.assertEqual(self.call(body={**self.body, **change})[0], 422)
        self.options.assert_called_once()
        for change in ({"zone": self.region + "b"}, {"bundle": "other"}, {"blueprint": "other"}, {"price": 4.9}):
            with self.subTest(change=change):
                self.assertEqual(self.call(body={**self.body, **change})[1]["code"], "lightsail_options_changed")
        self.assertEqual(self.options.call_count, 5)
        self.create.assert_not_called()
        self.assertEqual(self.repo.list_audit("demo"), [])

    def test_key_is_per_server_never_returned_or_uploaded_and_replay_is_idempotent(self):
        directory = self.provision()
        self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
        private = directory / "identity"
        self.assertEqual(private.stat().st_mode & 0o777, 0o600)
        key = private.read_bytes()
        self.assertIn(b"OPENSSH PRIVATE KEY", key)
        args = self.create.call_args
        self.assertEqual(args.args, (self.credentials, self.region))
        self.assertRegex(args.kwargs["token"], "^[0-9a-f]{32}$")
        script = args.kwargs["user_data"]
        self.assertIn((directory / "identity.pub").read_text().split()[1], script)
        for text in ("PRIVATE KEY", *self.credentials.values()):
            self.assertNotIn(text, script)
            self.assertNotIn(text, (directory / "registration").read_text())
        self.service = self.new_service()
        self.assertEqual(self.call()[0], 202)
        self.assertEqual(self.call(token="other")[1]["code"], "lightsail_create_conflict")
        self.assertEqual(self.call(body={**self.body, "name": "other"})[1]["code"], "lightsail_create_conflict")
        self.create.assert_called_once()
        self.options.assert_called_once()
        self.assertEqual(private.read_bytes(), key)
        audit = self.repo.list_audit("demo")
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0]["event_type"], "lightsail_create_requested")
        self.assertNotIn(directory.name, str(audit))
        self.assertEqual(self.call(body={**self.body, "name": "server-02", "requestId": "a" * 32})[0], 202)
        other = self.aws / "servers" / self.create.call_args.kwargs["token"]
        self.assertNotEqual(directory, other)
        self.assertNotEqual(key, (other / "identity").read_bytes())

    def test_rollback_of_parallel_publication_cannot_erase_creation_audit(self):
        prepared = threading.Event()
        other = self.new_service().repository
        original = managed_servers._generate_key

        def generate(directory):
            result = original(directory)
            prepared.set()
            return result

        def submit(*_args, **_kwargs):
            entries = other.list_audit("demo")
            self.assertEqual([row["event_type"] for row in entries], ["lightsail_create_requested"])

        self.create.side_effect = submit
        with patch.object(managed_servers, "_generate_key", side_effect=generate), ThreadPoolExecutor(1) as pool:
            with self.assertRaisesRegex(RuntimeError, "取消发布"):
                with self.service._mutation_lock, self.repo.atomic():
                    future = pool.submit(self.call)
                    self.assertTrue(prepared.wait(5))
                    self.assertFalse(future.done())
                    raise RuntimeError("取消发布")
            self.assertEqual(future.result(timeout=5)[0], 202)
        self.assertEqual(self.call()[0], 202)
        self.create.assert_called_once()
        self.assertEqual(len(self.repo.list_audit("demo")), 1)

    def test_concurrent_requests_only_submit_once(self):
        barrier = threading.Barrier(2)

        def options(*_):
            barrier.wait(timeout=5)
            return self.options.return_value

        self.options.side_effect = options
        with ThreadPoolExecutor(max_workers=2) as pool:
            codes = sorted(pool.map(lambda _: self.call()[0], range(2)))
        self.assertEqual(codes, [202, 409])
        self.create.assert_called_once()

    def test_ambiguous_submission_retains_credentials_and_never_submits_again(self):
        self.create.side_effect = ReleaseError("aws_timeout", "remote-detail", 504)
        for _ in range(2):
            code, data = self.call()
            self.assertEqual((code, data["code"]), (409, "lightsail_create_uncertain"))
            self.assertNotIn("remote-detail", str(data))
        self.create.assert_called_once()
        directory = self.describe()
        self.assertTrue((directory / "identity").is_file())
        self.assertTrue(self.discover()["loginReady"])
        self.assertEqual(self.login.call_args.args[0].identity_file, directory / "identity")

    def test_rotation_during_preparation_prevents_submission(self):
        def rotate(*_):
            aws_accounts.save_account({**self.credentials, "name": "改名", "region": self.region}, self.account)
            return self.options.return_value

        self.options.side_effect = rotate
        self.assertEqual(self.call()[1]["code"], "lightsail_create_conflict")
        self.create.assert_not_called()

    def test_initial_host_trust_retries_then_pins_and_login_is_rechecked(self):
        directory = self.provision()
        self.hosts.side_effect = ReleaseError("lightsail_host_keys_unavailable", "not ready", 409)
        self.assertFalse(self.discover()["loginReady"])
        self.assertFalse((directory / "known_hosts").exists())
        self.login.assert_not_called()
        self.hosts.side_effect = None
        self.login.return_value = False
        self.assertFalse(self.discover()["loginReady"])
        self.assertEqual(self.hosts.call_count, 2)
        self.hosts.assert_called_with(self.credentials, self.region, "server-01", "1.1.1.1")
        self.login.return_value = True
        self.service = self.new_service()
        result = self.discover()
        self.assertTrue(result["loginReady"])
        self.assertEqual((result["project"], result["channel"]), ("demo", "stable"))
        target = self.login.call_args.args[0]
        self.assertEqual((target.user, target.port), ("fuwudeploy", 22))
        self.assertEqual(target.identity_file, directory / "identity")
        self.assertEqual(target.known_hosts_file.read_text(), self.hosts.return_value)
        self.assertEqual(self.hosts.call_count, 2)
        self.login.reset_mock()
        for change in ({"instanceRef": "e" * 64}, {"publicIpAddress": "1.0.0.1"}, {"instanceRef": ""}):
            with self.subTest(change=change), patch.dict(self.item, change):
                self.assertFalse(self.discover()["loginReady"])
        (directory / "identity").chmod(0o644)
        self.assertFalse(self.discover()["loginReady"])
        self.assertEqual(self.hosts.call_count, 2)
        self.login.assert_not_called()

    def test_discovery_does_not_use_credentials_outside_scope(self):
        self.provision()
        self.assertNotIn("loginReady", self.discover(token="aws"))
        with patch.object(self.rbac, "project_scope", return_value=["other"]):
            self.assertNotIn("project", self.discover())
        self.assertFalse(self.discover(region="us-east-1")["loginReady"])
        self.verify.return_value = {"accountId": "123456789013", "arn": "arn:aws:iam::123456789013:user/other"}
        second = aws_accounts.save_account({**self.credentials, "name": "其他", "region": self.region})["id"]
        self.assertFalse(self.discover(account=second)["loginReady"])
        with patch.dict(self.item, name="different"):
            self.assertFalse(self.discover()["loginReady"])
        self.repo.update_project("demo", {"active": False})
        self.assertNotIn("project", self.discover())
        self.hosts.assert_not_called()
        self.login.assert_not_called()

    def import_server(self, project):
        body = {"project": project, "channel": "stable", "region": self.region, "accountKey": self.account,
                "instanceRef": self.item["instanceRef"], "profileId": "managed"}
        return handle_api(self.service, self.rbac, method="POST", path="/api/deployments/targets/lightsail",
                          query={}, body=body, authorization="Bearer admin",
                          request_secure=True, request_id="untrusted-header")

    def test_import_cannot_use_another_projects_ssh_key(self):
        directory = self.provision()
        self.repo.ensure_project("another", repository="owner/another")
        self.assertEqual(self.import_server("another")[0], 409)
        self.assertFalse((directory / "known_hosts").exists())
        self.hosts.assert_not_called()
        self.login.assert_not_called()

    def test_login_probe_uses_only_the_pinned_key_and_credentials(self):
        directory = self.provision()
        self.assertTrue(self.discover()["loginReady"])
        target = self.login.call_args.args[0]
        with patch.object(ssh_deploy.subprocess, "run") as run:
            run.return_value.returncode = 0
            self.assertTrue(ssh_deploy.login_ready(target))
            command = run.call_args.args[0]
            self.assertEqual(run.call_args.kwargs["cwd"], directory)
            self.assertEqual(command[-3:], ["fuwudeploy", "1.1.1.1", "true"])
            for option in ("StrictHostKeyChecking=yes", "UserKnownHostsFile=./known_hosts",
                           "IdentityAgent=none", "IdentitiesOnly=yes", "./identity"):
                self.assertIn(option, command)
            run.return_value.returncode = 255
            self.assertFalse(ssh_deploy.login_ready(target))
            run.side_effect = subprocess.TimeoutExpired(command, 6)
            self.assertFalse(ssh_deploy.login_ready(target))

    def test_import_reloads_managed_key_and_login_controls_inventory(self):
        directory = self.provision()
        code, imported = self.import_server("demo")
        self.assertEqual(code, 201, imported)
        self.assertNotIn(directory.name, str(imported))
        service = self.new_service()
        self.assertEqual(deployments.deployment_inventory(service, "demo"), {"items": [imported["target"]]})
        self.assertEqual(self.probe.call_args.args[0].identity_file, directory / "identity")
        self.probe.return_value = False
        failed = {"items": [], "unavailable": [imported["target"]]}
        self.assertEqual(deployments.deployment_inventory(service, "demo"), failed)
        aws_accounts.remove_account(self.account)
        self.probe.reset_mock()
        self.assertEqual(deployments.deployment_inventory(service, "demo"), failed)
        self.probe.assert_not_called()
