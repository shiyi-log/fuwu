"""手工补登记只记账，不触发部署或写入发行数据。"""
import http.client
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from fuwu_service.api import handle_api
from fuwu_service.errors import ReleaseError
from fuwu_service.server import ApiHandler
from fuwu_service.core import MemoryObjectStore, RBAC, ReleaseService, SQLiteRepository


class ManualDeploymentTests(unittest.TestCase):
    def setUp(self):
        self.db = SQLiteRepository(":memory:")
        self.addCleanup(self.db.conn.close)
        self.db.create_project({"id": "demo", "name": "Demo", "repository": "org/demo"})
        self.service = ReleaseService(self.db, MemoryObjectStore())
        self.rbac = RBAC({"operator": ["release.storage.read", "release.storage.deploy"],
                          "reader": ["release.storage.read"]})
        self.body = dict(requestId="a" * 32, project="demo", version="1.12.3", channel="stable",
                         deployedAt="2026-01-02T00:15:00+08:00", targetName="新加坡 01")

    def call(self, body=None, *, token="operator", secure=True, query=None):
        return handle_api(self.service, self.rbac, path="/api/deployment-records",
                          method="GET" if query is not None else "POST", body=body or {},
                          query=query or {}, authorization="Bearer " + token, request_id="server-id",
                          request_secure=secure)

    def test_save_replay_and_query(self):
        with patch("fuwu_service.deployments.send_artifact") as send:
            code, response = self.call(self.body)
            self.assertEqual(code, 201)
            self.assertEqual(self.call(self.body), (code, response))
            send.assert_not_called()
        row = response["record"]
        self.assertEqual(row["source"], "manual")
        self.assertEqual(row["deployedAt"], "2026-01-01T16:15:00Z")
        self.assertEqual(row["deploymentDate"], "2026-01-01")
        self.assertEqual(row["artifact"], "")
        self.assertEqual(row["sha256"], "")
        self.assertTrue(row["actor"])
        self.assertEqual(self.db.list_deployments("demo"), [])
        self.assertEqual(self.db.list_releases("demo"), [])
        self.assertEqual(len(self.db.list_audit("demo")), 1)
        opts = dict(project="demo", channel="stable", status="succeeded")
        self.assertEqual(self.call(query=opts)[1]["items"], [])
        opts["includeManual"] = "true"
        self.assertEqual(self.call(query=opts)[1]["items"], [row])
        self.assertEqual(self.call(query=dict(opts, dateFrom="2026-01-02"))[1]["items"], [])
        self.assertEqual(self.call(query=dict(opts, channel="beta"))[1]["items"], [])
        self.assertEqual(self.call(query=dict(opts, status="running"))[1]["items"], [])
        self.assertEqual(self.call(dict(self.body, version="1.2.0"))[0], 409)
        self.assertEqual(self.call(dict(self.body, requestId="b" * 32))[0], 409)

    def test_validation_permissions_and_scope(self):
        self.assertEqual(self.call(self.body, token="reader")[0], 403)
        self.assertEqual(self.call(self.body, secure=False)[0], 400)
        self.assertEqual(self.call(dict(self.body, project="absent"))[0], 404)
        self.assertEqual(self.call(query={"includeManual": "1"})[0], 422)
        for change in (dict(targetName=""), dict(targetName="user@host"), dict(targetName="a\nb"),
                       dict(deployedAt="2025-02-29"), dict(deployedAt="2099-01-01T00:00:00Z"),
                       dict(deployedAt="2025-01-01T12:00:00"), dict(version="wrong"),
                       dict(channel="rc"), dict(actor="forged"), dict(requestId="invalid"),
                       dict(sha256="invalid"), dict(artifact="../bad")):
            with self.subTest(change=change):
                self.assertEqual(self.call(dict(self.body, **change))[0], 422)
        with patch.object(self.rbac, "require_project", side_effect=ReleaseError("forbidden", "scope", 403)):
            self.assertEqual(self.call(self.body)[0], 403)
        self.assertEqual(self.db.list_audit("demo"), [])

    def test_artifact_and_isolation(self):
        code, response = self.call(dict(self.body, channel="beta", artifact="service.tgz", sha256="A" * 64))
        self.assertEqual(code, 201)
        row = response["record"]
        self.assertEqual(row["sha256"], "a" * 64)
        self.assertEqual(row["artifact"], "service.tgz")
        with patch.object(self.rbac, "project_scope", return_value=["other"]):
            self.assertEqual(self.call(query={"includeManual": "true"})[1]["items"], [])
        self.assertEqual(self.call(query={"includeManual": "true"})[1]["items"], [row])

    def test_http_record_and_readback(self):
        handler = type("ManualRecordHandler", (ApiHandler,), {"service": self.service, "rbac": self.rbac})
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            headers = {"Authorization": "Bearer operator", "Content-Type": "application/json"}

            def request(method, path, body=None):
                conn = http.client.HTTPConnection(*server.server_address, timeout=5)
                try:
                    conn.request(method, path, json.dumps(body) if body else None, headers)
                    response = conn.getresponse()
                    return response.status, json.loads(response.read())
                finally:
                    conn.close()

            try:
                path = "/api/deployment-records"
                code, payload = request("POST", path, self.body)
                self.assertEqual(code, 201)
                self.assertEqual(request("POST", path, self.body), (code, payload))
                self.assertEqual(request("GET", path + "?channel=stable&includeManual=true&project=demo"),
                                 (200, {"items": [payload["record"]]}))
                self.assertEqual(request("GET", "/api/deployments?project=demo"), (200, {"items": []}))
            finally:
                server.shutdown()
                thread.join()

    def test_timezone_offset_bounds(self):
        for offset in ("+08:60", "-01:99", "+24:00", "+00:60"):
            with self.subTest(offset=offset):
                self.assertEqual(self.call(dict(self.body, deployedAt="2026-01-02T00:15:00" + offset))[0], 422)
        code, response = self.call(dict(self.body, deployedAt="2026-01-02T00:15:00+05:30"))
        self.assertEqual(code, 201)
        self.assertEqual(response["record"]["deployedAt"], "2026-01-01T18:45:00Z")
