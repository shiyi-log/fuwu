"""验证异步任务、发布读回、跨进程去重和中断恢复。"""

from __future__ import annotations

import io
import json
import multiprocessing
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fuwu_service import release_jobs
from fuwu_service.administration import AdministrationStore
from fuwu_service.api import handle_api
from fuwu_service.core import MemoryObjectStore, RBAC, ReleaseError, ReleaseService, SQLiteRepository, safe_digest
from fuwu_service.release_jobs import get_release_sync_job, queue_release_sync


def _run_until_stopped(connection):
    """让独立进程持有真实执行锁，主测试可在发布中途终止该进程。"""
    started = threading.Event()
    stop = threading.Event()

    def wait_for_stop(*args, **kwargs):
        started.set()
        stop.wait(30)
        return 200, {}

    service = Mock()
    service.repository.get_project.return_value = {"active": True, "repository": "owner/demo"}
    service.sync_latest_github_release.side_effect = wait_for_stop
    with patch.object(release_jobs, "get_github_authorization_store"):
        job = queue_release_sync("demo", "stable", actor="admin", service=service)
        if started.wait(5):
            connection.send(job["jobId"])
        stop.wait(30)


class ReleaseJobTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.state_path = self.root / "data/release-sync/jobs.json"
        self.enterContext(patch.dict(os.environ, {"FUWU_INSTALL_ROOT": str(self.root), "FUWU_RELEASE_SYNC_DIR": ""}))
        self.admin = AdministrationStore(self.root / "state.sqlite3")
        self.addCleanup(self.admin.conn.close)
        self.enterContext(patch("fuwu_service.api.administration_store", return_value=self.admin))
        self.auth = self.enterContext(patch.object(release_jobs, "get_github_authorization_store"))
        self.auth.return_value.get_token.return_value = "secret-placeholder"
        repository = SQLiteRepository(self.root / "state.sqlite3")
        self.addCleanup(repository.conn.close)
        repository.create_project({"id": "demo", "name": "Demo", "repository": "owner/demo"})
        self.service = ReleaseService(repository, MemoryObjectStore(), staging_dir=self.root / "data/staging")
        self.rbac = RBAC({"test": ["release.storage.publish", "release.storage.read"]})

    def call(self, method, path, *, body=None, query=None):
        return handle_api(self.service, self.rbac, method=method, path=path, body=body or {}, query=query or {},
                          authorization="Bearer test", request_id="test")

    def queue(self):
        status, data = self.call("POST", "/api/release-storage/sync-latest", body={"project": "demo"})
        self.assertEqual(status, 202, data)
        self.assertEqual(data["job"]["status"], "queued")
        return data["job"]["jobId"]

    def wait_for_completion(self, job_id):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            status, data = self.call("GET", "/api/release-storage/sync-jobs/" + job_id, query={"project": "demo"})
            self.assertEqual(status, 200, data)
            if data["job"]["status"] in {"succeeded", "failed"}:
                return data["job"]
            time.sleep(0.01)
        self.fail("同步任务未在限时内结束")

    def test_worker_skips_credentials_for_registered_public_repository(self):
        with patch.dict(os.environ, FUWU_PUBLIC_GITHUB_REPOSITORIES="owner/demo"), \
             patch.object(self.service, "sync_latest_github_release", return_value=(200, {})) as sync:
            job = self.wait_for_completion(self.queue())
        self.assertEqual(job["status"], "succeeded", job)
        self.auth.assert_not_called()
        sync.assert_called_once()
        self.assertEqual(sync.call_args.args, ("demo", "owner/demo", "stable"))
        self.assertIsNone(sync.call_args.kwargs["github_token"])

    def test_api_worker_publishes_downloadable_artifact_and_retry_is_idempotent(self):
        package = b"sample package"
        digest = safe_digest(package)
        manifest = {
            "schemaVersion": 1, "repository": "owner/demo", "version": "1.0.14", "tag": "v1.0.14",
            "revision": "a" * 40, "releaseId": "release-1", "publishedAt": "2026-10-20T00:00:00Z",
            "verifiedAt": "2026-10-20T00:00:00Z", "draft": False, "prerelease": False,
            "assets": {"python": {"path": "package.tar.gz", "size": len(package), "sha256": digest}},
        }
        release = {
            "id": 123, "tag_name": manifest["tag"], "draft": False, "prerelease": False,
            "assets": [{"id": 1, "name": "manifest.json"}, {"id": 2, "name": "package.tar.gz"},
                       {"id": 3, "name": "SHA256SUMS"}],
        }
        responses = {
            "?per_page=100": json.dumps([release]).encode(), "/tags/v1.0.14": json.dumps(release).encode(),
            "/assets/1": json.dumps(manifest).encode(), "/assets/2": package,
            "/assets/3": f"{digest}  package.tar.gz\n".encode(),
        }
        requests = []

        def open_github(request, timeout):
            key = request.full_url.split("/releases", 1)[1]
            requests.append(key)
            return io.BytesIO(responses[key])

        with patch("fuwu_service.github_releases.urllib.request.build_opener") as opener:
            opener.return_value.open.side_effect = open_github
            job = self.wait_for_completion(self.queue())
            self.assertEqual(job["status"], "succeeded", job)
            self.assertEqual(job["result"]["statusCode"], 201)
            self.assertEqual(job["result"]["status"], "published")
            self.assertNotIn("actor", job)
            self.assertNotIn("secret-placeholder", self.state_path.read_text())
            pointer = self.service.public_latest_download("demo", "stable")
            self.assertEqual(json.loads(pointer["body"])["version"], "1.0.14")
            asset = self.service.public_download("demo", "1.0.14", "package.tar.gz")
            with self.service.open_public_download(asset) as stream:
                self.assertEqual(stream.read(), package)
            second = self.wait_for_completion(self.queue())
            self.assertEqual(second["status"], "succeeded", second)
            self.assertNotEqual(second["jobId"], job["jobId"])
            self.assertEqual(second["result"]["status"], "already_published")
            self.assertEqual(requests.count("/assets/2"), 1)

    def test_process_loss_releases_execution_lock_and_retry_is_possible(self):
        ctx = multiprocessing.get_context("spawn")
        reader, writer = ctx.Pipe(duplex=False)
        self.addCleanup(reader.close)
        self.addCleanup(writer.close)
        process = ctx.Process(target=_run_until_stopped, args=(writer,))
        process.start()
        try:
            self.assertTrue(reader.poll(10), "子进程未进入同步阶段")
            job_id = reader.recv()
            active = queue_release_sync("demo", "stable", actor="second", service=self.service)
            self.assertEqual((active["status"], active["jobId"]), ("running", job_id))
            self.assertEqual(self.state_path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.state_path.parent.stat().st_mode & 0o777, 0o700)
            with self.assertRaisesRegex(ReleaseError, "not found"):
                get_release_sync_job(job_id, project="other")
            for project, channel in (("other", "stable"), ("demo", "beta")):
                with self.assertRaises(ReleaseError) as caught:
                    queue_release_sync(project, channel, actor="admin", service=self.service)
                self.assertEqual(caught.exception.code, "release_sync_in_progress")
        finally:
            process.terminate()
            process.join(5)
            process.close()
        lost = get_release_sync_job(job_id, project="demo")
        self.assertEqual((lost["status"], lost["errorCode"]), ("failed", "release_worker_lost"))
        with patch.object(self.service, "sync_latest_github_release", return_value=(200, {"status": "current_newer"})):
            result = self.wait_for_completion(self.queue())
        self.assertEqual(result["status"], "succeeded")
        self.assertNotEqual(result["jobId"], job_id)

    def test_same_process_reuses_job_before_worker_enters_running_state(self):
        gate = threading.Event()
        # 单线程执行器先等待，让请求在工作线程开始发布前再次查询、提交。
        release_jobs._executor.submit(gate.wait, 10)
        with patch.object(self.service, "sync_latest_github_release", return_value=(200, {"status": "current_newer"})) as sync:
            try:
                job_id = self.queue()
                self.assertEqual(get_release_sync_job(job_id, project="demo")["status"], "queued")
                self.assertEqual(self.queue(), job_id)
                sync.assert_not_called()
            finally:
                gate.set()
            result = self.wait_for_completion(job_id)
            self.assertEqual(result["status"], "succeeded")
            sync.assert_called_once()

    def test_failed_start_and_bounded_history_in_configured_directory(self):
        os.environ["FUWU_RELEASE_SYNC_DIR"] = str(self.root / "mounted-state")
        state_path = self.root / "mounted-state/jobs.json"
        with patch.object(release_jobs, "MAX_COMPLETED_JOBS", 2):
            with patch.object(release_jobs._executor, "submit", side_effect=RuntimeError("unavailable")):
                status, data = self.call("POST", "/api/release-storage/sync-latest", body={"project": "demo"})
                self.assertEqual((status, data["code"]), (503, "release_worker_unavailable"))
            state = json.loads(state_path.read_text())
            self.assertIsNone(state["activeJobId"])
            failed_id = next(iter(state["jobs"]))
            with patch.object(self.service, "sync_latest_github_release", side_effect=[
                ReleaseError("remote_release_unavailable", "test", 502), (200, {"status": "current_newer"}),
            ]):
                failure = self.wait_for_completion(self.queue())
                self.assertEqual(failure["errorCode"], "remote_release_unavailable")
                success = self.wait_for_completion(self.queue())
                self.assertEqual(success["status"], "succeeded")
            self.assertEqual(set(json.loads(state_path.read_text())["jobs"]), {failure["jobId"], success["jobId"]})
            with self.assertRaisesRegex(ReleaseError, "not found"):
                get_release_sync_job(failed_id, project="demo")
            self.assertFalse(self.state_path.exists())


if __name__ == "__main__":
    unittest.main()
