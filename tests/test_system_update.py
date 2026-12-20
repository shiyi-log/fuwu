from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from fuwu_service import system_update
from fuwu_service.errors import ReleaseError
from fuwu_service.system_update import (
    SYSTEM_UPDATE_LATEST_URL,
    SYSTEM_UPDATE_RESPONSE_MAX_BYTES,
    SYSTEM_UPDATE_TIMEOUT,
    _NoRedirectHandler,
    _install_root,
    _preflight_install,
    _require_protected_path,
    _require_protected_tree,
    _reconcile_active_job_unlocked,
    _launch_worker,
    _sqlite_backup,
    __version__,
    check_system_update,
)


class _Response:
    def __init__(self, body: bytes, *, headers: dict[str, str] | None = None, status: int = 200):
        self.body = body
        self.headers = headers or {}
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, _limit: int = -1) -> bytes:
        return self.body


class _Opener:
    def __init__(self, response):
        self.response = response
        self.requests = []

    def open(self, request, timeout=0):
        self.requests.append((request, timeout))
        if isinstance(self.response, BaseException):
            raise self.response
        return self.response


def _release(**overrides):
    value = {
        "tag_name": "v0.1.10",
        "draft": False,
        "prerelease": False,
        "published_at": "2026-11-16T12:34:56Z",
        "body": "Release notes\n\x00safe",
        "html_url": "https://evil.example/release",
        "assets": [
            {"name": "fuwu-0.1.10.tar.gz", "size": 123, "digest": "sha256:" + "A" * 64,
             "browser_download_url": "https://evil.example/download"},
            {"name": "SHA256SUMS", "size": 64, "digest": None,
             "browser_download_url": "https://evil.example/checksums"},
        ],
    }
    value.update(overrides)
    return value


