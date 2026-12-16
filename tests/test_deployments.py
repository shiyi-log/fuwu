"""手动部署的授权、幂等、任务恢复和制品一致性。所有 SSH 发送均替换为本地模拟。"""

import io
import json
import os
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from fuwu_service import deployments
from fuwu_service.accounts import ROLE_CATALOG
from fuwu_service.administration import AdministrationStore
from fuwu_service.api import handle_api
from fuwu_service.core import MemoryObjectStore, RBAC, ReleaseError, ReleaseService, SQLiteRepository, safe_digest
from fuwu_service.ssh_deploy import DeployTarget


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"FUWU_RELEASE_SYNC_DIR": str(self.root / "locks")}))
        self.db = self.root / "state.sqlite3"
        self.service = self.make_service()
        self.admin = AdministrationStore(self.db)
        self.addCleanup(self.admin.conn.close)
        self.enterContext(patch("fuwu_service.api.administration_store", return_value=self.admin))
        self.target = DeployTarget("demo-test", "演示服务器", "demo", "stable", "host.invalid", 22, "demo",
                                   self.root / "identity", self.root / "known_hosts")
        targets = [self.target, replace(self.target, project="other", id="other-test")]
        self.targets = self.enterContext(patch.object(deployments, "load_targets", return_value=targets))
        self.enterContext(patch.object(deployments, "login_ready", return_value=True))
        self.send = self.enterContext(patch.object(deployments, "send_artifact"))
        permissions = ["release.storage.read", "release.storage.deploy"]
        self.rbac = RBAC({"staff": permissions, "operator": permissions, "reader": permissions[:1],
                          "deployer": permissions[1:], "publisher": ["release.storage.publish", permissions[0]]})
        self.body = {"project": "demo", "version": "1.2.3", "channel": "stable", "artifact": "app.tgz",
                     "targetId": "demo-test", "requestId": "1" * 32}
        self.content = b"sample archive"
        digest = safe_digest(self.content)
        staging = self.service.staging_dir / "build"
        staging.mkdir()
        (staging / "app.tgz").write_bytes(self.content)
        (staging / "SHA256SUMS").write_text(f"{digest}  app.tgz\n")
        (staging / "manifest.json").write_text(json.dumps({
            "schemaVersion": 1, "repository": "Owner/Demo", "version": "1.2.3", "tag": "v1.2.3",
            "revision": "b" * 40, "releaseId": 1, "draft": False, "prerelease": False,
            "assets": {"docker": {"path": "app.tgz", "sha256": digest, "size": len(self.content)}},
        }))
        self.publish("stable")

    def make_service(self):
        repo = SQLiteRepository(self.db)
        self.addCleanup(repo.conn.close)
        return ReleaseService(repo, MemoryObjectStore(), staging_dir=self.root / "staging")

    def publish(self, channel):
        self.service.publish({"project": "demo", "channel": channel, "version": "1.2.3", "staging_ref": "build"},
                             actor="tester", request_id="publish-" + channel)

    def call(self, method="POST", suffix="", *, token="staff", project="demo", body=None, secure=True, service=None):
        return handle_api(service or self.service, self.rbac, method=method, path="/api/deployments" + suffix,
                          authorization="Bearer " + token if token else None, query={"project": project},
                          body=(body if body is not None else self.body) if method == "POST" else {},
                          request_id="header-id", request_secure=secure)

    def queue(self, **changes):
        status, data = self.call(body={**self.body, **changes})
        self.assertEqual(status, 202, data)
        return data["job"]

    def completed(self, job):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            status, data = self.call("GET", "/" + job["jobId"])
            self.assertEqual(status, 200, data)
            if data["job"]["status"] in {"succeeded", "failed"}:
                return data["job"]
            time.sleep(0.01)
        self.fail("任务未在预期时间内结束")

    def test_requires_both_permissions_and_project_scope(self):
        for name, role in ROLE_CATALOG.items():
            self.assertEqual("release.storage.deploy" in role["permissions"], name == "superadmin")
        for method, suffix in (("GET", "/targets"), ("GET", ""), ("GET", "/" + "e" * 32), ("POST", "")):
            for token, expected in (("", 401), ("reader", 403), ("publisher", 403), ("deployer", 403)):
                with self.subTest(method=method, suffix=suffix, token=token):
                    self.assertEqual(self.call(method, suffix, token=token)[0], expected)
            with patch.object(self.rbac, "require_project", side_effect=ReleaseError("forbidden", "scope", 403)) as scope:
                self.assertEqual(self.call(method, suffix)[0], 403)
                scope.assert_called_once_with("Bearer staff", "demo")
        self.assertEqual(self.call(secure=False)[0], 400)
        self.assertEqual(self.call("GET", "/targets"), (200, {"items": [self.target.public()]}))
        self.assertEqual(self.call("POST", "/targets")[0], 405)
        self.assertEqual(self.call("GET", project="")[0], 422)
        self.send.assert_not_called()

    def test_rejects_unbound_target_and_unpublished_or_arbitrary_input(self):
        for fields, expected in (
            ({"host": "invalid"}, 422), ({"command": "invalid"}, 422), ({"requestId": 10}, 422),
            ({"requestId": ""}, 422), ({"artifact": "../file"}, 422), ({"artifact": "SHA256SUMS"}, 422),
            ({"artifact": "manifest.json"}, 422), ({"artifact": "missing.tgz"}, 422),
            ({"version": "v1.2.3"}, 422), ({"version": "2.0.0"}, 404), ({"targetId": "other-test"}, 409),
            ({"channel": "beta"}, 409), ({"channel": "other"}, 422),
            ({"channel": []}, 422), ({"channel": {}}, 422),
        ):
            with self.subTest(fields=fields):
                self.assertEqual(self.call(body={**self.body, **fields})[0], expected)
        self.service.update_project("demo", {"active": False}, actor="admin", request_id="disable")
        self.assertEqual(self.call()[0], 404)
        self.assertEqual(self.call("GET", "/targets")[0], 404)
        self.assertEqual(self.call("GET")[1]["items"], [])
        self.send.assert_not_called()

    def test_duplicate_submit_and_concurrent_connections_do_not_double_send(self):
        entered, resume = threading.Event(), threading.Event()
        other = self.make_service()
        observed = []

        def hold(target, source, **params):
            observed.append((target, source.read(), params))
            entered.set()
            resume.wait(5)

        self.send.side_effect = hold
        job = self.queue()
        self.assertEqual(job["status"], "queued")
        try:
            self.assertTrue(entered.wait(5))
            self.assertEqual(self.call(service=other)[1]["job"]["jobId"], job["jobId"])
            active = self.call("GET", service=other)[1]["items"][0]
            self.assertEqual((active["status"], active["progress"]), ("running", 60))
            self.assertEqual(self.call(token="operator")[1]["code"], "idempotency_conflict")
            self.assertEqual(self.call(body={**self.body, "version": "9.0.0"})[1]["code"], "idempotency_conflict")
            status, data = self.call(body={**self.body, "requestId": "2" * 32}, service=other)
            self.assertEqual((status, data["code"]), (409, "deploy_target_busy"))
            self.assertEqual(self.call("GET", "/" + job["jobId"], project="other")[0], 404)
            self.assertEqual(self.call("GET", project="other")[1]["items"], [])
        finally:
            resume.set()
        done = self.completed(job)
        self.assertEqual(done["status"], "succeeded", done)
        self.assertEqual(self.call(service=other)[1]["job"], done)
        self.assertEqual(len(observed), 1)
        self.assertEqual(observed[0][:2], (self.target, self.content))
        self.assertEqual(observed[0][2]["sha256"], safe_digest(self.content))
        audit = [item for item in other.repository.list_audit("demo") if item["event_type"] == "deploy"]
        self.assertEqual([item["details"]["status"] for item in audit], ["succeeded", "queued"])
        self.assertEqual(audit[0]["actor"], done["actor"])

    def test_concurrent_release_and_deployment_views_keep_project_results_separate(self):
        self.completed(self.queue())
        self.service.create_project({"id": "other", "name": "其他", "repository": "owner/other"},
                                    actor="admin", request_id="add-other")

        def load(index):
            project = ("demo", "other")[index % 2]
            route = ("release-storage/status", "release-storage/audit", "releases", "deployments")[index // 2 % 4]
            status, data = handle_api(
                self.service, self.rbac, method="GET", path="/api/" + route, authorization="Bearer staff",
                query={"project": project, "verifyObjects": "false"}, body={}, request_id="simulated",
            )
            self.assertEqual(status, 200, (route, data))
            if route.endswith("/status"):
                self.assertEqual(data["releases"], 1 if project == "demo" else 0)
            elif route.endswith("/audit"):
                self.assertEqual({item["project_id"] for item in data["items"]}, {project})
            else:
                self.assertEqual(len(data["items"]), 1 if project == "demo" else 0)

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(load, range(240)))

    def test_verifies_selected_bytes_even_when_head_is_valid(self):
        for index, body in enumerate([self.content[:-1], self.content + b"!", b"!" * len(self.content)]):
            with self.subTest(index=index), patch.object(self.service, "open_public_download", return_value=io.BytesIO(body)):
                result = self.completed(self.queue(requestId=f"{index:032x}"))
                self.assertEqual(result["errorCode"], "storage_verification_failed")
        self.send.assert_not_called()

    def test_large_artifact_reports_download_before_ssh(self):
        statuses = []
        persist = deployments._persist

        def record(service, job):
            statuses.append(job["progress"])
            persist(service, job)

        content = b"a" * (5 * 1024 * 1024)
        descriptor = {"name": "app.tgz", "key": "test", "sha256": safe_digest(content), "size": len(content)}
        with patch.object(self.service, "deployment_artifact", return_value=descriptor), \
             patch.object(self.service, "open_public_download", return_value=io.BytesIO(content)), \
             patch.object(deployments, "_persist", side_effect=record):
            self.assertEqual(self.completed(self.queue())["status"], "succeeded")
        self.assertEqual(statuses, [10, 20, 30, 40, 50, 60, 100])

    def test_missing_checksum_entries_block_deployment(self):
        with self.service.repository.conn as conn:
            conn.execute("UPDATE releases SET manifest_json=?", (json.dumps({"checksums": None}),))
        status, data = self.call()
        self.assertEqual((status, data["code"]), (502, "storage_verification_failed"))
        self.send.assert_not_called()

    def test_metadata_selection_skips_storage_without_skipping_deployment_checks(self):
        def releases(option):
            return handle_api(
                self.service, self.rbac, method="GET", path="/api/releases", authorization="Bearer staff",
                query={"project": "demo", **option}, body={}, request_id="selection",
            )

        with patch.object(self.service.store, "head_object", wraps=self.service.store.head_object) as head:
            self.assertNotIn("objectHeadStatus", releases({"verifyObjects": "false"})[1]["items"][0])
            self.assertEqual(releases({"verifyObjects": "invalid"})[0], 422)
            head.assert_not_called()
            self.assertEqual(releases({})[1]["items"][0]["objectHeadStatus"], "verified")
            head.reset_mock()
            self.assertEqual(self.completed(self.queue())["status"], "succeeded")
            self.assertGreaterEqual(head.call_count, 2)

    def test_verifies_manifest_and_immutable_key(self):
        key = "releases/demo/v1.2.3/manifest.json"
        original, digest = self.service.store.objects[key]
        self.service.store.objects[key] = (b"!" * len(original), digest)
        self.assertEqual(self.completed(self.queue())["errorCode"], "storage_verification_failed")
        self.service.store.objects[key] = (original, digest)
        with self.service.repository.conn as conn:
            conn.execute("UPDATE artifacts SET object_key='unrelated' WHERE name='app.tgz'")
        status, data = self.call(body={**self.body, "requestId": "2" * 32})
        self.assertEqual((status, data["code"]), (502, "storage_verification_failed"))
        self.send.assert_not_called()

    def test_target_change_before_submission_stops_transfer(self):
        self.targets.side_effect = [[self.target], [replace(self.target, host="changed.invalid")]]
        result = self.completed(self.queue())
        self.assertEqual(result["errorCode"], "deploy_target_changed")
        self.send.assert_not_called()

    def test_beta_deployment_and_remote_failure_do_not_change_release_pointers(self):
        self.publish("beta")
        self.targets.return_value = [replace(self.target, channel="beta")]
        before = self.service.store.objects.copy()
        self.send.side_effect = ReleaseError("deploy_ssh_timeout", "private-detail", 504)
        result = self.completed(self.queue(channel="beta"))
        self.assertEqual((result["status"], result["errorCode"]), ("failed", "deploy_ssh_timeout"))
        self.assertEqual(before, self.service.store.objects)
        rows = self.service.repository.conn.execute("SELECT job_json FROM deployment_jobs").fetchall()
        rendered = str([result, rows[0][0], self.admin.logs(), self.service.repository.list_audit()])
        for private in ("private-detail", "host.invalid", str(self.root), "header-id", "Bearer staff"):
            self.assertNotIn(private, rendered)

    def test_orphaned_job_is_failed_without_resending(self):
        with patch.object(deployments._executor, "submit") as submit:
            queued = self.queue()
            # 模拟进程在入队后中断，操作系统释放执行锁。
            submit.call_args.args[-1].close()
        lost = self.call("GET", service=self.make_service())[1]["items"][0]
        self.assertEqual((lost["jobId"], lost["errorCode"]), (queued["jobId"], "deploy_worker_lost"))
        self.assertEqual(self.queue(), lost)
        self.send.assert_not_called()
        self.assertEqual(self.completed(self.queue(requestId="2" * 32))["status"], "succeeded")
        self.send.assert_called_once()

    def test_worker_start_failure_is_durable_and_releases_target(self):
        with patch.object(deployments._executor, "submit", side_effect=RuntimeError("private-detail")):
            self.assertEqual(self.call()[0], 503)
        self.assertEqual(self.queue()["errorCode"], "deploy_worker_unavailable")
        self.assertEqual(self.completed(self.queue(requestId="2" * 32))["status"], "succeeded")
