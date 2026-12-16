"""使用模拟 AWS 响应和 SSH 连接验证 Lightsail 导入、部署及移除。"""

import json
import os
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from unittest.mock import patch

from fuwu_service import aws_accounts, aws_client, deployments, managed_servers
from fuwu_service.api import handle_api
from fuwu_service.core import RBAC, ReleaseError
from tests import test_deployments


class LightsailImportTests(unittest.TestCase):
    def setUp(self):
        # 复用发行清单、真实 SQLite 事务与部署任务轮询，只隔离外部网络。
        fixture = self.fixture = test_deployments.DeploymentTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.repo = fixture.service.repository
        self.root = fixture.root.resolve()
        self.enterContext(patch.dict(os.environ, {"FUWU_DEPLOY_TARGETS_FILE": str(self.root / "targets.json")}))
        self.profile = {
            "id": "demo-ssh", "name": "演示配置", "project": "demo", "channel": "stable",
            "port": 2222, "user": "demo", "identityFile": "demo.pem", "knownHostsFile": "known_hosts",
        }
        self.profiles = self.root / "profiles.json"
        self.write_profiles(self.profile, {**self.profile, "id": "beta-profile", "channel": "beta"})
        for name in ("demo.pem", "known_hosts"):
            path = self.root / name
            path.write_text("test-only")
            path.chmod(0o600)
        self.body = {"project": "demo", "channel": "stable", "accountKey": "c" * 32, "region": "us-east-1",
                     "instanceRef": "e" * 64, "profileId": "demo-ssh"}
        self.instance = {"name": "demo-1", "publicIpAddress": "192.0.2.10", "instanceRef": self.body["instanceRef"]}
        self.real_lookup = aws_accounts.deployment_instance
        self.lookup = self.enterContext(patch.object(aws_accounts, "deployment_instance", return_value=self.instance))
        self.ready = deployments.login_ready
        permissions = ["release.storage.read", "release.storage.deploy", "aws.accounts.manage"]
        self.rbac = RBAC({"admin": permissions, "staff": permissions[:2], "aws": permissions[2:],
                          "no-read": permissions[1:], "no-deploy": permissions[::2]})

    def write_profiles(self, *rows):
        self.profiles.write_text(json.dumps({"profiles": list(rows)}))
        self.profiles.chmod(0o600)

    def api(self, method="POST", path="/targets/lightsail", *, token="admin", secure=True, body=None, query=None):
        return handle_api(self.fixture.service, self.rbac, method=method, path="/api/deployments" + path,
                          authorization="Bearer " + token, request_secure=secure,
                          body=self.body if method == "POST" and body is None else body or {},
                          query=query or {}, request_id="untrusted-header")

    def create(self):
        status, data = self.api()
        self.assertEqual(status, 201, data)
        self.assertTrue(data["created"])
        return data["target"]

    def remove(self, target, project="demo"):
        return self.api("DELETE", "/targets/" + target["id"], query={"project": project})

    def inventory(self):
        status, data = self.fixture.call("GET", "/targets")
        self.assertEqual(status, 200, data)
        return data

    def deploy(self, target, request="1"):
        job = self.fixture.queue(targetId=target["id"], requestId=request * 32)
        return self.fixture.completed(job)

    def test_permissions_transport_and_project_scope(self):
        for method, path, query in (
            ("GET", "/profiles", {"project": "demo", "channel": "stable"}),
            ("POST", "/targets/lightsail", {}),
            ("DELETE", "/targets/ls-" + "f" * 16, {"project": "demo"}),
        ):
            for token in ("staff", "aws", "no-read", "no-deploy"):
                with self.subTest(path=path, token=token):
                    self.assertEqual(self.api(method, path, token=token, query=query)[0], 403)
            self.assertEqual(self.api(method, path, secure=False, query=query)[0], 400)
            with patch.object(self.rbac, "require_project", side_effect=ReleaseError("forbidden", "scope", 403)):
                self.assertEqual(self.api(method, path, query=query)[0], 403)
        self.lookup.assert_not_called()
        self.ready.assert_not_called()

    def test_no_untrusted_connection_details_or_cross_scope_profiles(self):
        self.assertEqual(self.api("GET", "/profiles", query={"project": "demo", "channel": "stable"}),
                         (200, {"items": [{"id": "demo-ssh", "name": "演示配置"}]}))
        for change, status in (
            ({"host": "192.0.2.20"}, 422), ({"privateKey": "never"}, 422), ({"command": "never"}, 422),
            ({"profileId": []}, 422), ({"channel": "other"}, 422), ({"project": "other"}, 404),
            ({"profileId": "beta-profile"}, 409), ({"profileId": "managed-" + "f" * 32}, 409),
        ):
            with self.subTest(change=change):
                self.assertEqual(self.api(body={**self.body, **change})[0], status)
        self.lookup.assert_not_called()
        self.ready.assert_not_called()
        self.write_profiles({**self.profile, "id": "managed"})
        self.assertEqual(self.api("GET", "/profiles", query={"project": "demo", "channel": "stable"})[0], 503)
        self.fixture.service.update_project("demo", {"active": False}, actor="admin", request_id="disable")
        self.assertEqual(self.api()[0], 404)

    def test_import_deploy_remove_preserves_history_and_redacts_ssh_details(self):
        target = self.create()
        self.assertRegex(target["id"], r"^ls-[a-f0-9]{16}$")
        self.assertEqual(target, {"id": target["id"], "name": "demo-1 · us-east-1", "source": "lightsail",
                                  "project": "demo", "channel": "stable"})
        self.lookup.assert_called_once_with("c" * 32, "us-east-1", "e" * 64, project="demo")
        self.assertEqual(self.inventory(), {"items": [self.fixture.target.public(), target]})
        self.assertEqual(self.api(), (200, {"target": target, "created": False}))
        self.assertEqual(self.fixture.call(body={**self.fixture.body, "targetId": target["id"], "channel": "beta"})[0], 409)
        result = self.deploy(target)
        self.assertEqual(result["status"], "succeeded", result)
        self.assertEqual(self.lookup.call_count, 3)
        self.lookup.assert_called_with("c" * 32, "us-east-1", "e" * 64, project="demo")
        self.fixture.send.assert_called_once()
        transport = self.fixture.send.call_args.args[0]
        self.assertEqual((transport.id, transport.host, transport.port), (target["id"], "192.0.2.10", 2222))
        self.assertEqual(transport.identity_file, self.root / "demo.pem")
        self.assertEqual(self.fixture.send.call_args.kwargs["version"], "1.2.3")
        self.assertEqual(self.remove(target, project="other")[0], 404)
        self.assertEqual(self.remove(target), (200, {"deleted": True}))
        self.assertEqual(self.remove(target)[0], 404)
        self.assertEqual(self.inventory(), {"items": [self.fixture.target.public()]})
        self.assertEqual(self.fixture.call("GET")[1]["items"], [result])
        audit = self.repo.list_audit("demo")
        edits = [item for item in audit if item["event_type"].startswith("lightsail_target_")]
        self.assertEqual([item["event_type"] for item in edits], ["lightsail_target_removed", "lightsail_target_imported"])
        self.assertEqual([item["details"] for item in edits], [{"targetId": target["id"]}] * 2)
        public = str([audit, self.fixture.admin.logs(), result, target])
        for secret in ("192.0.2.10", "demo.pem", "demo-ssh", "known_hosts", "c" * 32, "e" * 64, "untrusted-header"):
            self.assertNotIn(secret, public)

    def test_parallel_import_reuses_target_and_conflicts_do_not_replace_it(self):
        def submit(_):
            return deployments.import_lightsail_target(self.fixture.service, self.body, actor="admin", request_id="test")

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(submit, range(8)))
        self.assertEqual(sum(item["created"] for item in results), 1)
        self.assertEqual(len({item["target"]["id"] for item in results}), 1)
        self.write_profiles(self.profile, {**self.profile, "id": "other"})
        for change in ({"profileId": "other"}, {"accountKey": "d" * 32}, {"instanceRef": "a" * 64}):
            self.assertEqual(self.api(body={**self.body, **change})[1]["code"], "deploy_target_conflict")
        self.assertEqual(len(self.repo.lightsail_targets("demo")), 1)

    def test_inventory_and_import_fail_closed_on_login_or_config_failure(self):
        self.ready.return_value = False
        self.assertEqual(self.api()[1]["code"], "deploy_login_failed")
        self.assertEqual(self.inventory(), {"items": []})
        self.assertEqual(self.repo.lightsail_targets("demo"), [])
        self.ready.return_value = True
        target = self.create()
        self.ready.side_effect = lambda item: item.id != target["id"]
        failed = {"items": [self.fixture.target.public()], "unavailable": [target]}
        self.assertEqual(self.inventory(), failed)
        self.ready.side_effect = None
        self.profiles.unlink()
        self.assertEqual(self.inventory(), failed)
        self.assertEqual(self.fixture.call(body={**self.fixture.body, "targetId": target["id"]})[1]["code"],
                         "deploy_profile_unavailable")
        self.assertEqual(self.remove(target)[0], 200)

    def test_import_rejects_config_changed_during_login(self):
        def change_profile(_):
            self.write_profiles({**self.profile, "user": "changed"})
            return True

        self.ready.side_effect = change_profile
        self.assertEqual(self.api()[1]["code"], "deploy_target_changed")
        self.assertEqual(self.repo.lightsail_targets("demo"), [])

    def test_unfinished_login_checks_never_appear_as_available(self):
        target = self.create()
        with patch.object(deployments, "wait", side_effect=lambda tasks, timeout: (set(), tasks)) as wait:
            self.assertEqual(self.inventory(), {"items": [], "unavailable": [target]})
        self.assertEqual(wait.call_args.kwargs["timeout"], 16)

    def test_static_collision_cannot_redirect_imported_target(self):
        self.fixture.targets.return_value = [replace(self.fixture.target, host=self.instance["publicIpAddress"])]
        self.assertEqual(self.api()[1]["code"], "deploy_target_conflict")
        self.fixture.targets.return_value = []
        target = self.create()
        self.fixture.targets.return_value = [replace(self.fixture.target, id=target["id"])]
        self.assertEqual(self.inventory(), {"items": [], "unavailable": [target]})
        self.assertEqual(self.fixture.call(body={**self.fixture.body, "targetId": target["id"]})[1]["code"],
                         "deploy_target_conflict")
        self.fixture.send.assert_not_called()

    def test_rechecks_instance_and_fails_closed_on_aws_error(self):
        target = self.create()
        self.lookup.return_value = {**self.instance, "publicIpAddress": "192.0.2.20"}
        self.assertEqual(self.deploy(target)["errorCode"], "lightsail_instance_changed")
        self.lookup.side_effect = ReleaseError("lightsail_instance_changed", "changed", 409)
        self.assertEqual(self.deploy(target, "2")["errorCode"], "lightsail_instance_changed")
        self.lookup.side_effect = ReleaseError("aws_account_not_found", "private-detail", 404)
        result = self.deploy(target, "3")
        self.assertEqual(result["errorCode"], "lightsail_verification_failed")
        self.assertNotIn("private-detail", str(result))
        self.fixture.send.assert_not_called()

    def test_removal_during_verification_is_blocked_without_holding_database_lock(self):
        target = self.create()
        entered, resume = threading.Event(), threading.Event()

        def lookup(*args, project):
            self.assertEqual(project, "demo")
            entered.set()
            resume.wait(5)
            return self.instance

        self.lookup.side_effect = lookup
        job = self.fixture.queue(targetId=target["id"])
        try:
            self.assertTrue(entered.wait(5))
            self.assertEqual(self.remove(target)[1]["code"], "deploy_target_busy")
            self.write_profiles({**self.profile, "port": 3030})
        finally:
            resume.set()
        self.assertEqual(self.fixture.completed(job)["errorCode"], "deploy_target_changed")
        self.fixture.send.assert_not_called()
        self.assertEqual(self.remove(target)[0], 200)

    def test_project_scope_is_checked_before_first_host_binding_and_login(self):
        self.lookup.side_effect = self.real_lookup
        self.body["profileId"] = "managed"
        key, region = self.body["accountKey"], self.body["region"]
        account = {"id": key, "accountId": "123456789012", "credentials": {}}
        token = "a" * 32
        directory = self.root / "aws"
        servers = directory / "servers"
        machine = servers / token
        for path in (directory, servers, machine):
            path.mkdir(mode=0o700)
        self.enterContext(patch.dict(os.environ, {"FUWU_AWS_ACCOUNTS_DIR": str(directory)}))
        registration = {"name": self.instance["name"], "accountId": account["accountId"],
                        "region": region, "project": "other", "channel": "stable"}
        (machine / "registration").write_text(json.dumps(registration))
        (machine / "identity").write_text("test-only")
        for path in machine.iterdir():
            path.chmod(0o600)
        self.repo.create_project({"id": "other", "name": "其他项目", "repository": "owner/other"})
        self.enterContext(patch.object(aws_accounts, "_account", return_value=account))
        self.enterContext(patch.object(aws_client, "list_instances",
                                       side_effect=lambda *_: [{**self.instance, "managedToken": token}]))
        hosts = self.enterContext(patch.object(aws_client, "instance_hosts", return_value="test-only"))
        login = self.enterContext(patch.object(managed_servers, "login_ready", return_value=True))

        def list_instance(scope):
            response = aws_accounts.instances(key, region, service=self.fixture.service, scope=scope)
            item = response["items"][0]
            self.assertNotIn("managedToken", item)
            return item

        # 操作者选中获准项目，但云实例实际归属于另一项目。此时不允许触发首次绑定。
        self.assertEqual(self.api()[1]["code"], "deploy_profile_unavailable")
        self.assertFalse(list_instance(["demo"])["loginReady"])
        self.assertFalse(self.real_lookup(key, region, self.body["instanceRef"])["loginReady"])
        self.repo.update_project("other", {"active": False})
        self.assertFalse(list_instance(["other"])["loginReady"])
        self.assertFalse(list_instance(None)["loginReady"])
        hosts.assert_not_called()
        login.assert_not_called()
        self.assertFalse((machine / "known_hosts").exists())
        self.assertFalse((machine / "binding").exists())

        self.repo.update_project("other", {"active": True})
        self.assertTrue(list_instance(["other"])["loginReady"])
        hosts.assert_called_once()
        login.assert_called_once()
        self.assertTrue((machine / "binding").is_file())

    def test_managed_instance_requires_the_bound_project_channel_and_login(self):
        self.body["profileId"] = "managed"
        self.assertEqual(self.api()[1]["code"], "deploy_profile_unavailable")
        managed = {**self.instance, "managed": True, "loginReady": True, "project": "demo",
                   "channel": "stable", "managedToken": "a" * 32}
        for change in ({"project": "other"}, {"channel": "beta"}, {"loginReady": False}, {"managedToken": ""}):
            self.lookup.return_value = {**managed, **change}
            self.assertEqual(self.api()[1]["code"], "deploy_profile_unavailable")
        self.lookup.return_value = managed
        self.assertEqual(self.api(body={**self.body, "profileId": "demo-ssh"})[1]["code"], "deploy_profile_unavailable")

        def bind(row):
            self.assertEqual(row["profileId"], "managed-" + "a" * 32)
            return replace(self.fixture.target, id=row["id"], name=row["name"], host=row["host"])

        with patch("fuwu_service.managed_servers.bind_managed", side_effect=bind):
            target = self.create()
            self.assertEqual(self.inventory()["items"][-1], target)
            self.assertEqual(self.deploy(target)["status"], "succeeded")
            self.lookup.return_value = {**managed, "managedToken": "b" * 32}
            self.assertEqual(self.deploy(target, "2")["errorCode"], "lightsail_instance_changed")
        self.fixture.send.assert_called_once()
        self.assertNotIn("a" * 32, str([self.repo.list_audit(), target, self.fixture.admin.logs()]))
