import hashlib
import io
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
import django
django.setup()
from django.test import Client

from fuwu_service.accounts import AccountStore, get_account_store
from fuwu_service.administration import administration_store
from fuwu_service.api import handle_api
from fuwu_service.core import MemoryObjectStore, RBAC, ReleaseService, SQLiteRepository
from fuwu_service.server import ApiHandler
from fuwu_service.transport import is_encrypted_transport
from fuwu_service import accounts as account_module, administration as administration_module


class ManagementApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.environment = patch.dict(os.environ, {"FUWU_DATABASE": str(self.root / "test.sqlite3"), "FUWU_AUTH_TOKENS": "{}"})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.accounts = get_account_store()
        def close_cached_stores():
            key = str(self.root / "test.sqlite3")
            account = account_module._STORES.pop(key, None)
            if account:
                account.close()
            operation_store = administration_module._stores.pop(key, None)
            if operation_store:
                operation_store.conn.close()
        self.addCleanup(close_cached_stores)
        # These tests exercise HTTP integration, not password work-factor tuning.
        self.hasher_patch = patch("django.contrib.auth.hashers.PBKDF2PasswordHasher.iterations", 1000)
        self.hasher_patch.start()
        self.addCleanup(self.hasher_patch.stop)
        self.admin = self.accounts.bootstrap_superadmin("admin", "Strong-Admin-Password-2026", "管理员")
        self.service = ReleaseService(SQLiteRepository(self.root / "test.sqlite3"), MemoryObjectStore(), staging_dir=self.root / "staging")
        self.addCleanup(self.service.repository.conn.close)
        for project in ("alpha", "beta"):
            self.service.create_project({"id": project, "name": project, "repository": "owner/" + project}, actor="user:" + self.admin["id"], request_id="create-" + project)
        self.reader = self.accounts.create_user(self.admin["id"], {"username": "reader", "displayName": "只读", "password": "Strong-Reader-Password-2026",
            "roles": ["viewer"], "permissions": ["logs.read", "release.storage.read"], "project_ids": ["alpha"]})
        self.rbac = RBAC.from_env()

    def call(self, method, path, *, token=None, body=None, query=None, request_id="api-test", request_secure=False, request_https=False):
        return handle_api(self.service, self.rbac, method=method, path=path, query=query or {}, body=body or {},
            authorization="Bearer " + token if token else None, request_id=request_id, client_id="test-client",
            request_secure=request_secure, request_https=request_https)

    def login(self, username="admin", password="Strong-Admin-Password-2026"):
        status, result = self.call("POST", "/api/auth/login", body={"username": username, "password": password})
        self.assertEqual(status, 200, result)
        return result["data"]["accessToken"]

    def test_encrypted_transport_does_not_treat_loopback_as_https(self):
        self.assertFalse(is_encrypted_transport({}, tls=False, trust_forwarded_proto=False))
        self.assertTrue(is_encrypted_transport({}, tls=True, trust_forwarded_proto=False))
        self.assertTrue(is_encrypted_transport(
            {"X-Forwarded-Proto": "https"}, tls=False, trust_forwarded_proto=True,
        ))
        self.assertFalse(is_encrypted_transport(
            {"X-Forwarded-Proto": "https"}, tls=False, trust_forwarded_proto=False,
        ))

    def test_account_login_profile_and_logout_revoke_session(self):
        token = self.login()
        status, profile = self.call("GET", "/api/user/info", token=token)
        self.assertEqual(status, 200)
        self.assertEqual(profile["data"]["homePath"], "/projects")
        self.assertIn("superadmin", profile["data"]["roles"])
        self.assertIsNone(profile["data"]["project_ids"])
        self.assertEqual(self.call("POST", "/api/auth/logout", token=token)[0], 200)
        self.assertEqual(self.call("GET", "/api/projects", token=token)[0], 401)

    def test_system_update_check_requires_dedicated_permission(self):
        admin_token = self.login()
        reader_token = self.login("reader", "Strong-Reader-Password-2026")
        result = {
            "currentVersion": "0.1.0",
            "latestVersion": "0.1.1",
            "updateAvailable": True,
            "tag": "v0.1.1",
            "publishedAt": "2026-11-23T00:00:00Z",
            "releaseUrl": "https://github.com/shiyi-work/fuwu/releases/tag/v0.1.1",
            "notes": "Bug fixes",
            "assets": [],
        }
        with patch("fuwu_service.api.check_system_update", return_value=result) as check:
            self.assertEqual(self.call("GET", "/api/system-update", token=reader_token)[0], 403)
            status, response = self.call("GET", "/api/system-update", token=admin_token)
            self.assertEqual((status, response), (200, result))
            self.assertEqual(self.call("POST", "/api/system-update", token=admin_token)[0], 405)
        check.assert_called_once()

    def test_deployment_permission_is_limited_to_the_accounts_projects(self):
        token = self.login("reader", "Strong-Reader-Password-2026")
        path = "/api/deployments"
        self.assertEqual(self.call("GET", path, token=token, query={"project": "alpha"})[0], 403)
        self.accounts.update_user(self.admin["id"], self.reader["id"], {"permissions": ["release.storage.deploy"]})
        self.assertEqual(self.call("GET", path, token=token, query={"project": "alpha"})[0], 401)
        token = self.login("reader", "Strong-Reader-Password-2026")
        self.assertEqual(self.call("GET", path, token=token, query={"project": "alpha"}), (200, {"items": []}))
        for suffix in ("", "/targets", "/" + "e" * 32):
            self.assertEqual(self.call("GET", path + suffix, token=token, query={"project": "beta"})[0], 403)
        with patch("fuwu_service.api.queue_deployment") as queue:
            status, _ = self.call("POST", path, token=token, body={"project": "beta", "channel": "stable"},
                                  request_secure=True)
            self.assertEqual(status, 403)
            queue.assert_not_called()

    def test_system_update_post_requires_https_but_empty_legacy_probe_stays_405(self):
        admin_token = self.login()
        self.assertEqual(self.call("POST", "/api/system-update", token=admin_token)[0], 405)
        status, result = self.call(
            "POST", "/api/system-update", token=admin_token, body={"tag": "v0.1.1"},
        )
        self.assertEqual(status, 400)
        self.assertEqual(result["code"], "secure_transport_required")
        with (
            patch("fuwu_service.api.check_system_update", return_value={
                "tag": "v0.1.1", "updateAvailable": True,
            }),
            patch("fuwu_service.api.queue_system_update", return_value={"jobId": "a" * 32}) as queue,
        ):
            status, result = self.call(
                "POST", "/api/system-update", token=admin_token,
                body={"tag": "v0.1.1"}, request_https=True,
            )
        self.assertEqual(status, 202)
        self.assertEqual(result["job"]["jobId"], "a" * 32)
        queue.assert_called_once()

    def test_projects_status_logs_and_writes_enforce_account_scope(self):
        token = self.login("reader", "Strong-Reader-Password-2026")
        status, result = self.call("GET", "/api/projects", token=token)
        self.assertEqual((status, [item["id"] for item in result["items"]]), (200, ["alpha"]))
        self.assertEqual(self.call("GET", "/api/projects/beta", token=token)[0], 403)
        self.assertEqual(self.call("GET", "/api/releases", token=token, query={"project": "beta"})[0], 403)
        status, result = self.call("GET", "/api/release-storage/status", token=token)
        self.assertEqual(status, 200)
        self.assertEqual(result["projects"], 1)
        self.assertEqual(result["releases"], 0)
        self.assertIsNone(result["reachable"])
        self.assertIsNone(result["connectivityCheckedAt"])
        self.assertEqual(self.call("GET", "/api/users", token=token)[0], 403)
        self.assertEqual(self.call("PATCH", "/api/settings", token=token, body={"appName": "changed"})[0], 403)
        self.assertEqual(self.call("POST", "/api/release-storage/publish", token=token, body={"project": "alpha"})[0], 403)
        status, logs = self.call("GET", "/api/logs", token=token)
        self.assertEqual(status, 200)
        self.assertTrue(all(row["project_id"] == "alpha" for row in logs["items"]))

    def test_runtime_status_requires_settings_permission_and_checks_live_components(self):
        reader_token = self.login("reader", "Strong-Reader-Password-2026")
        admin_token = self.login()
        self.assertEqual(self.call("GET", "/api/runtime-status")[0], 401)
        self.assertEqual(self.call("GET", "/api/runtime-status", token=reader_token)[0], 403)

        status, result = self.call("GET", "/api/runtime-status", token=admin_token)
        self.assertEqual(status, 200)
        self.assertEqual(result["status"], "degraded")
        self.assertEqual(result["components"]["application"]["status"], "healthy")
        self.assertEqual(result["components"]["database"]["status"], "healthy")
        self.assertGreaterEqual(result["components"]["database"]["releaseRepositoryLatencyMs"], 0)
        self.assertEqual(result["components"]["objectStorage"]["status"], "not_configured")
        self.assertIn("checkedAt", result)

    def test_runtime_status_reports_database_probe_failure_without_exposing_details(self):
        admin_token = self.login()
        with patch.object(self.service.repository, "probe_database", return_value={"status": "unavailable", "latencyMs": 1}):
            status, result = self.call("GET", "/api/runtime-status", token=admin_token)

        self.assertEqual(status, 200)
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["components"]["database"]["status"], "unavailable")
        self.assertNotIn("path", repr(result).lower())

    def test_latest_release_discovery_uses_project_repository_and_global_github_token(self):
        token = self.login()
        discovered = {
            "repository": "owner/alpha",
            "tag": "v0.0.1",
            "version": "0.0.1",
            "revision": "a" * 40,
            "releaseId": "release-1",
            "githubReleaseId": 123,
            "publishedAt": "2026-10-24T00:00:00Z",
            "draft": False,
            "prerelease": False,
            "assets": [{"name": "alpha.tar.gz", "size": 12}],
            "assetNames": ["alpha.tar.gz"],
            "manifest": {"schemaVersion": 1},
        }
        github_store = type("GithubStore", (), {"get_token": lambda _self: "ghs-test-token"})()
        with patch("fuwu_service.api._github_authorizations", return_value=github_store), \
             patch.object(self.service, "discover_latest_github_release", return_value=discovered) as discover:
            status, result = self.call("GET", "/api/release-storage/latest", token=token, query={"project": "alpha"})
        self.assertEqual(status, 200)
        self.assertEqual(result["project"], "alpha")
        self.assertEqual(result["tag"], "v0.0.1")
        self.assertEqual(result["repository"], "owner/alpha")
        discover.assert_called_once_with("owner/alpha", github_token="ghs-test-token")

    def test_latest_release_read_uses_read_permission_and_enforces_project_scope(self):
        token = self.login("reader", "Strong-Reader-Password-2026")
        discovered = {"repository": "owner/alpha", "tag": "v0.0.1", "version": "0.0.1", "manifest": {}}
        github_store = type("GithubStore", (), {"get_token": lambda _self: None})()
        with patch("fuwu_service.api._github_authorizations", return_value=github_store), \
             patch.object(self.service, "discover_latest_github_release", return_value=discovered) as discover:
            status, result = self.call("GET", "/api/release-storage/latest", token=token, query={"project": "alpha"})

        self.assertEqual(status, 200)
        self.assertEqual(result["project"], "alpha")
        discover.assert_called_once_with("owner/alpha", github_token=None)
        self.assertEqual(self.call("GET", "/api/release-storage/latest", token=token, query={"project": "beta"})[0], 403)
        self.assertEqual(self.call("POST", "/api/release-storage/sync-latest", token=token, body={"project": "alpha"})[0], 403)

    def test_public_project_readme_and_latest_skip_credentials_by_exact_repository(self):
        token = self.login()
        with patch.dict(os.environ, FUWU_PUBLIC_GITHUB_REPOSITORIES="other/demo, OWNER/Alpha ,owner/*,owner/bet"), \
             patch("fuwu_service.api._github_authorizations") as auth, \
             patch("fuwu_service.api.read_github_repository_readme", return_value={}) as readme, \
             patch.object(self.service, "discover_latest_github_release", return_value={}) as latest:
            auth.return_value.get_token.return_value = "test-placeholder"
            for project, expected in (("alpha", None), ("beta", "test-placeholder")):
                self.assertEqual(self.call("GET", f"/api/projects/{project}/documentation", token=token)[0], 200)
                self.assertEqual(self.call("GET", "/api/release-storage/latest", token=token,
                                           query={"project": project, "repository": "owner/alpha"})[0], 200)
                readme.assert_called_with("owner/" + project, token=expected)
                latest.assert_called_with("owner/" + project, github_token=expected)
                if project == "alpha":
                    auth.assert_not_called()

    def test_public_project_staging_omits_authorization_for_all_github_requests(self):
        token = self.login()
        package = b"test package"
        digest = hashlib.sha256(package).hexdigest()
        release = {"id": 123, "tag_name": "v1.0.0", "draft": False, "prerelease": False,
                   "assets": [{"id": 1, "name": "manifest.json"}, {"id": 2, "name": "app.tgz"},
                              {"id": 3, "name": "SHA256SUMS"}]}
        manifest = {"schemaVersion": 1, "repository": "owner/alpha", "version": "1.0.0", "tag": "v1.0.0",
                    "draft": False, "prerelease": False, "releaseId": "release-1", "revision": "a" * 40,
                    "assets": {"python": {"path": "app.tgz", "sha256": digest, "size": len(package)}}}
        payload = {"project": "alpha", "staging_ref": "public-test", "latest": True}
        with patch.dict(os.environ, FUWU_PUBLIC_GITHUB_REPOSITORIES="owner/alpha", FUWU_RELEASE_SYNC_DIR=str(self.root / "locks")), \
             patch("fuwu_service.api._github_authorizations") as auth, \
             patch("fuwu_service.github_releases.urllib.request.build_opener") as opener:
            auth.return_value.get_token.return_value = "test-placeholder"
            send = opener.return_value.open
            send.side_effect = [io.BytesIO(data) for data in (
                json.dumps([release]).encode(), json.dumps(manifest).encode(),
                package, f"{digest}  app.tgz\n".encode(),
            )]
            status, _ = self.call("POST", "/api/release-storage/stage-remote", token=token,
                                  body={**payload, "repository": "owner/beta"})
            self.assertEqual(status, 409)
            send.assert_not_called()
            status, _ = self.call("POST", "/api/release-storage/stage-remote", token=token, body=payload)
            self.assertEqual(status, 201)
            self.assertEqual(send.call_count, 4)
            self.assertTrue(all(not call.args[0].has_header("Authorization") for call in send.call_args_list))
            auth.assert_not_called()

    def test_github_rejection_never_retries_with_a_different_identity(self):
        token = self.login()
        with patch.dict(os.environ, FUWU_PUBLIC_GITHUB_REPOSITORIES="owner/alpha"), \
             patch("fuwu_service.api._github_authorizations") as auth, \
             patch("fuwu_service.github_releases.urllib.request.build_opener") as opener:
            auth.return_value.get_token.return_value = "test-placeholder"
            send = opener.return_value.open
            send.side_effect = urllib.error.HTTPError("https://api.github.com/", 403, "denied", {}, None)
            for project in ("alpha", "beta"):
                send.reset_mock()
                status, result = self.call("GET", "/api/release-storage/latest", token=token, query={"project": project})
                self.assertEqual((status, result["code"]), (502, "remote_release_unavailable"))
                send.assert_called_once()
                self.assertEqual(send.call_args.args[0].has_header("Authorization"), project == "beta")

    def test_sync_latest_endpoint_requires_publish_and_uses_registered_repository(self):
        token = self.login()
        result = {"jobId": "a" * 32, "project": "alpha", "channel": "beta", "status": "queued"}
        with patch("fuwu_service.api.queue_release_sync", return_value=result) as queue_job:
            status, response = self.call("POST", "/api/release-storage/sync-latest", token=token,
                                         body={"project": "alpha", "channel": "beta"})

        self.assertEqual((status, response), (202, {"job": result}))
        self.assertEqual(queue_job.call_args.args, ("alpha", "beta"))
        self.assertTrue(queue_job.call_args.kwargs["actor"].startswith("user:"))
        self.assertEqual(self.call("POST", "/api/release-storage/sync-latest", token=token,
                                   body={"project": "alpha", "repository": "attacker/repository"})[0], 422)

    def test_project_documentation_reads_registered_public_repository_without_global_github_token(self):
        token = self.login("reader", "Strong-Reader-Password-2026")
        github_store = type("GithubStore", (), {"get_token": lambda _self: None})()
        documentation = {
            "repository": "owner/alpha",
            "path": "README.md",
            "sha": "a" * 40,
            "content": "# Alpha\n\n来自原项目。\n",
            "sourceUrl": "https://github.com/owner/alpha/blob/main/README.md",
        }
        with patch("fuwu_service.api._github_authorizations", return_value=github_store), \
             patch("fuwu_service.api.read_github_repository_readme", return_value=documentation) as readme:
            status, result = self.call("GET", "/api/projects/alpha/documentation", token=token)
        self.assertEqual(status, 200)
        self.assertEqual(result["project"], "alpha")
        self.assertEqual(result["content"], documentation["content"])
        readme.assert_called_once_with("owner/alpha", token=None)
        self.assertEqual(self.call("GET", "/api/projects/beta/documentation", token=token)[0], 403)

    def test_operational_logs_use_safe_route_and_exclude_credentials(self):
        token = self.login()
        canary = "PASSWORD-CANARY-DO-NOT-LOG"
        self.call("POST", "/api/auth/login", body={"username": "nobody", "password": canary})
        self.call("GET", "/api/unknown/" + canary, token=token, query={"secret": canary})
        status, settings = self.call("PATCH", "/api/settings", token=token, body={"appName": "fuwu 测试", "logRetentionDays": 30})
        self.assertEqual(status, 200)
        self.assertEqual(settings["appName"], "fuwu 测试")
        status, logs = self.call("GET", "/api/logs", token=token)
        self.assertEqual(status, 200)
        text = json.dumps(logs)
        self.assertNotIn(canary, text)
        self.assertNotIn(token, text)
        self.assertNotIn("password_hash", text)
        self.assertNotIn(str(self.root), text)
        self.assertTrue(any(row["category"] == "auth" and row["status_code"] == 401 for row in logs["items"]))
        self.assertTrue(any(row["route"] == "/api/unknown" for row in logs["items"]))

    def test_first_release_locks_storage_even_when_form_was_open_before_publication(self):
        token = self.login()
        status, initial = self.call("GET", "/api/settings", token=token)
        self.assertEqual(status, 200)
        self.assertFalse(initial["storage"]["destinationLocked"])
        body = {
            "bucket": "sample-bucket", "region": "ap-southeast-1", "prefix": "releases",
            "endpoint": "sample-bucket.s3.ap-southeast-1.amazonaws.com",
            "accessKeyId": "example-access", "secretAccessKey": "example-secret",
        }

        def save():
            return self.call("PATCH", "/api/settings/storage", token=token, body=body, request_secure=True)

        with patch("fuwu_service.storage_settings.write_managed_credentials") as write:
            status, invalid = save()
            self.assertEqual((status, invalid["code"]), (422, "invalid_storage_settings"))
            self.service.repository.save_release({
                "id": "first", "project_id": "alpha", "version": "1.0.0", "channel": "stable",
                "repository": "owner/alpha", "tag": "v1.0.0", "revision": "a" * 40,
                "release_id": "1", "published_at": "2026-01-01T00:00:00Z", "digest": "b" * 64,
                "manifest_key": "releases/alpha/v1.0.0/manifest.json", "status": "published", "manifest_json": "{}",
            }, [])
            body["endpoint"] = ""
            status, locked = save()
            self.assertEqual((status, locked["code"]), (409, "storage_destination_locked"))
            write.assert_not_called()

        status, current = self.call("GET", "/api/settings", token=token)
        self.assertEqual(status, 200)
        self.assertTrue(current["storage"]["destinationLocked"])
        self.assertEqual(current["readOnly"]["provider"], "MemoryObjectStore")
        self.assertFalse(current["storage"]["credentialsConfigured"])

    def test_storage_settings_route_requires_secure_superadmin_and_masks_secrets(self):
        admin_token = self.login()
        reader_token = self.login("reader", "Strong-Reader-Password-2026")
        status, settings = self.call("GET", "/api/settings", token=admin_token)
        self.assertEqual(status, 200)
        self.assertIn("storage", settings)
        self.assertNotIn("secretAccessKey", settings["storage"])
        self.assertNotIn("sessionToken", settings["storage"])
        reader_settings = self.call("GET", "/api/settings", token=reader_token)[1]
        self.assertIsNone(reader_settings["storage"]["accessKeyHint"])
        self.assertNotIn("destinationLocked", reader_settings["storage"])

        canary = "secret-value-must-not-appear"
        body = {"bucket": "sample-storage", "region": "us-east-1", "prefix": "releases",
                "accessKeyId": "EXAMPLEACCESSKEY1234", "secretAccessKey": canary,
                "sessionToken": "session-value-must-not-appear", "requestId": canary}
        self.assertEqual(self.call("PATCH", "/api/settings/storage", token=admin_token, body=body)[0], 400)
        self.assertEqual(self.call("PATCH", "/api/settings/storage", token=reader_token, body=body, request_secure=True)[0], 403)

        response_payload = {"bucket": "sample-storage", "region": "us-east-1", "endpoint": "https://s3.us-east-1.amazonaws.com",
                            "prefix": "releases", "credentialsConfigured": True,
                            "credentialSource": "managed", "accessKeyHint": "****1234"}
        with patch("fuwu_service.api.update_storage_settings", return_value=response_payload) as update:
            status, result = self.call("PATCH", "/api/settings/storage", token=admin_token, body=body,
                                       request_secure=True, request_id=canary)
        self.assertEqual(status, 200)
        self.assertNotIn(canary, json.dumps(result))
        self.assertNotIn("EXAMPLEACCESSKEY1234", json.dumps(result))
        self.assertNotIn("session-value-must-not-appear", json.dumps(result))
        logged_id = administration_module.administration_store().conn.execute(
            "SELECT request_id FROM operation_logs ORDER BY id DESC LIMIT 1"
        ).fetchone()[0]
        self.assertRegex(logged_id, r"^req-")
        self.assertNotEqual(logged_id, canary)

    def test_django_and_real_http_adapters_share_account_contract(self):
        handler = type("ManagementTestHandler", (ApiHandler,), {"service": self.service, "rbac": self.rbac})
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        client = Client()
        with patch("release_api.views.get_service", return_value=self.service):
            response = client.post("/api/auth/login", data=json.dumps({"username": "reader", "password": "Strong-Reader-Password-2026"}), content_type="application/json")
            self.assertEqual(response.status_code, 200)
            session = response.json()["data"]["accessToken"]
            response = client.get("/api/projects", HTTP_AUTHORIZATION="Bearer " + session)
            self.assertEqual([p["id"] for p in response.json()["items"]], ["alpha"])
        url = "http://127.0.0.1:" + str(server.server_port)
        request = urllib.request.Request(url + "/api/projects", headers={"Authorization": "Bearer " + session})
        with urllib.request.urlopen(request, timeout=5) as response:
            self.assertEqual([p["id"] for p in json.loads(response.read())["items"]], ["alpha"])
        request = urllib.request.Request(url + "/api/projects/beta", headers={"Authorization": "Bearer " + session})
        with self.assertRaises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(request, timeout=5)
        self.assertEqual(denied.exception.code, 403)
        denied.exception.close()
