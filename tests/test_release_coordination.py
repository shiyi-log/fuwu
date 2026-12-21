"""验证手动同步、定时同步、管理操作和运行状态查询的边界。"""

import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fuwu_service.administration import AdministrationStore
from fuwu_service.api import handle_api
from fuwu_service.core import MemoryObjectStore, RBAC, ReleaseError, ReleaseService, SQLiteRepository
from fuwu_service.release_polling import POLL_INTERVAL_SECONDS, poll_github_releases, run_release_polling
from fuwu_service.storage_settings import update_storage_settings


class ReleaseCoordinationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, {"FUWU_INSTALL_ROOT": str(self.root), "FUWU_RELEASE_SYNC_DIR": ""})
        env.start()
        self.addCleanup(env.stop)
        self.db = self.root / "test.sqlite3"
        self.admin = AdministrationStore(self.db)
        self.addCleanup(self.admin.conn.close)
        self.service = self.make_service("data/staging")
        self.service.create_project(
            {"id": "demo", "name": "Demo", "repository": "owner/demo"}, actor="test", request_id="create",
        )
        self.rbac = RBAC({"test": ["settings.manage", "release.storage.publish"]})

    def make_service(self, staging):
        repo = SQLiteRepository(self.db)
        self.addCleanup(repo.conn.close)
        return ReleaseService(repo, MemoryObjectStore(), staging_dir=self.root / staging)

    def call(self, method, path, body=None):
        with patch("fuwu_service.api.administration_store", return_value=self.admin):
            return handle_api(self.service, self.rbac, method=method, path=path, query={}, body=body or {},
                              authorization="Bearer test", request_id="request")

    def test_probe_with_concurrent_sqlite_writer_never_waits_for_operation_log(self):
        with sqlite3.connect(self.db) as writer:
            self.addCleanup(writer.close)
            writer.execute("BEGIN IMMEDIATE")
            start = time.monotonic()
            status, data = self.call("GET", "/api/runtime-status")
            self.assertLess(time.monotonic() - start, 2)
            self.assertEqual((status, data["components"]["database"]["status"]), (200, "healthy"))
            self.assertFalse(self.admin.conn.in_transaction)

    def test_failed_log_is_rolled_back(self):
        self.admin.conn.execute("PRAGMA busy_timeout=1")
        with sqlite3.connect(self.db) as writer:
            self.addCleanup(writer.close)
            writer.execute("BEGIN IMMEDIATE")
            self.assertEqual(self.call("GET", "/missing")[0], 404)
            self.assertFalse(self.admin.conn.in_transaction)
        self.assertEqual(self.call("PATCH", "/api/settings", {"defaultChannel": "beta"})[0], 200)
        self.assertEqual(self.admin.default_channel(), "beta")

    def test_storage_and_project_changes_cannot_interleave_with_upload(self):
        other = self.make_service("separate/staging")
        settings = {"bucket": "new-bucket", "region": "us-east-1", "prefix": "next",
                    "endpoint": "https://s3.us-east-1.amazonaws.com"}
        with self.service.mutation():
            for target in (self.service, other):
                with self.assertRaises(ReleaseError) as caught:
                    target.update_project("demo", {"active": False}, actor="admin", request_id="disable")
                self.assertEqual(caught.exception.code, "release_mutation_in_progress")
                with self.assertRaises(ReleaseError) as caught:
                    update_storage_settings(self.admin, target, settings, credentials_file=self.root / "unused")
                self.assertEqual(caught.exception.code, "release_mutation_in_progress")
        self.assertTrue(self.service.repository.get_project("demo")["active"])
        self.assertFalse(self.admin.storage_configuration()["configured"])
        self.assertTrue((self.root / "data/release-sync/mutation.lock").is_file())
        self.assertFalse((self.root / "data/data").exists())
        other.update_project("demo", {"active": False}, actor="admin", request_id="after")
        with patch("fuwu_service.api.queue_release_sync") as queue:
            self.assertEqual(self.call("POST", "/api/release-storage/sync-latest", {"project": "demo"})[0], 404)
            queue.assert_not_called()

    def test_manual_and_scheduled_sync_use_the_selected_default(self):
        self.assertEqual(self.admin.default_channel(), "stable")
        self.admin.update_settings({"defaultChannel": "beta"}, self.service)
        with patch("fuwu_service.api.queue_release_sync", return_value={"jobId": "a" * 32}) as queue:
            self.assertEqual(self.call("POST", "/api/release-storage/sync-latest",
                                       {"project": "demo", "channel": []})[0], 422)
            queue.assert_not_called()
            self.assertEqual(self.call("POST", "/api/release-storage/sync-latest", {"project": "demo"})[0], 202)
            self.assertEqual(queue.call_args.args, ("demo", "beta"))
            self.assertIs(queue.call_args.kwargs["service"], self.service)
            self.call("POST", "/api/release-storage/sync-latest", {"project": "demo", "channel": "stable"})
            self.assertEqual(queue.call_args.args, ("demo", "stable"))

        stop = Mock()
        stop.wait.side_effect = [False, True]
        with patch("fuwu_service.release_polling.administration_store", return_value=self.admin), \
             patch("fuwu_service.release_polling.get_github_authorization_store") as auth, \
             patch("fuwu_service.release_service.discover_releases_after", return_value=[]) as discover, \
             patch.object(self.service.repository, "list_published_versions", return_value=["1.0.3"]) as versions:
            auth.return_value.get_token.return_value = None
            run_release_polling(self.service, stop)
        self.assertEqual(stop.wait.call_args_list[0].args, (POLL_INTERVAL_SECONDS,))
        versions.assert_called_once_with("demo", "beta")
        discover.assert_called_once_with("owner/demo", (1, 0, 3), github_token=None)

    def test_polling_selects_credentials_per_repository(self):
        self.service.repository.ensure_project("private", repository="owner/demo-private")
        with patch.dict(os.environ, FUWU_PUBLIC_GITHUB_REPOSITORIES="owner/demo"), \
             patch("fuwu_service.release_polling.get_github_authorization_store") as auth, \
             patch.object(self.service, "sync_new_github_releases") as sync:
            auth.return_value.get_token.return_value = "secret-placeholder"
            poll_github_releases(self.service)
        auth.return_value.get_token.assert_called_once_with()
        self.assertEqual(sync.call_count, 2)
        sync.assert_any_call("demo", "owner/demo", channel="stable", github_token=None)
        sync.assert_any_call("private", "owner/demo-private", channel="stable", github_token="secret-placeholder")

    def test_private_credential_error_does_not_block_public_repository_polling(self):
        self.service.repository.ensure_project("alpha", repository="owner/private")
        with patch.dict(os.environ, FUWU_PUBLIC_GITHUB_REPOSITORIES="owner/demo"), \
             patch("fuwu_service.release_polling.get_github_authorization_store") as auth, \
             patch.object(self.service, "sync_new_github_releases") as sync, \
             self.assertLogs("fuwu_service.release_polling", level="WARNING") as logs:
            auth.return_value.get_token.side_effect = ReleaseError("github_credentials_unavailable", "test", 503)
            poll_github_releases(self.service)
        self.assertIn("project=alpha code=github_credentials_unavailable", logs.output[0])
        sync.assert_called_once_with("demo", "owner/demo", channel="stable", github_token=None)

    def test_scheduled_sync_rechecks_project_after_remote_lookup(self):
        def discovery(*args, **kwargs):
            self.service.update_project("demo", {"active": False}, actor="admin", request_id="stop")
            yield {"version": "1.0.1"}

        with patch("fuwu_service.release_service.discover_releases_after", side_effect=discovery), \
             patch.object(self.service, "_publish_discovered_release") as publish, \
             self.assertRaises(ReleaseError) as error:
            self.service.sync_new_github_releases("demo", "owner/demo")
        self.assertEqual(error.exception.code, "project_inactive")
        publish.assert_not_called()

    def test_compose_uses_persistent_sync_directory_for_mutation_lock(self):
        data = self.root / "volume" / "release-sync"
        with patch.dict(os.environ, {"FUWU_RELEASE_SYNC_DIR": str(data)}):
            with self.service.mutation():
                self.assertTrue((data / "mutation.lock").is_file())
        with patch.dict(os.environ, {"FUWU_RELEASE_SYNC_DIR": "relative"}):
            with self.assertRaises(ReleaseError) as error, self.service.mutation():
                self.fail("相对路径不能用于发布锁")
            self.assertEqual(error.exception.code, "invalid_config")
