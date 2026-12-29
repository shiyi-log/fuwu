from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ.setdefault("FUWU_AUTH_TOKENS", json.dumps({"reader": ["release.storage.read"], "admin": ["release.storage.read", "release.storage.publish", "release.storage.rollback", "projects.manage", "superadmin"]}))

import django

django.setup()

from django.test import Client, override_settings  # noqa: E402

from fuwu_service.administration import administration_store  # noqa: E402
from release_api import views  # noqa: E402


class DjangoApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["FUWU_DATABASE"] = str(Path(self.tmp.name) / "fuwu.sqlite3")
        os.environ["FUWU_STAGING_DIR"] = str(Path(self.tmp.name) / "staging")
        Path(os.environ["FUWU_STAGING_DIR"]).mkdir()
        views.get_service.cache_clear()
        self.client = Client()

    def tearDown(self) -> None:
        views.get_service.cache_clear()
        self.tmp.cleanup()

    def _job(self) -> str:
        job = Path(os.environ["FUWU_STAGING_DIR"]) / "api-job"
        job.mkdir()
        body = b"api-asset"
        digest = hashlib.sha256(body).hexdigest()
        manifest = {"schemaVersion": 1, "repository": "example-org/sample-app", "version": "0.0.1", "tag": "v0.0.1", "revision": "b" * 40, "releaseId": "api-rel", "draft": False, "prerelease": False, "assets": {"python": [{"path": "sample-app.tar.gz", "sha256": digest, "size": len(body)}]}}
        (job / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        (job / "SHA256SUMS").write_text(f"{digest}  sample-app.tar.gz\n", encoding="utf-8")
        (job / "sample-app.tar.gz").write_bytes(body)
        return "api-job"

    def test_auth_health_and_publish_routes(self) -> None:
        self.assertEqual(self.client.get("/healthz").status_code, 200)
        self.assertEqual(self.client.get("/api/projects").status_code, 401)
        response = self.client.post("/api/release-storage/publish", data=json.dumps({"project": "sample-app", "version": "0.0.1", "channel": "stable", "staging_ref": self._job()}), content_type="application/json", HTTP_AUTHORIZATION="Bearer admin", HTTP_IDEMPOTENCY_KEY="api-req")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["job"]["progress"], 100)
        releases = self.client.get("/api/releases?project=sample-app", HTTP_AUTHORIZATION="Bearer reader")
        self.assertEqual(releases.status_code, 200)
        item = releases.json()["items"][0]
        self.assertTrue(item["latest"])
        self.assertEqual(item["objectHeadStatus"], "verified")

        with patch.object(views.get_service().store, "head_object") as head:
            metadata = self.client.get("/api/releases?project=sample-app&verifyObjects=false", HTTP_AUTHORIZATION="Bearer reader")
            head.assert_not_called()
        self.assertEqual(metadata.status_code, 200)
        self.assertEqual(metadata.json()["items"], [{key: value for key, value in item.items() if key != "objectHeadStatus"}])

        invalid = self.client.get("/api/releases?project=sample-app&verifyObjects=invalid", HTTP_AUTHORIZATION="Bearer reader")
        self.assertEqual(invalid.status_code, 422)
        self.assertEqual(invalid.json()["code"], "invalid_verify_objects")

    def test_storage_settings_route_is_registered_in_django(self) -> None:
        response = self.client.patch(
            "/api/settings/storage",
            data=json.dumps({}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["code"], "unauthorized")

    def test_sync_latest_route_denies_anonymous_and_read_only_callers(self) -> None:
        service = views.get_service()
        with patch.dict(os.environ, {"FUWU_AUTH_TOKENS": json.dumps({"reader": ["release.storage.read"]})}), \
             patch("fuwu_service.api._github_authorizations") as github_store, \
             patch.object(service, "sync_latest_github_release") as sync_latest:
            for authorization, expected in ((None, 401), ("Bearer reader", 403)):
                with self.subTest(authorization=authorization):
                    headers = {"HTTP_AUTHORIZATION": authorization} if authorization else {}
                    response = self.client.post(
                        "/api/release-storage/sync-latest",
                        data=json.dumps({"project": "sample-app"}),
                        content_type="application/json",
                        **headers,
                    )
                    self.assertEqual(response.status_code, expected)
                    self.assertEqual(response["Cache-Control"], "no-store")
            github_store.assert_not_called()
            sync_latest.assert_not_called()

    def test_sync_latest_route_queues_project_scoped_job(self) -> None:
        service = views.get_service()
        service.create_project(
            {"id": "sample-app", "name": "Sample app", "repository": "example-org/sample-app"},
            actor="test-admin",
            request_id="django-create-project",
        )
        result = {"jobId": "a" * 32, "project": "sample-app", "channel": "beta", "status": "queued"}
        with patch.dict(os.environ, {"FUWU_AUTH_TOKENS": json.dumps({"publisher": ["release.storage.publish"]})}), \
             patch("fuwu_service.api.queue_release_sync", return_value=result) as queue_job:
            response = self.client.post(
                "/api/release-storage/sync-latest",
                data=json.dumps({"project": "sample-app", "channel": "beta"}),
                content_type="application/json",
                HTTP_AUTHORIZATION="Bearer publisher",
                HTTP_X_REQUEST_ID="caller-supplied-id",
            )
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json(), {"job": result})
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(queue_job.call_args.args, ("sample-app", "beta"))
        self.assertTrue(queue_job.call_args.kwargs["actor"].startswith("token-"))

    def test_sync_job_route_requires_publish_permission_and_project_scope(self) -> None:
        service = views.get_service()
        service.create_project(
            {"id": "sample-app", "name": "Sample app", "repository": "example-org/sample-app"},
            actor="test-admin",
            request_id="django-create-project",
        )
        job = {"jobId": "a" * 32, "status": "running", "project": "sample-app", "channel": "stable"}
        with patch.dict(os.environ, {"FUWU_AUTH_TOKENS": json.dumps({"publisher": ["release.storage.publish"], "reader": ["release.storage.read"]})}), \
             patch("fuwu_service.api.get_release_sync_job", return_value=job) as get_job:
            response = self.client.get(
                f"/api/release-storage/sync-jobs/{'a' * 32}?project=sample-app",
                HTTP_AUTHORIZATION="Bearer publisher",
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {"job": job})
            get_job.assert_called_once_with("a" * 32, project="sample-app")
            self.assertEqual(self.client.get(
                f"/api/release-storage/sync-jobs/{'a' * 32}?project=sample-app",
                HTTP_AUTHORIZATION="Bearer reader",
            ).status_code, 403)

    def test_repository_migration_route_requires_secure_superadmin_and_updates_project(self) -> None:
        service = views.get_service()
        service.create_project(
            {"id": "heyue", "name": "Heyue", "repository": "shiyi-log/heyue"},
            actor="test-admin",
            request_id="create-heyue",
        )
        body = json.dumps({"from_repository": "shiyi-log/heyue", "to_repository": "shiyi-work/heyue"})
        with override_settings(SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https")):
            response = self.client.post(
                "/api/projects/heyue/repository-migration",
                data=body,
                content_type="application/json",
                HTTP_AUTHORIZATION="Bearer admin",
                HTTP_X_FORWARDED_PROTO="https",
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["repository"], "shiyi-work/heyue")
        self.assertEqual(service.repository.list_audit("heyue")[0]["event_type"], "project_repository_migrated")

    def _migrate(self, body: dict, *, token: str = "admin", secure: bool = True):
        return self.client.post(
            "/api/projects/sample-app/repository-migration",
            data=json.dumps(body),
            content_type="application/json",
            secure=secure,
            REMOTE_ADDR="192.0.2.1",
            HTTP_AUTHORIZATION=f"Bearer {token}" if token else "",
            HTTP_X_REQUEST_ID="caller-supplied-id",
        )

    def test_migration_with_history_requires_explicit_opt_in_and_audits_only_success(self) -> None:
        self.enterContext(patch.dict(os.environ, {
            "FUWU_STORAGE": "memory",
            "FUWU_RELEASE_SYNC_DIR": str(Path(self.tmp.name) / "locks"),
        }))
        service = views.get_service()
        service.publish(
            {"project": "sample-app", "version": "0.0.1", "channel": "stable", "staging_ref": self._job()},
            actor="test-admin", request_id="publish-before-migration",
        )
        request = {"from_repository": "example-org/sample-app", "to_repository": "new-org/sample-app"}
        for body in (request, {**request, "preserve_history": False}):
            response = self._migrate(body)
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.json()["code"], "project_repository_migration_conflict")
            self.assertEqual(service.repository.get_project("sample-app")["repository"], request["from_repository"])
        response = self._migrate({**request, "preserve_history": True})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["repository"], request["to_repository"])
        events = [e for e in service.repository.list_audit("sample-app")
                  if e["event_type"] == "project_repository_migrated"]
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertTrue(event["actor"].startswith("token-"))
        self.assertRegex(event["request_id"], r"^req-[0-9a-f]{24}$")
        self.assertEqual(event["details"]["from_repository"], request["from_repository"])
        self.assertEqual(event["details"]["to_repository"], request["to_repository"])
        self.assertIs(event["details"]["preserve_history"], True)
        self.assertEqual(event["details"]["release_count"], 1)
        self.assertEqual(event["details"]["channels"], ["stable"])
        logs = administration_store().logs(project_id="sample-app", category="project")
        self.assertEqual([row["status_code"] for row in logs], [200, 409, 409])
        self.assertEqual(logs[0]["actor"], event["actor"])
        self.assertEqual(logs[0]["request_id"], event["request_id"])
        self.assertNotIn("caller-supplied-id", json.dumps([events, logs]))

    def test_repository_migration_rejects_unsafe_or_scoped_requests_before_service(self) -> None:
        service = views.get_service()
        body = {"from_repository": "example-org/sample-app", "to_repository": "new-org/sample-app",
                "preserve_history": True}
        tokens = {"manager": ["projects.manage"], "role-only": ["superadmin"],
                  "admin": ["superadmin", "projects.manage"]}
        with patch.dict(os.environ, {"FUWU_AUTH_TOKENS": json.dumps(tokens)}), \
             patch.object(service, "migrate_project_repository") as migrate:
            for token, expected in (("", 401), ("manager", 403), ("role-only", 403)):
                with self.subTest(token=token):
                    self.assertEqual(self._migrate(body, token=token).status_code, expected)
            with patch.object(views.RBAC, "project_scope", return_value=["sample-app"]):
                self.assertEqual(self._migrate(body).status_code, 403)
                legacy = {k: body[k] for k in ("from_repository", "to_repository")}
                self.assertEqual(self._migrate(legacy).status_code, 403)
            response = self._migrate(body, secure=False)
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json()["code"], "secure_transport_required")
            migrate.assert_not_called()

    def test_repository_migration_rejects_unknown_fields_and_non_boolean_flag(self) -> None:
        request = {"from_repository": "example-org/sample-app", "to_repository": "new-org/sample-app"}
        invalid = [{**request, "preserve_history": value} for value in (1, 0, "true", "false", None, [], {})]
        invalid.extend([{"preserve_history": True}, {**request, "preserve_history": True, "force": True}])
        with patch.object(views.get_service(), "migrate_project_repository") as migrate:
            for body in invalid:
                with self.subTest(body=body):
                    response = self._migrate(body)
                    self.assertEqual(response.status_code, 422)
                    self.assertEqual(response.json()["code"], "invalid_project_repository_migration")
            migrate.assert_not_called()
        response = self.client.patch(
            "/api/projects/sample-app", data=json.dumps({"repository": request["to_repository"]}),
            content_type="application/json", secure=True, HTTP_AUTHORIZATION="Bearer admin",
        )
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["code"], "invalid_project_request")


if __name__ == "__main__":
    unittest.main()
