"""发行恢复、跨渠道推广和读取一致性的离线回归测试。"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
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

    def migrate_source(self, source="owner/demo", target="new/demo"):
        return self.service.migrate_project_repository(
            "demo", source, target, actor="tester", request_id="source-change", preserve_history=True,
        )

    def assert_not_migrated(self):
        self.assertEqual(self.repository.get_project("demo")["repository"], "owner/demo")
        self.assertEqual(self.repository.conn.execute("SELECT count(*) FROM release_source_bindings").fetchone()[0], 0)
        self.assertFalse(any(r["event_type"] == "project_repository_migrated"
                             for r in self.repository.list_audit("demo")))

    def test_existing_database_adds_no_historical_trust_until_explicit_migration(self):
        self.publish(self.stage(), "publish")
        before = self.repository.repository_history("demo")
        # Simulate an existing pre-feature database. Startup must not trust all legacy rows.
        self.repository.conn.execute("DROP TABLE release_source_bindings")
        self.repository._migrate()
        self.repository._migrate()
        self.assertEqual(self.repository.repository_history("demo"), before)
        self.assert_not_migrated()
        self.assertEqual(self.migrate_source()[0], 200)
        self.assertEqual(self.repository.get_latest("demo", "stable"), before.pointers[0])
        self.assertEqual(self.repository.list_artifacts(before.releases[0]["id"]),
                         before.artifacts[before.releases[0]["id"]])

    def test_repository_requires_transaction_even_for_empty_migration(self):
        self.repository.create_project({"id": "demo", "name": "Demo", "repository": "owner/demo"})
        with self.assertRaisesRegex(RuntimeError, "requires a transaction"):
            self.repository.migrate_project_repository("demo", "owner/demo", "new/demo")
        self.assert_not_migrated()

    def test_audit_write_failure_rolls_back_pins_and_source_then_allows_retry_and_reverse(self):
        self.publish(self.stage(), "publish")
        original = self.store.objects.copy()
        with patch.object(self.repository, "audit_event", side_effect=RuntimeError("interrupted")), \
                self.assertRaisesRegex(RuntimeError, "interrupted"):
            self.migrate_source()
        self.assert_not_migrated()
        self.assertEqual(self.migrate_source()[0], 200)
        with self.assertRaises(ReleaseError) as stale:
            self.migrate_source()
        self.assertEqual(stale.exception.code, "project_repository_mismatch")
        self.assertEqual(self.migrate_source("new/demo", "owner/demo")[0], 200)
        self.assertEqual(self.repository.get_project("demo")["repository"], "owner/demo")
        self.assertEqual(self.repository.conn.execute("SELECT count(*) FROM release_source_bindings").fetchone()[0], 1)
        self.assertEqual(self.store.objects, original)
        events = [r for r in self.repository.list_audit("demo") if r["event_type"] == "project_repository_migrated"]
        self.assertEqual(len(events), 2)

    def test_migration_refuses_duplicate_target_busy_service_and_same_source(self):
        self.publish(self.stage(), "publish")
        self.service.create_project({"id": "other", "name": "Other", "repository": "new/demo"},
                                    actor="tester", request_id="other")
        for target, code in [("https://github.com/New/Demo.git", "project_repository_conflict"),
                             ("OWNER/DEMO", "project_repository_migration_conflict"),
                             ("Owner/Demo.GIT", "project_repository_migration_conflict"),
                             ("third/demo.git.Git", "invalid_repository")]:
            with self.subTest(target=target):
                with self.assertRaises(ReleaseError) as error:
                    self.migrate_source(target=target)
                self.assertEqual(error.exception.code, code)
        with self.service.mutation(), self.assertRaises(ReleaseError) as busy:
            self.migrate_source(target="third/demo")
        self.assertEqual(busy.exception.code, "release_mutation_in_progress")
        self.assert_not_migrated()

    def test_migration_audits_canonical_repository(self):
        self.publish(self.stage(), "publish")
        _, project = self.migrate_source(target="https://github.com/New/Demo.GIT")
        self.assertEqual(project["repository"], "new/demo")
        self.assertEqual(self.repository.list_audit("demo")[0]["details"]["to_repository"], project["repository"])

    def test_legacy_git_suffix_conflicts_even_if_registered_during_preflight(self):
        self.publish(self.stage(), "publish")
        self.repository.create_project({"id": "other", "name": "Other", "repository": "other/demo"})
        read = self.store.get_object

        def register_legacy_target(key):
            if key == self.pointer_key:
                with self.repository.conn:
                    self.repository.conn.execute("UPDATE projects SET repository='new/demo.git' WHERE id='other'")
            return read(key)

        with patch.object(self.store, "get_object", side_effect=register_legacy_target):
            with self.assertRaises(ReleaseError) as changed:
                self.migrate_source()
        self.assertEqual(changed.exception.code, "project_repository_conflict")
        with patch.object(self.store, "get_object") as get, self.assertRaises(ReleaseError) as duplicate:
            self.migrate_source()
        get.assert_not_called()
        self.assertEqual((duplicate.exception.code, duplicate.exception.status), ("project_repository_conflict", 409))
        self.assert_not_migrated()

    def test_legacy_repeated_git_suffix_only_blocks_a_colliding_target(self):
        self.publish(self.stage(), "publish")
        self.repository.create_project({"id": "other", "name": "Other", "repository": "other/demo"})
        with self.repository.conn:
            self.repository.conn.execute("UPDATE projects SET repository='other/demo.git.git' WHERE id='other'")
        with self.assertRaises(ReleaseError) as conflict:
            self.migrate_source(target="Other/Demo")
        self.assertEqual(conflict.exception.code, "project_repository_conflict")
        self.assert_not_migrated()
        self.assertEqual(self.migrate_source()[0], 200)
        self.assertEqual(self.repository.get_project("other")["repository"], "other/demo.git.git")

    def test_reader_never_observes_an_aborted_migration(self):
        self.publish(self.stage(), "publish")
        audit_started, reading, resume = threading.Event(), threading.Event(), threading.Event()

        def abort(*args, **kwargs):
            audit_started.set()
            self.assertTrue(resume.wait(5))
            raise RuntimeError("audit aborted")

        def read():
            reading.set()
            project = self.repository.get_project("demo")
            release = self.repository.get_release("demo", "1.0.0", "stable")
            return project["repository"], release["original_repository"]

        with patch.object(self.repository, "audit_event", side_effect=abort), \
                ThreadPoolExecutor(max_workers=2) as pool:
            write = pool.submit(self.migrate_source)
            try:
                self.assertTrue(audit_started.wait(5))
                reader = pool.submit(read)
                self.assertTrue(reading.wait(5))
                # A separate connection may return the old state immediately.
                # A shared one must wait for rollback.
                try:
                    self.assertEqual(reader.result(timeout=0.2), ("owner/demo", None))
                except TimeoutError:
                    pass
            finally:
                resume.set()
            with self.assertRaisesRegex(RuntimeError, "audit aborted"):
                write.result(timeout=5)
            self.assertEqual(reader.result(timeout=5), ("owner/demo", None))
        self.assert_not_migrated()

    def test_wrong_historical_key_with_identical_bytes_blocks_rollback(self):
        self.publish(self.stage(), "first")
        self.migrate_source()
        self.publish(self.stage("1.1.0", repository="new/demo"), "second")
        old = "releases/demo/v1.0.0/app.tgz"
        other = "releases/demo/v2.0.0/app.tgz"
        self.store.objects[other] = self.store.objects[old]
        with self.repository.conn:
            self.repository.conn.execute("UPDATE artifacts SET object_key=? WHERE object_key=?", (other, old))
        before = self.repository.get_latest("demo", "stable")
        objects = self.store.objects.copy()
        with self.assertRaises(ReleaseError) as failed:
            self.rollback()
        self.assertEqual(failed.exception.code, "storage_verification_failed")
        self.assertEqual(self.repository.get_latest("demo", "stable"), before)
        self.assertEqual(self.store.objects, objects)
        statuses = {row["version"]: row["objectHeadStatus"] for row in self.service.releases()}
        self.assertEqual(statuses, {"1.0.0": "unverified", "1.1.0": "verified"})

    def test_migration_rejects_changed_objects_and_cross_version_keys_without_writes(self):
        self.publish(self.stage(), "publish")
        for key in self.pointer_key, self.manifest_key, "releases/demo/v1.0.0/app.tgz":
            with self.subTest(key=key), patch.dict(self.store.objects, {key: (b"bad", safe_digest(b"bad"))}):
                with self.assertRaises(ReleaseError):
                    self.migrate_source()
                self.assert_not_migrated()
        self.store.objects["releases/demo/v2.0.0/app.tgz"] = self.store.objects["releases/demo/v1.0.0/app.tgz"]
        with self.repository.conn:
            self.repository.conn.execute(
                "UPDATE artifacts SET object_key='releases/demo/v2.0.0/app.tgz' WHERE name='app.tgz'"
            )
        with self.assertRaises(ReleaseError) as changed:
            self.migrate_source()
        self.assertEqual(changed.exception.code, "storage_verification_failed")
        self.assert_not_migrated()

    def test_invalid_channel_history_is_rejected_before_migration(self):
        self.publish(self.stage(), "publish")
        history = self.repository.repository_history("demo")
        pointer, = history.pointers
        release, = history.releases
        for reason, snapshot in (
            ("missing pointer", history._replace(pointers=[])),
            ("wrong release", history._replace(pointers=[{**pointer, "release_pk": "unknown"}])),
            ("unpublished", history._replace(releases=[{**release, "status": "pending"}])),
        ):
            with self.subTest(reason=reason), patch.object(self.repository, "repository_history", return_value=snapshot):
                with self.assertRaises(ReleaseError) as err:
                    self.migrate_source()
                self.assertEqual(err.exception.code, "project_repository_migration_conflict")
                self.assert_not_migrated()

    def test_migration_rechecks_local_snapshot_after_preflight(self):
        self.publish(self.stage(), "publish")
        read = self.store.get_object

        def concurrent_change(key):
            if key == self.pointer_key:
                self.assertFalse(self.repository.conn.in_transaction)
                with self.repository.conn:
                    self.repository.conn.execute("UPDATE latest SET updated_at='moved'")
            return read(key)

        with patch.object(self.store, "get_object", side_effect=concurrent_change), self.assertRaises(ReleaseError) as err:
            self.migrate_source()
        self.assertEqual(err.exception.code, "project_repository_migration_conflict")
        self.assert_not_migrated()

    def test_preflight_rejects_type_change_even_if_python_values_compare_equal(self):
        self.publish(self.stage(), "publish")
        read = self.store.get_object
        manifest = json.loads(read(self.manifest_key))
        self.assertIs(type(manifest["schemaVersion"]), int)
        manifest["schemaVersion"] = True

        def change_type(key):
            if key == self.pointer_key:
                with self.repository.conn:
                    self.repository.conn.execute("UPDATE releases SET manifest_json=?", (json.dumps(manifest),))
            return read(key)

        with patch.object(self.store, "get_object", side_effect=change_type), self.assertRaises(ReleaseError) as err:
            self.migrate_source()
        self.assertEqual(err.exception.code, "project_repository_migration_conflict")
        self.assert_not_migrated()

    def test_changed_historical_row_cannot_fall_back_to_current_repository(self):
        self.publish(self.stage(), "publish")
        self.migrate_source()
        manifest = json.loads(self.store.get_object(self.manifest_key))
        manifest["repository"] = "new/demo"
        with self.repository.conn:
            self.repository.conn.execute("UPDATE releases SET repository=?, manifest_json=?",
                                         ("new/demo", json.dumps(manifest)))
        for action in (
            lambda: self.service.public_download("demo", "1.0.0", "app.tgz"),
            lambda: self.service.deployment_artifact("demo", "stable", "1.0.0", "app.tgz"),
            lambda: self.service.public_latest_download("demo", "stable"),
            lambda: self.migrate_source("new/demo", "third/demo"),
            self.rollback,
        ):
            with self.subTest(action=action), self.assertRaises(ReleaseError) as err:
                action()
            self.assertEqual(err.exception.code, "storage_verification_failed")
        self.assertEqual(json.loads(self.service.public_versions("demo")["body"])["versions"], [])
        self.assertEqual(self.repository.get_project("demo")["repository"], "new/demo")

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