class SystemUpdateTests(unittest.TestCase):
    def _check(self, payload, *, current="0.1.9", headers=None):
        body = json.dumps(payload).encode()
        opener = _Opener(_Response(body, headers=headers or {"Content-Length": str(len(body))}))
        with patch("fuwu_service.system_update.urllib.request.build_opener", return_value=opener):
            result = check_system_update(current)
        return result, opener

    def test_returns_sanitized_fixed_release_metadata_and_numeric_comparison(self):
        result, opener = self._check(_release())
        self.assertEqual(result["currentVersion"], "0.1.9")
        self.assertEqual(result["latestVersion"], "0.1.10")
        self.assertTrue(result["updateAvailable"])
        self.assertEqual(result["tag"], "v0.1.10")
        self.assertEqual(result["publishedAt"], "2026-11-16T12:34:56Z")
        self.assertEqual(result["releaseUrl"], "https://github.com/shiyi-work/fuwu/releases/tag/v0.1.10")
        self.assertNotIn("evil.example", json.dumps(result))
        self.assertEqual(result["notes"], "Release notes\nsafe")
        self.assertEqual(result["assets"][0]["digest"], "a" * 64)
        self.assertNotIn("browser_download_url", result["assets"][0])
        self.assertIsNone(result["assets"][1]["digest"])
        self.assertEqual(SYSTEM_UPDATE_LATEST_URL, "https://api.github.com/repos/shiyi-work/fuwu/releases/latest")
        self.assertEqual(opener.requests[0][0].full_url, SYSTEM_UPDATE_LATEST_URL)
        self.assertEqual(opener.requests[0][1], SYSTEM_UPDATE_TIMEOUT)

    def test_current_equal_or_newer_is_not_available(self):
        self.assertFalse(self._check(_release(), current="0.1.10")[0]["updateAvailable"])
        self.assertFalse(self._check(_release(), current="0.2.0")[0]["updateAvailable"])

    def test_rejects_non_stable_or_malformed_tag(self):
        for overrides, message in (
            ({"draft": True}, "not a stable"),
            ({"prerelease": True}, "not a stable"),
            ({"tag_name": "v01.1.0"}, "metadata is invalid"),
            ({"tag_name": "v1.0.0-rc1"}, "metadata is invalid"),
        ):
            with self.subTest(overrides=overrides):
                with self.assertRaisesRegex(ReleaseError, message):
                    self._check(_release(**overrides))

    def test_rejects_bad_payload_fields(self):
        cases = [
            {"published_at": "2026-11-16T12:34:56"},
            {"published_at": "not-a-date"},
            {"assets": "not-a-list"},
            {"assets": [{"name": "../secret", "size": 1}]},
            {"assets": [{"name": "ok.tar.gz", "size": True}]},
            {"assets": [{"name": "ok.tar.gz", "size": 1, "digest": "md5:" + "a" * 32}]},
        ]
        for overrides in cases:
            with self.subTest(overrides=overrides):
                with self.assertRaisesRegex(ReleaseError, "metadata is invalid"):
                    self._check(_release(**overrides))

    def test_limits_response_size_and_notes(self):
        body = b"{" + b"x" * SYSTEM_UPDATE_RESPONSE_MAX_BYTES
        opener = _Opener(_Response(body))
        with patch("fuwu_service.system_update.urllib.request.build_opener", return_value=opener):
            with self.assertRaisesRegex(ReleaseError, "response is too large"):
                check_system_update("0.1.0")

        with self.assertRaisesRegex(ReleaseError, "notes are too large"):
            self._check(_release(body="x" * 8193))

    def test_network_failures_are_safe(self):
        for error in (urllib.error.URLError("offline"), TimeoutError("slow")):
            opener = _Opener(error)
            with patch("fuwu_service.system_update.urllib.request.build_opener", return_value=opener):
                with self.assertRaisesRegex(ReleaseError, "metadata is unavailable") as raised:
                    check_system_update("0.1.0")
            self.assertNotIn("offline", raised.exception.message)

    def test_rejects_redirects_http_errors_bad_json_and_inconsistent_lengths(self):
        handler = _NoRedirectHandler()
        with self.assertRaisesRegex(ReleaseError, "redirected unexpectedly"):
            handler.redirect_request(
                urllib.request.Request(SYSTEM_UPDATE_LATEST_URL),
                None,
                302,
                "Found",
                {},
                "https://example.invalid/releases/latest",
            )

        cases = [
            (_Response(b"{}", status=503), "metadata is unavailable"),
            (_Response(b"not json"), "metadata is unavailable"),
            (_Response(b"{}", headers={"Content-Length": "1"}), "metadata response is invalid"),
        ]
        for response, message in cases:
            with self.subTest(message=message):
                opener = _Opener(response)
                with patch("fuwu_service.system_update.urllib.request.build_opener", return_value=opener):
                    with self.assertRaisesRegex(ReleaseError, message):
                        check_system_update("0.1.0")

    def test_invalid_current_version_is_rejected_before_network(self):
        with patch("fuwu_service.system_update.urllib.request.build_opener") as build_opener:
            with self.assertRaisesRegex(ReleaseError, "version format is invalid"):
                check_system_update("v0.1.0")
        build_opener.assert_not_called()

    def test_resolves_lightweight_and_nested_annotated_tags_to_full_commit(self):
        tag = "v0.1.4"
        commit = {"type": "commit", "sha": "a" * 40}
        inner = {"type": "tag", "sha": "b" * 40}
        outer = {"type": "tag", "sha": "c" * 40}
        base = "https://api.github.com/repos/shiyi-work/fuwu/git"
        for target, annotations in (
            (commit, []),
            (inner, [{"sha": inner["sha"], "object": commit}]),
            (outer, [{"sha": outer["sha"], "object": inner}, {"sha": inner["sha"], "object": commit}]),
        ):
            with self.subTest(target=target), patch("urllib.request.build_opener") as build:
                reference = {"ref": f"refs/tags/{tag}", "object": target}
                build.return_value.open.side_effect = [
                    _Response(json.dumps(data).encode()) for data in (reference, *annotations)
                ]
                self.assertEqual(system_update._release_revision(tag), commit["sha"])
                urls = [call.args[0].full_url for call in build.return_value.open.call_args_list]
                self.assertEqual(urls, [f"{base}/ref/tags/{tag}", *(f"{base}/tags/{a['sha']}" for a in annotations)])

    def test_rejects_malformed_or_cyclic_tag_targets(self):
        tag = "v0.1.4"
        commit = {"type": "commit", "sha": "a" * 40}
        annotation = {"type": "tag", "sha": "b" * 40}
        for reference, target, extra in (
            ("refs/heads/v0.1.4", commit, []),
            ("refs/tags/v0.1.4", {"type": "commit", "sha": "a" * 7}, []),
            ("refs/tags/v0.1.4", {"type": "tree", "sha": "a" * 40}, []),
            ("refs/tags/v0.1.4", annotation, [{"sha": "c" * 40, "object": commit}]),
            ("refs/tags/v0.1.4", annotation, [{"sha": "b" * 40, "object": annotation}]),
        ):
            with self.subTest(reference=reference, target=target, extra=extra), patch.object(
                system_update, "_github_metadata", side_effect=[{"ref": reference, "object": target}, *extra],
            ):
                with self.assertRaises(ReleaseError) as error:
                    system_update._release_revision(tag)
                self.assertEqual(error.exception.code, "system_update_invalid_release")

    def test_worker_imports_active_release_and_runs_from_current_symlink(self):
        self.assertRegex(__version__, r"^[0-9]+\.[0-9]+\.[0-9]+$")
        root = Path("/srv/fuwu")
        with (
            patch("fuwu_service.system_update._install_root", return_value=root),
            patch("fuwu_service.system_update.shutil.which", side_effect=[
                "/usr/bin/systemd-run", "/usr/bin/systemctl", "/usr/bin/uv",
            ]),
            patch.dict("os.environ", {"FUWU_DATABASE": "/srv/fuwu/fuwu.sqlite3", "FUWU_PORT": "8088"}, clear=False),
            patch("fuwu_service.system_update.subprocess.run") as run,
        ):
            _launch_worker("a" * 32, "v0.1.1")

        command = run.call_args.args[0]
        self.assertIn("--property=WorkingDirectory=/srv/fuwu/current", command)
        self.assertNotIn("--property=EnvironmentFile=-/srv/fuwu/.env", command)
        self.assertIn("--setenv=FUWU_INSTALL_ROOT=/srv/fuwu", command)
        self.assertIn("--setenv=FUWU_DATABASE=/srv/fuwu/fuwu.sqlite3", command)
        self.assertEqual(run.call_args.kwargs["cwd"], "/srv/fuwu/current")

    def test_install_root_must_be_absolute_when_configured(self):
        with patch.dict(os.environ, {"FUWU_INSTALL_ROOT": "relative/path"}):
            with self.assertRaisesRegex(ReleaseError, "install root must be absolute"):
                _install_root()

    def test_preflight_requires_static_dist_to_follow_current(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            release = root / "releases" / "v0.1.0"
            dist = release / "frontend/apps/web-antd/dist"
            dist.mkdir(parents=True)
            (release / "fuwu-update.json").write_text(json.dumps({
                "project": "fuwu", "version": "0.1.0", "tag": "v0.1.0",
            }), encoding="utf-8")
            (dist / "index.html").write_text("ok", encoding="utf-8")
            (root / "current").symlink_to("releases/v0.1.0")
            public_dist = root / "frontend/apps/web-antd/dist"
            public_dist.parent.mkdir(parents=True)
            public_dist.symlink_to("../../../current/frontend/apps/web-antd/dist")

            with (
                patch("fuwu_service.system_update._is_root_owned", return_value=True),
                patch("fuwu_service.system_update._require_protected_tree"),
            ):
                self.assertEqual(_preflight_install(root), ("releases/v0.1.0", "0.1.0"))
                public_dist.unlink()
                public_dist.symlink_to(str(dist))
                with self.assertRaisesRegex(ReleaseError, "bootstrap is incomplete"):
                    _preflight_install(root)

    def test_reconciles_explicitly_stopped_worker(self):
        state = {
            "activeJobId": "a" * 32,
            "jobs": {
                "a" * 32: {
                    "jobId": "a" * 32,
                    "status": "queued",
                    "message": "update queued",
                "updatedAt": (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1)).isoformat().replace("+00:00", "Z"),
                },
            },
        }
        completed = type("Completed", (), {"stdout": "inactive\n"})()
        with patch("fuwu_service.system_update.subprocess.run", return_value=completed):
            _reconcile_active_job_unlocked(state)
        self.assertIsNone(state["activeJobId"])
        self.assertEqual(state["jobs"]["a" * 32]["status"], "failed")
        self.assertEqual(state["jobs"]["a" * 32]["errorCode"], "system_update_worker_lost")

    def test_reconciler_keeps_recent_queued_worker_during_systemd_startup(self):
        state = {
            "activeJobId": "b" * 32,
            "jobs": {"b" * 32: {
                "status": "queued",
                "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
            }},
        }
        completed = type("Completed", (), {"stdout": "inactive\n"})()
        with patch("fuwu_service.system_update.subprocess.run", return_value=completed):
            self.assertFalse(_reconcile_active_job_unlocked(state))
        self.assertEqual(state["activeJobId"], "b" * 32)
        self.assertEqual(state["jobs"]["b" * 32]["status"], "queued")

    def test_backup_is_integrity_checked_and_private(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            database = root / "source.sqlite3"
            with sqlite3.connect(database) as conn:
                conn.execute("CREATE TABLE sample (value TEXT)")
                conn.execute("INSERT INTO sample VALUES ('ok')")
            with patch.dict(os.environ, {"FUWU_DATABASE": str(database)}):
                backup = _sqlite_backup(root, "c" * 32)
            self.assertEqual(stat.S_IMODE(backup.parent.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o600)
            with sqlite3.connect(backup) as conn:
                self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_active_release_tree_rejects_group_or_world_writable_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "fuwu_service" / "module.py"
            source.parent.mkdir()
            source.write_text("pass\n", encoding="utf-8")
            _require_protected_tree(root)
            source.chmod(0o666)
            with self.assertRaisesRegex(OSError, "unprotected"):
                _require_protected_tree(root)

    def test_active_release_tree_allows_root_owned_runtime_symlinks(self):
        # Linux /tmp is world-writable. The success fixture must have protected
        # ancestors just like the runtime path accepted in production.
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temporary:
            root = Path(temporary)
            target = root / "python"
            target.write_text("#!/bin/sh\n", encoding="utf-8")
            link = root / "bin"
            link.symlink_to(target)
            _require_protected_tree(root)

            target.chmod(0o666)
            with self.assertRaisesRegex(OSError, "symlink target is unprotected"):
                _require_protected_path(link)


class ManagedRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        release = self.root / "releases" / f"v{__version__}"
        self.venv = release / ".venv"
        self.venv.mkdir(parents=True)
        (self.root / "current").symlink_to(release)
        self.lock = self.venv / ".lock"
        self.enterContext(patch.dict(os.environ, {"FUWU_INSTALL_ROOT": str(self.root)}))
        self.enterContext(patch.object(sys, "prefix", str(self.root / "current/.venv")))

    def test_managed_uv_lock_no_longer_blocks_next_update(self):
        self.lock.touch()
        self.lock.chmod(0o666)
        with self.assertRaises(OSError):
            _require_protected_tree(self.venv.parent)
        system_update.protect_managed_uv_lock()
        system_update.protect_managed_uv_lock()
        self.assertEqual(stat.S_IMODE(self.lock.stat().st_mode), 0o600)
        _require_protected_tree(self.venv.parent)

    def test_missing_lock_and_unmanaged_runtime_are_untouched(self):
        system_update.protect_managed_uv_lock()
        self.assertFalse(self.lock.exists())
        self.lock.touch()
        self.lock.chmod(0o666)
        with patch.dict(os.environ, {"FUWU_INSTALL_ROOT": ""}):
            system_update.protect_managed_uv_lock()
        with patch.object(sys, "prefix", str(self.root / "other")):
            system_update.protect_managed_uv_lock()
        self.assertEqual(stat.S_IMODE(self.lock.stat().st_mode), 0o666)

    def test_group_writable_lock_without_owner_bits_keeps_owner_access(self):
        # 非 root 测试进程预先打开文件，模拟托管服务能打开 0022 锁文件的条件。
        with self.lock.open("x+b") as handle:
            os.fchmod(handle.fileno(), 0o022)
            with patch.object(system_update.os, "open", return_value=os.dup(handle.fileno())):
                system_update.protect_managed_uv_lock()
        self.assertEqual(stat.S_IMODE(self.lock.stat().st_mode), 0o600)
        with self.lock.open("r+b") as handle:
            self.assertEqual(handle.read(), b"")
        _require_protected_tree(self.venv.parent)

    def test_server_startup_prepares_lock_before_starting_service(self):
        from fuwu_service import server

        self.lock.touch()
        self.lock.chmod(0o666)
        with (patch.object(server, "setup_logging"),
              patch.object(server, "build_service", side_effect=RuntimeError("stop before listen"))):
            with self.assertRaisesRegex(RuntimeError, "stop before listen"):
                server.serve()
        self.assertEqual(stat.S_IMODE(self.lock.stat().st_mode), 0o600)

    def test_does_not_change_linked_or_nonempty_files(self):
        target = self.root / "other"
        target.touch()
        target.chmod(0o666)
        self.lock.symlink_to(target)
        with self.assertRaises(OSError):
            system_update.protect_managed_uv_lock()
        self.lock.unlink()
        os.link(target, self.lock)
        with self.assertRaises(OSError):
            system_update.protect_managed_uv_lock()
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o666)
        target.unlink()
        self.lock.write_bytes(b"held")
        with self.assertRaises(OSError):
            system_update.protect_managed_uv_lock()
        self.assertEqual(stat.S_IMODE(self.lock.stat().st_mode), 0o666)


class UpdateWorkerTests(unittest.TestCase):
    """使用临时版本树、真实归档和本地任务状态测试失败恢复。"""

    tag = "v0.1.4"
    revision = "a" * 40

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.old = self.root / "releases/v0.1.3"
        self.old.mkdir(parents=True)
        self.current = self.root / "current"
        self.current.symlink_to(self.old)
        self.release = self.old.parent / self.tag
        self.enterContext(patch.object(system_update, "_install_root", return_value=self.root))
        self.enterContext(patch.object(system_update, "_launch_worker"))
        self.enterContext(patch.object(system_update, "__version__", "0.1.3"))
        self.enterContext(patch.object(system_update.os, "geteuid", return_value=0))
        self.preflight = self.enterContext(patch.object(
            system_update, "_preflight_install", return_value=(str(self.old), "0.1.3"),
        ))
        self.enterContext(patch.object(system_update, "_systemctl_bin", return_value="systemctl"))
        self.enterContext(patch.object(system_update, "_uv_bin", return_value="uv"))
        self.run = self.enterContext(patch.object(system_update.subprocess, "run"))
        self.run.return_value.stdout = "active"
        self.enterContext(patch.object(system_update, "check_system_update", return_value={"tag": self.tag}))
        self.enterContext(patch.object(system_update, "_release_revision", return_value=self.revision))
        self.backup = self.enterContext(patch.object(system_update, "_sqlite_backup"))
        self.restart = self.enterContext(patch.object(system_update, "_restart_and_health"))
        self.rollback = self.enterContext(patch.object(system_update, "_restart_health_only"))
        self.job_id = system_update.queue_system_update(self.tag, from_version="0.1.3")["jobId"]
        self.staging = self.old.parent / f".staging-{self.job_id}"

    def _run_worker(self, revision=revision):
        source = self.root / "source"
        for directory in system_update.SYSTEM_UPDATE_REQUIRED_DIRS:
            (source / directory).mkdir(parents=True)
        for filename in system_update.SYSTEM_UPDATE_REQUIRED_FILES:
            (source / filename).touch()
        (source / "frontend/apps/web-antd/dist/index.html").write_text("ok")
        (source / "fuwu-update.json").write_text(json.dumps({
            "formatVersion": 1, "project": "fuwu", "tag": self.tag, "version": self.tag[1:], "revision": revision,
        }))
        archive = self.root / f"fuwu-update-{self.tag[1:]}.tar.gz"
        with tarfile.open(archive, "w:gz") as stream:
            for entry in source.iterdir():
                stream.add(entry, arcname=entry.name)
        body = archive.read_bytes()
        sums = f"{hashlib.sha256(body).hexdigest()}  {archive.name}\n".encode()
        files = {archive.name: body, "SHA256SUMS": sums}
        metadata = {"assets": [{"name": name, "size": len(content)} for name, content in files.items()]}

        self.download_urls = []

        def download(url, destination, *, max_bytes):
            self.download_urls.append(url)
            destination.write_bytes(files[destination.name])

        with (
            patch.object(system_update, "_release_metadata", return_value=metadata),
            patch.object(system_update, "_download", side_effect=download),
        ):
            system_update.run_system_update_worker(self.job_id, self.tag)
        return system_update.get_system_update_job(self.job_id)

    def test_preflight_failure_preserves_preexisting_release(self):
        self.release.mkdir()
        marker = self.release / "existing"
        marker.write_text("keep")
        self.preflight.side_effect = ReleaseError("system_update_install_invalid", "preflight failed", 503)
        self.assertEqual(self._run_worker()["errorCode"], "system_update_install_invalid")
        self.assertEqual(marker.read_text(), "keep")

    def test_release_collision_preserves_target_and_removes_own_staging(self):
        self.release.mkdir()
        marker = self.release / "existing"
        marker.write_text("keep")
        self.assertEqual(self._run_worker()["errorCode"], "system_update_release_exists")
        self.assertEqual(marker.read_text(), "keep")
        self.assertFalse(self.staging.exists())
        self.backup.assert_not_called()

    def test_existing_staging_is_never_cleaned(self):
        self.staging.mkdir()
        marker = self.staging / "existing"
        marker.write_text("keep")
        self.assertEqual(self._run_worker()["status"], "failed")
        self.assertEqual(marker.read_text(), "keep")

    def test_empty_release_created_during_backup_is_not_replaced(self):
        self.backup.side_effect = lambda *_: self.release.mkdir()
        self.assertEqual(self._run_worker()["errorCode"], "system_update_release_exists")
        self.assertEqual(list(self.release.iterdir()), [])
        self.assertFalse(self.staging.exists())

    def test_rename_error_cleans_staging_and_reserved_directory(self):
        with patch.object(Path, "rename", side_effect=OSError("rename failed")):
            self.assertEqual(self._run_worker()["status"], "failed")
        self.assertFalse(self.staging.exists())
        self.assertFalse(self.release.exists())
        self.assertEqual(self.current.resolve(strict=True), self.old)

    def test_mismatched_commit_fails_before_backup_or_switch(self):
        self.assertEqual(self._run_worker("b" * 40)["errorCode"], "system_update_manifest_invalid")
        self.assertFalse(self.staging.exists())
        self.backup.assert_not_called()
        self.restart.assert_not_called()
        self.assertEqual(self.current.resolve(), self.old)

    def test_short_commit_is_rejected(self):
        self.assertEqual(self._run_worker(self.revision[:7])["errorCode"], "system_update_manifest_invalid")
        self.backup.assert_not_called()

    def test_dependency_failure_removes_only_new_release(self):
        self.run.side_effect = [self.run.return_value, subprocess.CalledProcessError(1, "uv")]
        self.assertEqual(self._run_worker()["status"], "failed")
        self.assertFalse(self.release.exists())
        self.assertFalse(self.staging.exists())
        self.assertEqual(self.current.resolve(strict=True), self.old)

    def test_replaced_directory_is_not_owned_by_the_failed_job(self):
        def install(command, **_kwargs):
            if command[0] == "uv":
                self.release.rename(self.root / "moved")
                self.release.mkdir()
                (self.release / "existing").write_text("keep")
                raise subprocess.CalledProcessError(1, command)
            return self.run.return_value

        self.run.side_effect = install
        self.assertEqual(self._run_worker()["status"], "failed")
        self.assertEqual((self.release / "existing").read_text(), "keep")
        self.assertEqual(self.current.resolve(strict=True), self.old)

    def test_failed_restart_restores_original_release(self):
        self.restart.side_effect = ReleaseError("system_update_health_failed", "health failed", 503)
        self.assertEqual(self._run_worker()["errorCode"], "system_update_health_failed")
        self.rollback.assert_called_once_with("0.1.3")
        self.assertEqual(self.current.resolve(strict=True), self.old)
        self.assertFalse(self.release.exists())

    def test_unverified_rollback_keeps_both_releases(self):
        self.restart.side_effect = ReleaseError("system_update_health_failed", "health failed", 503)
        self.rollback.side_effect = ReleaseError("system_update_rollback_failed", "rollback failed", 503)
        self.assertEqual(self._run_worker()["errorCode"], "system_update_rollback_failed")
        self.assertTrue(self.old.exists())
        self.assertTrue(self.release.exists())

    def test_matching_commit_switches_current_and_keeps_both_releases(self):
        self.assertEqual(self._run_worker()["status"], "succeeded")
        self.assertEqual(self.download_urls, [
            "https://github.com/shiyi-work/fuwu/releases/download/v0.1.4/fuwu-update-0.1.4.tar.gz",
            "https://github.com/shiyi-work/fuwu/releases/download/v0.1.4/SHA256SUMS",
        ])
        self.assertEqual(self.current.resolve(strict=True), self.release)
        self.assertTrue(self.old.exists())
        self.assertFalse(self.staging.exists())
        self.restart.assert_called_once_with("0.1.4")
