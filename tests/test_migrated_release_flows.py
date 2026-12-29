"""来源迁移前后的发行流程，GitHub 响应和部署传输全部在内存中模拟。"""

import json
import os
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from fuwu_service import deployments
from fuwu_service.errors import ReleaseError
from fuwu_service.object_store import MemoryObjectStore
from fuwu_service.release_service import ReleaseService
from fuwu_service.repository import SQLiteRepository
from fuwu_service.ssh_deploy import DeployTarget
from fuwu_service.validation import json_bytes, safe_digest


class MigratedReleaseFlows(unittest.TestCase):
    old = "mirror/demo"
    new = "upstream/demo"

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"FUWU_RELEASE_SYNC_DIR": str(self.root / "locks")}))
        self.opener = self.enterContext(patch("fuwu_service.github_releases.urllib.request.build_opener")).return_value
        self.store = MemoryObjectStore()
        self.open_service()
        self.publish("1.0.0", self.old)

    def open_service(self):
        repo = SQLiteRepository(self.root / "state.sqlite3")
        self.addCleanup(repo.conn.close)
        self.service = ReleaseService(repo, self.store, staging_dir=self.root / "staging")

    def files(self, version, repository):
        body = version.encode()
        digest = safe_digest(body)
        manifest = {
            "schemaVersion": 1, "project": "demo", "repository": repository,
            "version": version, "tag": "v" + version, "revision": digest[:40],
            "releaseId": "release-" + version, "draft": False, "prerelease": False,
            "assets": {"docker": {"path": "app.tgz", "size": len(body), "sha256": digest}},
        }
        return {"manifest.json": json_bytes(manifest), "app.tgz": body, "SHA256SUMS": f"{digest}  app.tgz\n".encode()}

    def publish(self, version, repository, channel="stable"):
        job = self.service.staging_dir / f"{channel}-{version}"
        job.mkdir()
        for name, body in self.files(version, repository).items():
            (job / name).write_bytes(body)
        request = {"project": "demo", "channel": channel, "version": version, "staging_ref": job.name}
        code, _ = self.service.publish(request, actor="publisher", request_id=job.name)
        self.assertEqual(code, 201)

    def migrate(self, source, target):
        code, project = self.service.migrate_project_repository(
            "demo", source, target, actor="admin", request_id="move-" + target.split("/")[0], preserve_history=True,
        )
        self.assertEqual((code, project["repository"]), (200, target))

    def rollback(self, version):
        request = {"project": "demo", "version": version, "confirm": True, "reason": "测试恢复"}
        code, _ = self.service.rollback(request, actor="publisher", request_id="restore-" + version)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(self.service.public_latest_download("demo", "stable")["body"])["version"], version)

    def test_restore_pre_migration_snapshot_before_any_new_publication(self):
        snapshot = self.root / "before.sqlite3"
        objects = self.store.objects.copy()
        before = self.service.public_latest_download("demo", "stable")["body"]
        with closing(sqlite3.connect(snapshot)) as backup:
            self.service.repository.conn.backup(backup)
        self.migrate(self.old, self.new)
        # Restore to a separate database, never over the running instance.
        with closing(sqlite3.connect(snapshot.as_uri() + "?mode=ro", uri=True)) as backup, \
                closing(sqlite3.connect(self.root / "restored.sqlite3")) as restored:
            backup.backup(restored)
            self.assertEqual(restored.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(restored.execute("PRAGMA foreign_key_check").fetchall(), [])
        repo = SQLiteRepository(self.root / "restored.sqlite3")
        self.addCleanup(repo.conn.close)
        service = ReleaseService(repo, self.store, staging_dir=self.root / "restored-staging")
        self.assertEqual(repo.get_project("demo")["repository"], self.old)
        self.assertIsNone(repo.get_release("demo", "1.0.0", "stable")["original_repository"])
        self.assertEqual(service.public_latest_download("demo", "stable")["body"], before)
        descriptor = service.public_download("demo", "1.0.0", "app.tgz")
        with service.open_public_download(descriptor) as stream:
            self.assertEqual(stream.read(), b"1.0.0")
        self.assertEqual(self.service.repository.get_project("demo")["repository"], self.new)
        self.assertEqual(self.store.objects, objects)

    def test_reverse_after_new_publication_retains_both_sources(self):
        self.migrate(self.old, self.new)
        self.publish("1.0.1", self.new)
        objects = self.store.objects.copy()
        self.migrate(self.new, self.old)
        self.assertEqual(self.store.objects, objects)
        self.assertEqual(self.service.repository.get_latest("demo", "stable")["version"], "1.0.1")
        for version, source in (("1.0.0", self.old), ("1.0.1", self.new)):
            release = self.service.repository.get_release("demo", version, "stable")
            self.assertEqual(release["original_repository"], source)
            self.assertEqual(self.service.public_download("demo", version, "app.tgz")["sha256"],
                             safe_digest(version.encode()))
        self.rollback("1.0.0")
        self.rollback("1.0.1")
        with self.assertRaises(ReleaseError) as rejected:
            self.publish("1.0.2", self.new)
        self.assertEqual(rejected.exception.code, "project_repository_mismatch")

    def test_repeated_migration_preserves_both_channels_and_historical_downloads_after_restart(self):
        self.publish("1.0.0", self.old, "beta")
        original = self.store.objects.copy()
        previous = self.service.public_latest_download("demo", "stable")["body"]
        self.migrate(self.old, self.new)
        self.assertEqual(self.store.objects, original)
        self.assertEqual(self.service.public_latest_download("demo", "stable")["body"], previous)
        self.publish("1.0.1", self.new)
        self.migrate(self.new, "third/demo")
        self.service.repository.conn.close()
        self.open_service()

        rows = self.service.releases("demo", "stable")
        self.assertEqual({r["version"]: r["repository"] for r in rows}, {"1.0.0": self.old, "1.0.1": self.new})
        self.assertEqual([r["objectHeadStatus"] for r in rows], ["verified", "verified"])
        versions = json.loads(self.service.public_versions("demo")["body"])["versions"]
        self.assertEqual([v["version"] for v in versions], ["1.0.1", "1.0.0"])
        for name in ("manifest.json", "app.tgz", "SHA256SUMS"):
            with self.subTest(name=name):
                item = self.service.public_download("demo", "1.0.0", name)
                self.service.verify_public_download_head(item)
                with self.service.open_public_download(item) as stream:
                    self.assertEqual(stream.read(), original[f"releases/demo/v1.0.0/{name}"][0])
        self.assertEqual(self.service.deployment_artifact(
            "demo", "beta", "1.0.0", "app.tgz", verify_storage=True,
        )["sha256"], safe_digest(b"1.0.0"))
        self.rollback("1.0.0")
        self.assertEqual(self.store.objects["releases/demo/beta/latest.json"], original["releases/demo/beta/latest.json"])
        self.assertEqual(self.service.public_latest_download("demo", "stable")["body"], previous)
        self.rollback("1.0.1")
        self.assertEqual(self.service.repository.get_project("demo")["repository"], "third/demo")

    def test_queue_holding_sqlite_writer_does_not_wait_on_migrating_connection(self):
        queued_writer, migrating_writer = threading.Event(), threading.Event()
        shared = self.service.repository.conn
        shared.execute("PRAGMA busy_timeout=1500")
        shared.set_trace_callback(lambda sql: migrating_writer.set() if sql == "BEGIN IMMEDIATE" else None)
        self.addCleanup(shared.set_trace_callback, None)
        target = DeployTarget("sandbox", "演示", "demo", "stable", "host.invalid", 22, "demo",
                              self.root / "identity", self.root / "hosts")

        def select_target(repo, fields):
            self.assertIsNot(repo.conn, shared)
            self.assertTrue(repo.conn.in_transaction)
            queued_writer.set()
            self.assertTrue(migrating_writer.wait(5))
            return target, None

        body = {"project": "demo", "version": "1.0.0", "channel": "stable", "artifact": "app.tgz",
                "targetId": target.id, "requestId": "2" * 32}
        # The fake worker only releases the target lock. No transfer is attempted.
        with patch.object(deployments, "_target", side_effect=select_target), \
                patch.object(deployments._executor, "submit", side_effect=lambda *args: args[-1].close()), \
                ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(deployments.queue_deployment, self.service, body, actor="tester")
            self.assertTrue(queued_writer.wait(5))
            self.migrate(self.old, self.new)
            job = pending.result(timeout=5)
        self.assertEqual(job["sha256"], safe_digest(b"1.0.0"))
        self.assertEqual(self.service.repository.get_release("demo", "1.0.0", "stable")["original_repository"],
                         self.old)

    def test_deployment_still_checks_and_sends_exact_old_artifact_without_changing_latest(self):
        self.migrate(self.old, self.new)
        self.publish("1.0.1", self.new)
        target = DeployTarget("sandbox", "演示", "demo", "stable", "host.invalid", 22, "demo",
                              self.root / "identity", self.root / "hosts")
        self.enterContext(patch.object(deployments, "load_targets", return_value=[target]))
        self.enterContext(patch.object(deployments._executor, "submit", side_effect=lambda fn, *args: fn(*args)))
        sent = []

        def receive(selected, stream, **params):
            sent.append((selected, stream.read(), params["version"], params["sha256"]))

        with patch.object(deployments, "send_artifact", side_effect=receive):
            job = deployments.queue_deployment(self.service, {
                "project": "demo", "version": "1.0.0", "channel": "stable", "artifact": "app.tgz",
                "targetId": target.id, "requestId": "1" * 32,
            }, actor="tester")
        result, = deployments.list_deployments(self.service, "demo", job["jobId"])
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(sent, [(target, b"1.0.0", "1.0.0", safe_digest(b"1.0.0"))])
        self.assertEqual(self.service.repository.get_latest("demo", "stable")["version"], "1.0.1")

    def mock_github(self, repository, manifest_source, *, before_manifest=None):
        files = self.files("1.0.1", manifest_source)
        remote = {
            "tag_name": "v1.0.1", "draft": False, "prerelease": False,
            "assets": [{"id": i, "name": name} for i, name in enumerate(files, 1)],
        }
        prefix = f"https://api.github.com/repos/{repository}/releases"
        responses = {
            "?per_page=100": json_bytes([remote, {"tag_name": "v1.0.0", "draft": False, "prerelease": False}]),
            "/tags/v1.0.1": json_bytes(remote),
            **{f"/assets/{a['id']}": files[a["name"]] for a in remote["assets"]},
        }

        def respond(request, timeout):
            self.assertTrue(request.full_url.startswith(prefix))
            route = request.full_url.removeprefix(prefix)
            if route == "/assets/1" and before_manifest:
                before_manifest()
            return BytesIO(responses[route])

        self.opener.open.side_effect = respond

    def test_same_manifest_rejected_on_mirror_then_discovered_on_registered_upstream(self):
        self.mock_github(self.old, self.new)
        with self.assertRaises(ReleaseError) as mismatch:
            self.service.sync_new_github_releases("demo", self.old)
        self.assertEqual((mismatch.exception.status, mismatch.exception.code), (422, "manifest_mismatch"))
        self.migrate(self.old, self.new)
        self.mock_github(self.new, self.new)
        self.service.sync_new_github_releases("demo", self.new)
        fresh = self.service.repository.get_release("demo", "1.0.1", "stable")
        self.assertEqual(fresh["repository"], self.new)
        self.assertEqual(fresh["manifest"]["repository"], self.new)
        self.assertEqual(self.service.repository.get_latest("demo", "stable")["version"], "1.0.1")
        self.rollback("1.0.0")
        self.opener.open.reset_mock()
        self.service.sync_new_github_releases("demo", self.new)
        self.assertEqual(self.opener.open.call_count, 1)
        self.assertEqual(self.service.repository.get_latest("demo", "stable")["version"], "1.0.0")

    def test_migration_during_old_source_discovery_blocks_stale_candidate_before_staging(self):
        before = self.store.objects.copy()
        self.mock_github(self.old, self.old, before_manifest=lambda: self.migrate(self.old, self.new))
        with self.assertRaises(ReleaseError) as error:
            self.service.sync_new_github_releases("demo", self.old)
        self.assertEqual(error.exception.code, "project_repository_mismatch")
        self.assertEqual(self.opener.open.call_count, 2)
        self.assertEqual(self.store.objects, before)
        self.assertIsNone(self.service.repository.get_release("demo", "1.0.1", "stable"))
        self.assertEqual(self.service.repository.get_project("demo")["repository"], self.new)

    def test_stale_manual_stage_cannot_fetch_from_the_previous_source(self):
        self.migrate(self.old, self.new)
        with self.assertRaises(ReleaseError) as error:
            self.service.stage_remote_release(
                {"repository": self.old}, actor="tester", request_id="stage-stale", project_id="demo",
            )
        self.assertEqual(error.exception.code, "project_repository_mismatch")
        self.opener.open.assert_not_called()

    def test_historical_repository_cannot_authorize_future_publications(self):
        self.migrate(self.old, self.new)
        before = self.store.objects.copy()
        for version, repository in (("1.0.1", self.old), ("1.0.2", "unrelated/demo")):
            with self.subTest(repository=repository):
                with self.assertRaises(ReleaseError) as stale:
                    self.service.sync_new_github_releases("demo", repository)
                self.assertEqual(stale.exception.code, "project_repository_mismatch")
                with self.assertRaises(ReleaseError) as staged:
                    self.publish(version, repository)
                self.assertEqual(staged.exception.code, "project_repository_mismatch")
        self.opener.open.assert_not_called()
        self.assertEqual(self.store.objects, before)
        self.assertEqual(self.service.repository.list_published_versions("demo", "stable"), ["1.0.0"])
