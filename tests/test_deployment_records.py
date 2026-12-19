"""Daily beta deployment record persistence and query tests."""

from __future__ import annotations

import unittest

from fuwu_service.api import handle_api
from fuwu_service.core import MemoryObjectStore, RBAC, ReleaseService, SQLiteRepository


def make_job(*, job_id: str, project: str = "demo", channel: str = "beta", status: str = "succeeded", date: str = "2026-12-19"):
    timestamp = f"{date}T08:00:00Z"
    return {
        "project": project,
        "version": "1.2.3",
        "channel": channel,
        "artifact": "demo.tgz",
        "targetId": "server-01",
        "targetName": "测试服务器一号",
        "requestId": "a" * 32,
        "jobId": job_id,
        "actor": "user:operator",
        "sha256": "b" * 64,
        "size": 1024,
        "createdAt": timestamp,
        "updatedAt": timestamp,
        "status": status,
        "progress": 100 if status in {"succeeded", "failed"} else 10,
        "message": "部署成功" if status == "succeeded" else "部署失败",
        "errorCode": None if status == "succeeded" else "deploy_failed",
    }


class DeploymentRecordTests(unittest.TestCase):
    def setUp(self):
        self.repository = SQLiteRepository(":memory:")
        self.addCleanup(self.repository.conn.close)
        self.repository.create_project({"id": "demo", "name": "Demo", "repository": "owner/demo"})
        self.service = ReleaseService(self.repository, MemoryObjectStore())
        self.rbac = RBAC({"operator": ["release.storage.read", "release.storage.deploy"]})

    def test_records_are_upserted_and_filtered_by_channel_and_date(self):
        job = make_job(job_id="1" * 32, status="queued")
        self.repository.save_deployment(job, request_id="a" * 32)
        job["status"] = "succeeded"
        job["message"] = "目标机已确认项目部署脚本执行成功"
        self.repository.save_deployment(job)

        stable = make_job(job_id="2" * 32, channel="stable")
        self.repository.save_deployment(stable, request_id="c" * 32)

        records = self.repository.list_deployment_records(project="demo", channel="beta")
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["status"], "succeeded")
        self.assertEqual(records[0]["deploymentDate"], "2026-12-19")
        self.assertEqual(records[0]["targetName"], "测试服务器一号")
        stable_records = self.repository.list_deployment_records(project="demo", channel="stable")
        self.assertEqual(len(stable_records), 1)
        self.assertEqual((stable_records[0]["channel"], stable_records[0]["jobId"]), ("stable", "2" * 32))
        self.assertEqual(self.repository.list_deployment_records(project="demo", date_from="2026-12-20"), [])

    def test_api_defaults_to_beta_and_validates_date_range(self):
        job = make_job(job_id="3" * 32)
        self.repository.save_deployment(job, request_id="d" * 32)
        status, response = handle_api(
            self.service,
            self.rbac,
            method="GET",
            path="/api/deployment-records",
            authorization="Bearer operator",
            query={"project": "demo", "dateFrom": "2026-12-19", "dateTo": "2026-12-19"},
            body={},
            request_id="request",
        )
        self.assertEqual(status, 200)
        self.assertEqual(len(response["items"]), 1)
        self.assertEqual(response["items"][0]["channel"], "beta")

        status, response = handle_api(
            self.service,
            self.rbac,
            method="GET",
            path="/api/deployment-records",
            authorization="Bearer operator",
            query={"project": "demo", "dateFrom": "2026-12-20", "dateTo": "2026-12-19"},
            body={},
            request_id="request",
        )
        self.assertEqual((status, response["code"]), (422, "invalid_query"))


if __name__ == "__main__":
    unittest.main()
