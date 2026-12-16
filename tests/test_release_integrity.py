"""发行恢复、跨渠道推广和读取一致性的离线回归测试。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from fuwu_service.core import MemoryObjectStore, ReleaseError, ReleaseService, SQLiteRepository, json_bytes, safe_digest


class ReleaseIntegrityTests(unittest.TestCase):
    first_time = "2026-11-10T01:00:00Z"
    later_time = "2026-11-10T01:00:20Z"
    manifest_key = "releases/demo/v1.0.0/manifest.json"
    pointer_key = "releases/demo/stable/latest.json"

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"FUWU_RELEASE_SYNC_DIR": str(root / "locks")}))
        self.repository = SQLiteRepository()
        self.addCleanup(self.repository.conn.close)
        self.store = MemoryObjectStore()
        self.service = ReleaseService(self.repository, self.store, staging_dir=root / "staging")

    def stage(self, version="1.0.0", *, path="app.tgz", **fields):
        job = self.service.staging_dir / version
        asset = job / path
        asset.parent.mkdir(parents=True, exist_ok=True)
        body = version.encode()
        digest = safe_digest(body)
        asset.write_bytes(body)
        (job / "SHA256SUMS").write_text(f"{digest}  {path}\n")
        (job / "manifest.json").write_bytes(json_bytes({
            "schemaVersion": 1, "repository": "Owner/Demo", "version": version, "tag": "v" + version,
            "revision": "b" * 40, "releaseId": "id-" + version, "draft": False, "prerelease": False,
            "assets": {"python": {"path": path, "sha256": digest, "size": len(body)}},
            **fields,
        }))
        return {"project": "demo", "version": version, "staging_ref": version}

    def publish(self, request, request_id, channel="stable"):
        return self.service.publish({**request, "channel": channel}, actor="tester", request_id=request_id)

    def rollback(self):
        return self.service.rollback(
            {"project": "demo", "version": "1.0.0", "confirm": True, "reason": "回归验证"},
            actor="tester", request_id="rollback",
        )

    def test_default_times_survive_database_failure_retry_and_promotion(self):
        request = self.stage(repository="https://github.com/Owner/Demo.git")
        with patch("fuwu_service.release_service.now_iso", return_value=self.first_time), \
             patch.object(self.repository, "set_latest", side_effect=RuntimeError), \
             self.assertRaises(ReleaseError) as error:
            self.publish(request, "retry", "beta")
        self.assertEqual(error.exception.code, "publication_finalize_failed")
        original = self.store.get_object(self.manifest_key)
        self.assertEqual(json.loads(original)["repository"], "owner/demo")
        self.assertIsNone(self.repository.get_latest("demo", "beta"))
        with patch("fuwu_service.release_service.now_iso", return_value=self.later_time):
            status, retried = self.publish(request, "retry", "beta")
            self.assertEqual(status, 201)
            self.assertEqual(self.publish(request, "new-id", "beta")[0], 200)
            status, promoted = self.publish(request, "promote")
        self.assertEqual(status, 201)
        self.assertEqual(promoted["release"]["digest"], retried["release"]["digest"])
        self.assertEqual(self.store.get_object(self.manifest_key), original)
        pointer = json.loads(self.service.public_latest_download("demo", "stable")["body"])
        self.assertEqual(pointer["publishedAt"], self.first_time)
        self.assertEqual(pointer["manifestSha256"], safe_digest(original))

    def test_rediscovery_does_not_change_generated_timestamps(self):
        self.stage()
        self.repository.ensure_project("demo", repository="owner/demo")
        job = self.service.staging_dir / "1.0.0"
        files = ["manifest.json", "app.tgz", "SHA256SUMS"]
        release = {
            "tag_name": "v1.0.0", "draft": False, "prerelease": False,
            "assets": [{"id": i, "name": name} for i, name in enumerate(files, start=1)],
        }

        def sync(channel, when):
            with patch("fuwu_service.github_releases.urllib.request.build_opener") as client, \
                 patch("fuwu_service.release_service.now_iso", return_value=when), \
                 patch("fuwu_service.validation.now_iso", return_value=when):
                client.return_value.open.side_effect = [
                    BytesIO(json_bytes([release])), BytesIO((job / files[0]).read_bytes()),
                    BytesIO(json_bytes(release)), BytesIO((job / files[1]).read_bytes()),
                    BytesIO((job / files[2]).read_bytes()),
                ]
                return self.service.sync_latest_github_release(
                    "demo", "owner/demo", channel, actor="tester", request_id=channel + when,
                )

        self.assertEqual(sync("beta", self.first_time)[0], 201)
        self.assertEqual(sync("stable", self.later_time)[0], 201)
        self.assertEqual(sync("stable", self.first_time)[1]["status"], "already_published")
        self.assertEqual(json.loads(self.store.get_object(self.manifest_key))["verifiedAt"], self.first_time)

    def test_explicit_timestamp_changes_conflict_even_across_channels(self):
        self.publish(self.stage(publishedAt=self.first_time, verifiedAt=self.first_time), "initial")
        original = self.store.objects.copy()
        for field in ("publishedAt", "verifiedAt"):
            request = self.stage(**{field: self.later_time})
            for channel in ("stable", "beta"):
                with self.subTest(field=field, channel=channel), self.assertRaises(ReleaseError) as error:
                    self.publish(request, field + channel, channel)
                self.assertEqual(error.exception.status, 409)
        self.assertEqual(self.store.objects, original)

    def test_legacy_repository_spelling_preserves_immutable_bytes(self):
        request = self.stage()
        self.publish(request, "initial")
        legacy = "https://github.com/Owner/Demo.git"
        manifest = json.loads(self.store.get_object(self.manifest_key))
        manifest["repository"] = legacy
        body = json_bytes(manifest)
        self.store.objects[self.manifest_key] = (body, safe_digest(body))
        pointer = json.loads(self.store.get_object(self.pointer_key))
        pointer["manifestSha256"] = safe_digest(body)
        self.store.put_object(self.pointer_key, json_bytes(pointer))
        with self.repository.conn:
            self.repository.conn.execute("UPDATE releases SET repository=?, manifest_json=?", (legacy, body.decode()))
        self.assertEqual(self.service.public_latest_download("demo", "stable")["body"], json_bytes(pointer))
        self.assertEqual(self.publish(request, "promote", "beta")[0], 201)
        self.publish(self.stage("1.1.0"), "new")
        self.assertEqual(self.rollback()[0], 200)
        self.assertEqual(self.store.get_object(self.manifest_key), body)
        self.assertEqual(self.service.public_latest_download("demo", "stable")["body"], json_bytes(pointer))

    def test_wrong_restored_manifest_cannot_move_pointer(self):
        self.publish(self.stage(), "first")
        self.publish(self.stage("1.1.0"), "second")
        self.store.objects[self.manifest_key] = self.store.objects["releases/demo/v1.1.0/manifest.json"]
        current = self.store.get_object(self.pointer_key)
        with self.assertRaises(ReleaseError) as error:
            self.rollback()
        self.assertEqual(error.exception.code, "storage_verification_failed")
        self.assertEqual(self.store.get_object(self.pointer_key), current)
        self.assertEqual(self.repository.get_latest("demo", "stable")["version"], "1.1.0")
        self.assertIsNone(self.repository.idempotency_get("rollback"))
        self.assertEqual(self.repository.list_audit()[0]["event_type"], "rollback_failed")
        statuses = {row["version"]: row["objectHeadStatus"] for row in self.service.releases()}
        self.assertEqual(statuses, {"1.0.0": "unverified", "1.1.0": "verified"})

    def test_check_size_and_digest_of_every_head_without_duplicate_requests(self):
        request = self.stage()
        self.publish(request, "stable")
        self.publish(request, "beta", "beta")
        for key, (body, digest) in self.store.objects.copy().items():
            if key.endswith("/latest.json"):
                continue
            for bad_metadata in ((body + b" ", digest), (body, "0" * 64)):
                with self.subTest(key=key), patch.object(self.store, "head_object", wraps=self.store.head_object) as head:
                    self.store.objects[key] = bad_metadata
                    self.assertEqual([row["objectHeadStatus"] for row in self.service.releases()], ["unverified"] * 2)
                    self.assertEqual(head.call_count, 3)
                    self.store.objects[key] = (body, digest)

    def test_incomplete_artifact_index_blocks_rollback(self):
        self.publish(self.stage(), "first")
        self.publish(self.stage("1.1.0"), "second")
        with self.repository.conn:
            self.repository.conn.execute("DELETE FROM artifacts WHERE object_key=?", ("releases/demo/v1.0.0/app.tgz",))
        with self.assertRaises(ReleaseError) as error:
            self.rollback()
        self.assertEqual(error.exception.code, "storage_verification_failed")
        self.assertEqual(self.repository.get_latest("demo", "stable")["version"], "1.1.0")
        statuses = {row["version"]: row["objectHeadStatus"] for row in self.service.releases()}
        self.assertEqual(statuses, {"1.0.0": "unverified", "1.1.0": "verified"})

    def test_nested_path_fails_before_upload_or_creation_of_release(self):
        with self.assertRaises(ReleaseError) as error:
            self.publish(self.stage(path="dist/app.tgz"), "nested")
        self.assertEqual(error.exception.code, "invalid_asset_path")
        self.assertFalse(self.store.objects)
        self.assertFalse(self.repository.list_releases())

    def test_inactive_project_has_no_downloadable_assets(self):
        self.publish(self.stage(), "first")
        self.repository.update_project("demo", {"active": False})
        for name in ("app.tgz", "manifest.json", "SHA256SUMS"):
            with self.subTest(name=name), self.assertRaises(ReleaseError) as error:
                self.service.public_download("demo", "1.0.0", name)
            self.assertEqual(error.exception.status, 404)
