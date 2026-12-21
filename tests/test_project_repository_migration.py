from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fuwu_service.core import MemoryObjectStore, ReleaseError, ReleaseService, SQLiteRepository


class ProjectRepositoryMigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.enterContext(patch.dict(os.environ, {"FUWU_RELEASE_SYNC_DIR": str(Path(self.tmp.name) / "locks")}))
        self.repository = SQLiteRepository(Path(self.tmp.name) / "fuwu.sqlite3")
        self.addCleanup(self.repository.conn.close)
        self.service = ReleaseService(self.repository, MemoryObjectStore(), staging_dir=Path(self.tmp.name) / "staging")
        self.service.create_project(
            {"id": "heyue", "name": "Heyue", "repository": "shiyi-log/heyue"},
            actor="test-admin",
            request_id="create-heyue",
        )

    def test_migration_changes_repository_and_audits(self) -> None:
        status, project = self.service.migrate_project_repository(
            "heyue",
            "shiyi-log/heyue",
            "shiyi-work/heyue",
            actor="test-admin",
            request_id="migrate-heyue",
        )
        self.assertEqual(status, 200)
        self.assertEqual(project["repository"], "shiyi-work/heyue")
        self.assertEqual(self.repository.list_audit("heyue")[0]["event_type"], "project_repository_migrated")

    def test_migration_requires_empty_release_history(self) -> None:
        self.repository.conn.execute(
            "INSERT INTO releases VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "release", "heyue", "1.0.0", "stable", "shiyi-log/heyue", "v1.0.0", "a" * 40,
                "release", "2026-12-21T00:00:00Z", "b" * 64,
                "releases/heyue/v1.0.0/manifest.json", "published", "{}",
            ),
        )
        self.repository.conn.commit()
        with self.assertRaises(ReleaseError) as error:
            self.service.migrate_project_repository(
                "heyue", "shiyi-log/heyue", "shiyi-work/heyue", actor="test-admin", request_id="blocked",
            )
        self.assertEqual(error.exception.code, "project_repository_migration_conflict")
        self.assertEqual(self.repository.get_project("heyue")["repository"], "shiyi-log/heyue")

    def test_same_repository_request_still_rejects_existing_release_history(self) -> None:
        self.repository.conn.execute(
            "INSERT INTO releases VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "release", "heyue", "1.0.0", "stable", "shiyi-log/heyue", "v1.0.0", "a" * 40,
                "release", "2026-12-21T00:00:00Z", "b" * 64,
                "releases/heyue/v1.0.0/manifest.json", "published", "{}",
            ),
        )
        self.repository.conn.commit()
        with self.assertRaises(ReleaseError) as error:
            self.service.migrate_project_repository(
                "heyue", "shiyi-log/heyue", "shiyi-log/heyue", actor="test-admin", request_id="same-release",
            )
        self.assertEqual(error.exception.code, "project_repository_migration_conflict")
        self.assertNotIn("project_repository_migrated", {item["event_type"] for item in self.repository.list_audit("heyue")})

    def test_same_repository_request_still_rejects_existing_latest_pointer(self) -> None:
        self.repository.conn.execute(
            "INSERT INTO releases VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "release", "heyue", "1.0.0", "stable", "shiyi-log/heyue", "v1.0.0", "a" * 40,
                "release", "2026-12-21T00:00:00Z", "b" * 64,
                "releases/heyue/v1.0.0/manifest.json", "published", "{}",
            ),
        )
        self.repository.conn.execute(
            "INSERT INTO latest VALUES (?,?,?,?,?,?,?)",
            ("heyue", "stable", "release", "1.0.0", "b" * 64, "releases/heyue/stable/latest.json", "2026-12-21T00:00:00Z"),
        )
        self.repository.conn.commit()
        with self.assertRaises(ReleaseError) as error:
            self.service.migrate_project_repository(
                "heyue", "shiyi-log/heyue", "shiyi-log/heyue", actor="test-admin", request_id="same-latest",
            )
        self.assertEqual(error.exception.code, "project_repository_migration_conflict")
        self.assertNotIn("project_repository_migrated", {item["event_type"] for item in self.repository.list_audit("heyue")})

    def test_migration_rejects_wrong_source(self) -> None:
        with self.assertRaises(ReleaseError) as error:
            self.service.migrate_project_repository(
                "heyue", "other/heyue", "shiyi-work/heyue", actor="test-admin", request_id="wrong-source",
            )
        self.assertEqual(error.exception.code, "project_repository_mismatch")


if __name__ == "__main__":
    unittest.main()
