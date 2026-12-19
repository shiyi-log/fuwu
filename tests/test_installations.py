"""走真实发布、任务表、机器绑定与后台调度，只替换 AWS 网络和 SSH 边界。"""

import base64
import gzip
import hashlib
import json
import os
import re
import secrets
import subprocess
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from fuwu_service import aws_accounts, aws_client, installations, install_transport, managed_servers
from fuwu_service.core import MemoryObjectStore, ReleaseError, ReleaseService, SQLiteRepository, safe_digest


class InstallationFlow(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.config = root / "install-profiles.json"
        self.enterContext(patch.dict(os.environ, {
            "FUWU_AWS_ACCOUNTS_DIR": str(root / "aws"),
            "FUWU_INSTALL_PROFILES": str(self.config),
            "FUWU_RELEASE_SYNC_DIR": str(root / "locks"),
        }))
        repo = SQLiteRepository(root / "releases.db")
        self.addCleanup(repo.conn.close)
        self.service = ReleaseService(repo, MemoryObjectStore(), staging_dir=root / "staging")
        self.region = "ap-southeast-1"
        self.enterContext(patch.object(aws_client, "verify_identity", return_value={
            "accountId": "123456789012", "arn": "arn:aws:iam::123456789012:user/demo"}))
        self.account = aws_accounts.save_account({
            "name": "模拟账号", "region": self.region, "accessKeyId": "DUMMY" + "X" * 15, "secretAccessKey": "mock-key-" * 4,
        })["id"]
        self.options = self.enterContext(patch.object(aws_client, "creation_options", return_value={
            "zones": [self.region + "a"], "blueprints": [{"id": "ubuntu_24_04"}],
            "bundles": [{"id": "medium", "price": 12.0}],
        }))
        self.machines = []
        self.create = self.enterContext(patch.object(aws_client, "create_instance", side_effect=self.provision))
        self.enterContext(patch.object(aws_client, "list_instances", side_effect=lambda *_: [dict(m) for m in self.machines]))
        self.enterContext(patch.object(aws_client, "instance_hosts", return_value="1.1.1.1 ssh-ed25519 mock\n"))
        self.enterContext(patch.object(managed_servers, "login_ready", return_value=True))
        self.probe = self.enterContext(patch.object(install_transport, "probe", return_value="free"))
        self.install = self.enterContext(patch.object(install_transport, "install", side_effect=self.receive))
        self.profiles = {}
        for project, port, script in (("heyue", 2222, "heyue-nile.sh"), ("tron", 18080, "tron.sh")):
            content = project.encode()
            name = f"{project}-python-1.2.3.tar.gz"
            digest = safe_digest(content)
            directory = self.service.staging_dir / project
            directory.mkdir()
            (directory / name).write_bytes(content)
            (directory / "SHA256SUMS").write_text(f"{digest}  {name}\n")
            (directory / "manifest.json").write_text(json.dumps({
                "schemaVersion": 1, "repository": "shiyi-log/" + project, "version": "1.2.3", "tag": "v1.2.3",
                "revision": "b" * 40, "releaseId": port, "draft": False, "prerelease": False,
                "assets": {"python": [{"name": name, "path": name, "sha256": digest, "size": len(content)}]},
            }))
            repo.ensure_project(project, repository="shiyi-log/" + project)
            self.service.publish({"project": project, "channel": "stable", "version": "1.2.3", "staging_ref": project},
                                 actor="tester", request_id="publish-" + project)
            self.profiles[project] = {
                "repository": "shiyi-log/" + project, "channel": "stable", "version": "1.2.3", "revision": "b" * 40,
                "name": project, "install": script, "port": port, "healthPath": "/api/health" if project == "heyue" else "/",
                "root": "/opt/" + project, "artifact": name, "size": len(content), "sha256": digest,
            }
        self.config.write_text(json.dumps(self.profiles))
        self.config.chmod(0o600)

    def provision(self, *_args, **params):
        script = params["user_data"]
        self.assertLess(len(script.encode()), 16 * 1024)
        unpacked = gzip.decompress(base64.b64decode(re.search(r"echo '([^']+)'", script)[1])).decode()
        for text in (script, unpacked):
            subprocess.run(["/bin/sh", "-n"], input=text, text=True, check=True)
            self.assertNotIn("PRIVATE KEY", text)
        self.assertIn("fuwu-install/receiver", unpacked)
        self.machines.append({"name": params["name"], "managedToken": params["token"],
                              "publicIpAddress": "1.1.1." + str(len(self.machines) + 1), "state": "running",
                              "instanceRef": hashlib.sha256(params["token"].encode()).hexdigest()})

    def receive(self, target, source, **kwargs):
        self.assertEqual(source.read(), target.project.encode())
        self.assertEqual(kwargs["revision"], "b" * 40)

    def selection(self, project):
        return {"project": project, "accountKey": self.account, "region": self.region, "channel": "stable",
                "version": "1.2.3", "artifact": self.profiles[project]["artifact"]}

    def request(self, project, scope=None):
        body = self.selection(project)
        choice = installations.plan(self.service, body, scope=scope)
        body.update({k: choice[k] for k in ("planId", "action", "serverName", "instanceRef")})
        body["requestId"] = secrets.token_hex(16)
        if body["action"] == "create":
            body.update(zone=self.region + "a", blueprint="ubuntu_24_04", price=12, bundle="medium", confirmBilling=True)
        return body

    def submit(self, body):
        return installations.queue(self.service, body, actor="tester", scope=None)

    def finish(self, job, status="succeeded"):
        for _ in range(250):
            result = installations.list_jobs(self.service, job["project"], job["jobId"])[0]
            if result["status"] not in ("running", "queued"):
                self.assertEqual(result["status"], status, result)
                return result
            time.sleep(0.02)
        self.fail("任务未结束")

    def test_heyue_then_tron_reuses_machine_then_second_heyue_creates_another(self):
        first = self.request("heyue")
        self.assertEqual(first["action"], "create")
        installed = self.finish(self.submit(first))
        self.assertEqual(installed["accessUrl"], "http://127.0.0.1:2222/")
        self.assertEqual(self.submit(first)["jobId"], installed["jobId"])
        self.assertEqual(self.request("tron", ["tron"])["action"], "create")
        second = self.request("tron")
        self.assertEqual(second["action"], "reuse")
        self.assertEqual(second["serverName"], first["serverName"])
        self.finish(self.submit(second))
        self.assertEqual(self.create.call_count, 1)
        third = self.request("heyue")
        self.assertEqual(third["action"], "create")
        self.assertNotEqual(third["serverName"], first["serverName"])
        self.finish(self.submit(third))
        self.assertEqual(self.create.call_count, 2)
        self.assertEqual(self.install.call_count, 3)
        self.assertEqual(len(installations.list_jobs(self.service, "heyue")), 2)
        self.assertEqual(self.request("tron")["serverName"], third["serverName"])

    def test_changed_plan_never_falls_back_to_billing(self):
        self.finish(self.submit(self.request("heyue")))
        reuse = self.request("tron")
        self.probe.return_value = "occupied"
        with self.assertRaisesRegex(ReleaseError, "预览"):
            self.submit(reuse)
        create = self.request("tron")
        self.probe.return_value = "free"
        with self.assertRaisesRegex(ReleaseError, "预览"):
            self.submit(create)
        self.assertEqual(self.create.call_count, 1)

    def test_approved_package_and_charges_checked_before_cloud_write(self):
        body = self.request("tron")
        for changes in ({"confirmBilling": False}, {"blueprint": "ubuntu_22_04"},
                        {"planId": "d"*64}, {"artifact": "unapproved.zip"}, {"price": "12"}):
            with self.subTest(changes=changes), self.assertRaises(ReleaseError):
                self.submit({**body, **changes})
        changed = {**body, "price": 2}
        self.assertEqual(self.finish(self.submit(changed), "failed")["errorCode"], "lightsail_options_changed")
        self.create.assert_not_called()
        self.config.unlink()
        with self.assertRaisesRegex(ReleaseError, "配置"):
            self.request("heyue")

    def test_concurrent_requests_and_idempotency(self):
        self.finish(self.submit(self.request("heyue")))
        other = self.request("tron")
        gate, entered = threading.Event(), threading.Event()

        def hold(*_, **kwargs):
            entered.set()
            gate.wait(8)

        self.install.side_effect = hold
        try:
            with ThreadPoolExecutor(2) as pool:
                jobs = list(pool.map(self.submit, [other, other]))
            self.assertTrue(entered.wait(4))
            self.assertEqual(jobs[0]["jobId"], jobs[1]["jobId"])
            with self.assertRaises(ReleaseError):
                self.submit({**other, "requestId": "1" * 32})
            with self.assertRaises(ReleaseError):
                self.submit({**other, "serverName": "another"})
        finally:
            gate.set()
        self.finish(jobs[0])
        self.assertEqual(self.install.call_count, 2)
        self.assertEqual(self.create.call_count, 1)

    def test_worker_failure_preserves_history_without_auto_retry(self):
        self.install.side_effect = ReleaseError("install_health_failed", "健康检查失败", 502)
        body = self.request("heyue")
        result = self.finish(self.submit(body), "failed")
        self.assertEqual(result["errorCode"], "install_health_failed")
        self.assertNotIn("accessUrl", result)
        self.assertEqual(self.submit(body), result)
        self.create.assert_called_once()
        with self.assertRaises(ReleaseError):
            installations.list_jobs(self.service, "tron", result["jobId"])

    def test_different_projects_cannot_both_create_before_first_host_is_ready(self):
        one = self.request("heyue")
        two = self.request("tron")
        gate, entered = threading.Event(), threading.Event()

        def paused(*args, **kwargs):
            entered.set()
            gate.wait(8)
            self.provision(*args, **kwargs)

        self.create.side_effect = paused
        try:
            first = self.submit(one)
            self.assertTrue(entered.wait(5))
            with self.assertRaises(ReleaseError) as caught:
                self.submit(two)
            self.assertEqual(caught.exception.code, "install_target_busy")
        finally:
            gate.set()
        self.finish(first)
        self.assertEqual(self.request("tron")["action"], "reuse")
        self.create.assert_called_once()

    def manual_target(self):
        from fuwu_service import deployments
        self.finish(self.submit(self.request("heyue")))
        row = {"project": "heyue", "channel": "stable", "accountKey": self.account,
               "region": self.region, "instanceRef": self.machines[0]["instanceRef"], "profileId": "managed"}
        self.enterContext(patch.object(deployments, "load_targets", return_value=[]))
        return deployments.import_lightsail_target(self.service, row, actor="tester", request_id="import")["target"]

    def test_preview_reconciles_interrupted_manual_deployment_before_reuse(self):
        from fuwu_service import deployments
        target = self.manual_target()
        machine = installations.machine_key(self.machines[0]["managedToken"])
        with self.service.repository.atomic():
            self.service.repository.conn.execute("DELETE FROM installation_jobs WHERE machine=?", (machine,))
        body = {"project": "heyue", "channel": "stable", "version": "1.2.3",
                "artifact": self.profiles["heyue"]["artifact"], "targetId": target["id"],
                "requestId": secrets.token_hex(16)}
        with patch.object(deployments._executor, "submit") as submit:
            job = deployments.queue_deployment(self.service, body, actor="tester")
            with submit.call_args.args[-1]:
                with self.assertRaises(ReleaseError) as caught:
                    self.request("tron")
                self.assertEqual(caught.exception.code, "install_target_busy")
            # 模拟进程退出释放锁，直接预览另一项目，不先打开原项目的部署记录。
            self.assertEqual(self.request("tron")["action"], "reuse")
            same_project = installations.plan(self.service, self.selection("heyue"), scope=None)
            self.assertEqual((same_project["action"], same_project["instanceRef"]), ("create", ""))
            saved = self.service.repository.list_deployments("heyue", job["jobId"])[0]
            self.assertEqual((saved["status"], saved["errorCode"]), ("failed", "deploy_worker_lost"))
            submit.assert_called_once()
        self.create.assert_called_once()

    def test_manual_deployment_cannot_run_during_installation_on_same_machine(self):
        from fuwu_service import deployments
        target = self.manual_target()
        entered, gate = threading.Event(), threading.Event()

        def hold(*_, **kwargs):
            entered.set()
            gate.wait(8)

        self.install.side_effect = hold
        try:
            job = self.submit(self.request("tron"))
            self.assertTrue(entered.wait(5))
            with self.assertRaises(ReleaseError) as caught:
                deployments.queue_deployment(self.service, {
                    "project": "heyue", "channel": "stable", "version": "1.2.3",
                    "artifact": self.profiles["heyue"]["artifact"], "targetId": target["id"],
                    "requestId": secrets.token_hex(16),
                }, actor="tester")
            self.assertEqual(caught.exception.code, "deploy_target_busy")
        finally:
            gate.set()
        self.finish(job)

    def test_lost_worker_never_replays_create(self):
        request = self.request("heyue")
        with patch.object(installations._POOL, "submit") as submit:
            job = self.submit(request)
            submit.call_args.args[-1].close()
        result = self.finish(job, "failed")
        self.assertEqual(result["errorCode"], "install_worker_lost")
        self.assertEqual(self.submit(request), result)
        self.create.assert_not_called()

    def test_rule_draft_uses_exact_published_assets_without_granting_permission(self):
        from fuwu_service.install_profiles import draft_profiles
        original = self.config.read_bytes()
        db = Path(self.service.repository.path)
        for project, profile in draft_profiles(db, {"heyue": "1.2.3", "tron": "1.2.3"}).items():
            self.assertEqual(profile["sha256"], safe_digest(project.encode()))
            self.assertEqual(profile["artifact"], self.profiles[project]["artifact"])
        with self.assertRaises(ValueError):
            draft_profiles(db, {"tron": "1.2.4"})
        self.assertEqual(original, self.config.read_bytes())

    def test_legacy_host_notice_and_explicit_fallback_required(self):
        self.finish(self.submit(self.request("heyue")))
        self.probe.return_value = "incompatible"
        plan = installations.plan(self.service, self.selection("tron"), scope=None)
        self.assertEqual(plan["action"], "create")
        self.assertIn("不匹配", plan["notice"])
        self.create.assert_called_once()
        self.probe.side_effect = ReleaseError("install_probe_failed", "探测失败", 502)
        with self.assertRaisesRegex(ReleaseError, "探测失败"):
            self.request("tron")
        self.create.assert_called_once()
