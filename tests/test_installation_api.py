"""一键安装接口的权限、项目范围、传输和任务响应。所有安装操作均使用模拟服务。"""

import os
import unittest
from unittest.mock import patch, sentinel

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
import django

django.setup()
from django.test import Client

from fuwu_service.api import handle_api
from fuwu_service.errors import ReleaseError
from fuwu_service.rbac import RBAC


class InstallationApiTests(unittest.TestCase):
    base = "/api/installations"
    job_id = "d" * 32
    endpoints = (("POST", "/plan"), ("POST", ""), ("GET", ""), ("GET", "/" + job_id))

    def setUp(self):
        permissions = {"aws.accounts.manage", "release.storage.read", "release.storage.deploy"}
        self.rbac = RBAC({"staff": permissions, **{name: permissions - {name} for name in permissions}})
        self.operations = self.enterContext(patch("fuwu_service.installations", create=True))
        self.log = self.enterContext(patch("fuwu_service.api.administration_store")).return_value.record
        self.scope = self.enterContext(patch.object(self.rbac, "project_scope", return_value=["tron", "heyue"]))
        self.body = {
            "project": "tron", "channel": "stable", "version": "1.2.3", "artifact": "tron.tar.gz",
            "region": "ap-southeast-1", "accountKey": "b" * 32,
        }

    def call(self, method, suffix, *, token="staff", https=True, query=None, body=None):
        if query is None:
            query = {"project": "tron"} if method == "GET" else {}
        if body is None:
            body = self.body if method == "POST" else {}
        return handle_api(
            sentinel.service, self.rbac, method=method, path=self.base + suffix, query=query, body=body,
            authorization="Bearer " + token if token else None, request_id="caller-id",
            request_secure=https, request_https=https,
        )

    def test_all_routes_require_authorization_project_and_https(self):
        for method, suffix in self.endpoints:
            with self.subTest(method=method, suffix=suffix):
                self.assertEqual(self.call(method, suffix, token=None)[0], 401)
                for token in ("aws.accounts.manage", "release.storage.read", "release.storage.deploy"):
                    self.assertEqual(self.call(method, suffix, token=token)[0], 403)
                self.assertEqual(self.call(method, suffix, https=False)[0], 400)
                with patch.object(self.rbac, "require_project", side_effect=ReleaseError("forbidden", "scope", 403)) as check:
                    self.assertEqual(self.call(method, suffix)[0], 403)
                    check.assert_called_once_with("Bearer staff", "tron")
        self.assertFalse(self.operations.mock_calls)

    def test_methods_and_query_are_checked_before_execution(self):
        for method, suffix in (("POST", "/" + self.job_id), ("GET", "/plan"), ("DELETE", ""), ("PATCH", "/plan")):
            self.assertEqual(self.call(method, suffix)[0], 405)
        for suffix in ("", "/plan"):
            self.assertEqual(self.call("POST", suffix, query={"project": "other"})[0], 422)
            self.assertEqual(self.call("POST", suffix, body={**self.body, "channel": []})[0], 422)
            self.assertEqual(self.call("POST", suffix, body={**self.body, "project": "../tron"})[0], 422)
        for suffix in ("", "/" + self.job_id):
            for query in ({}, {"project": ""}, {"project": "tron", "region": "extra"}):
                self.assertEqual(self.call("GET", suffix, query=query)[0], 422)
            self.assertEqual(self.call("GET", suffix, body={"project": "other"})[0], 422)
        self.assertEqual(self.call("GET", "/not-a-job")[0], 404)
        self.assertFalse(self.operations.mock_calls)

    def test_django_dispatch_and_request_id_isolation(self):
        plan = {"action": "reuse", "instanceRef": "c" * 64, "serverName": "server-01"}
        job = {"jobId": self.job_id, "status": "queued"}
        self.operations.plan.return_value = plan
        self.operations.queue.return_value = job
        self.operations.list_jobs.return_value = [job]
        self.enterContext(patch("release_api.views.get_service", return_value=sentinel.service))
        self.enterContext(patch("release_api.views.RBAC.from_env", return_value=self.rbac))
        client = Client(HTTP_AUTHORIZATION="Bearer staff", HTTP_IDEMPOTENCY_KEY="caller-id")
        preview = client.post(self.base + "/plan", self.body, content_type="application/json", secure=True)
        self.assertEqual((preview.status_code, preview.json()), (200, plan))
        self.operations.plan.assert_called_once_with(sentinel.service, self.body, scope=self.scope.return_value)
        payload = {**self.body, **plan, "requestId": "1" * 32}
        submit = client.post(self.base, payload, content_type="application/json", secure=True)
        self.assertEqual((submit.status_code, submit.json()), (202, {"job": job}))
        self.operations.queue.assert_called_once_with(
            sentinel.service, payload, scope=self.scope.return_value, actor=self.rbac.authenticate("Bearer staff")[0],
        )
        history = client.get(self.base, {"project": "tron"}, secure=True)
        self.assertEqual((history.status_code, history.json()), (200, {"items": [job]}))
        self.operations.list_jobs.assert_called_once_with(sentinel.service, "tron")
        detail = client.get(self.base + "/" + self.job_id, {"project": "tron"}, secure=True)
        self.assertEqual((detail.status_code, detail.json()), (200, {"job": job}))
        self.operations.list_jobs.assert_called_with(sentinel.service, "tron", self.job_id)
        self.assertEqual(detail["Cache-Control"], "no-store")
        self.assertEqual(self.log.call_args.kwargs["route"], self.base + "/{jobId}")
        for call in self.log.call_args_list:
            self.assertRegex(call.kwargs["request_id"], r"^req-[0-9a-f]{24}$")
            self.assertEqual(call.kwargs["project_id"], "tron")
            for private in ("caller-id", payload["requestId"], payload["accountKey"], plan["instanceRef"], self.job_id):
                self.assertNotIn(private, str(call))
        malformed = client.post(self.base + "/plan", b"{", content_type="application/json", secure=True)
        self.assertEqual(malformed.status_code, 400)
        self.assertRegex(malformed.json()["request_id"], r"^req-[0-9a-f]{24}$")
