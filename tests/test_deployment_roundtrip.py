"""从 Django 部署接口到目标机示例脚本的离线验收，始终替换 SSH 子进程。"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
import django

django.setup()

from django.test import Client

from fuwu_service import ssh_deploy
from fuwu_service.administration import AdministrationStore
from fuwu_service.core import MemoryObjectStore, ReleaseService, SQLiteRepository
from tests.local_python import start_local_python


class DeploymentRoundtripTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        database = self.root / "test.sqlite3"
        config = self.root / "targets.json"
        self.enterContext(patch.dict(os.environ, {
            "FUWU_DATABASE": str(database),
            "FUWU_RELEASE_SYNC_DIR": str(self.root / "locks"),
            "FUWU_DEPLOY_TARGETS_FILE": str(config),
            "FUWU_AUTH_TOKENS": json.dumps({"local-only": ["release.storage.read", "release.storage.deploy"]}),
        }))
        admin = AdministrationStore(database)
        self.addCleanup(admin.conn.close)
        self.enterContext(patch("fuwu_service.api.administration_store", return_value=admin))
        repository = SQLiteRepository(database)
        self.addCleanup(repository.conn.close)
        self.service = ReleaseService(repository, MemoryObjectStore(), staging_dir=self.root / "staging")
        self.enterContext(patch("release_api.views.get_service", return_value=self.service))
        self.client = Client(HTTP_AUTHORIZATION="Bearer local-only")
        # 整个测试期间都替换发送模块的子进程入口，任何额外调用也不会连接真实主机。
        self.transport = self.enterContext(patch.object(ssh_deploy, "subprocess"))
        self.transport.TimeoutExpired = subprocess.TimeoutExpired
        self.transport.run.return_value.returncode = 0

        self.target = {"id": "demo-1", "name": "演示站点", "project": "demo", "channel": "stable"}
        config.write_text(json.dumps({"targets": [{
            **self.target, "host": "example.invalid", "port": 22, "user": "deploy",
            "identityFile": "demo.pem", "knownHostsFile": "known_hosts",
        }]}))
        (self.root / "demo.pem").write_text("dummy-private-key")
        (self.root / "known_hosts").write_text("dummy-host-key")
        for path in (config, self.root / "demo.pem", self.root / "known_hosts"):
            path.chmod(0o600)
        self.install_receiver()

    def install_receiver(self):
        # 只重定向接收器和示例脚本的安装位置、属主与解释器，保留完整的入口和回执逻辑。
        scripts = Path(__file__).resolve().parents[1] / "scripts"
        for name in ("state", "hooks", "site"):
            (self.root / name).mkdir(mode=0o700)

        def install(source, target, replacements):
            text = (scripts / source).read_text()
            for old, new in replacements.items():
                self.assertIn(old, text)
                text = text.replace(old, new)
            target.write_text(text)
            target.chmod(0o700)

        self.receiver = self.root / "fuwu-deploy"
        install("fuwu-deploy", self.receiver, {
            '"/etc/fuwu-deploy/hooks"': repr(str(self.root / "hooks")),
            '"/var/lib/fuwu-deploy"': repr(str(self.root / "state")),
            "HOOK_OWNER = 0": "HOOK_OWNER = os.geteuid()",
        })
        install("examples/deploy-static-page", self.root / "hooks/demo", {
            '"/srv/fuwu-site"': repr(str(self.root / "site")),
            "#!/usr/bin/python3 -I": "#!/usr/bin/env python3",
        })

    def publish(self):
        staging = self.service.staging_dir / "demo"
        staging.mkdir()
        assets = []
        for name, content in self.files.items():
            (staging / name).write_bytes(content)
            assets.append({"path": name, "size": len(content), "sha256": hashlib.sha256(content).hexdigest()})
        (staging / "SHA256SUMS").write_text("".join(f"{a['sha256']}  {a['path']}\n" for a in assets))
        (staging / "manifest.json").write_text(json.dumps({
            "schemaVersion": 1, "repository": "owner/demo", "version": "1.2.3", "tag": "v1.2.3",
            "revision": "a" * 40, "releaseId": "demo-release", "draft": False, "prerelease": False,
            "assets": {"python": assets},
        }))
        self.service.publish({"project": "demo", "version": "1.2.3", "staging_ref": "demo"},
                             actor="fixture", request_id="publish-demo")

    def get(self, path):
        response = self.client.get(path, {"project": "demo"}, secure=True)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response["Cache-Control"], "no-store")
        return response.json()

    def deploy(self, artifact, request_id):
        content = self.files[artifact]
        digest = hashlib.sha256(content).hexdigest()
        ready, resume = threading.Event(), threading.Event()

        def local_receiver(command, *, stdin, **_kwargs):
            self.assertEqual(command[-7:], [
                "/usr/local/bin/fuwu-deploy", "demo", "stable", "1.2.3", artifact, digest, str(len(content)),
            ])
            ready.set()
            self.assertTrue(resume.wait(5))
            return start_local_python(
                [str(self.receiver), *command[-6:]],
                stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                env={"PATH": str(Path(sys.executable).parent)},
            )

        self.transport.Popen.reset_mock()
        self.transport.Popen.side_effect = local_receiver
        response = self.client.post("/api/deployments", {
            "project": "demo", "version": "1.2.3", "channel": "stable",
            "artifact": artifact, "targetId": "demo-1", "requestId": request_id,
        }, content_type="application/json", secure=True)
        self.assertEqual(response.status_code, 202, response.content)
        job_id = response.json()["job"]["jobId"]
        # 暂停在传输开始前，确保在小制品瞬间完成时也能稳定验证后台的进度。
        try:
            self.assertTrue(ready.wait(5), "任务未到达传输阶段")
            active = self.get(f"/api/deployments/{job_id}")["job"]
            self.assertEqual(active["status"], "running")
            self.assertTrue(0 < active["progress"] < 100)
        finally:
            resume.set()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            job = self.get(f"/api/deployments/{job_id}")["job"]
            if job["status"] in {"succeeded", "failed"}:
                self.transport.Popen.assert_called_once()
                self.assertEqual(job["progress"], 100)
                self.assertEqual((job["artifact"], job["sha256"], job["size"]), (artifact, digest, len(content)))
                return job
            time.sleep(0.02)
        self.fail("部署任务未在限时内结束")

    def test_deploy_and_reject_without_changing_the_site_or_release_pointer(self):
        self.files = {"index.html": "<h1>站点更新</h1>\n".encode(), "other.bin": b"\x00\xff"}
        self.publish()
        pointer = self.service.repository.get_latest("demo", "stable")
        self.assertEqual(self.get("/api/deployments/targets"), {"items": [self.target]})
        success = self.deploy("index.html", "a" * 32)
        self.assertEqual(success["status"], "succeeded", success)
        site = self.root / "site/index.html"
        self.assertEqual(site.read_bytes(), self.files["index.html"])
        failure = self.deploy("other.bin", "b" * 32)
        self.assertEqual((failure["status"], failure["errorCode"]), ("failed", "deploy_hook_failed"), failure)
        self.assertEqual(site.read_bytes(), self.files["index.html"])
        self.assertEqual(self.service.repository.get_latest("demo", "stable"), pointer)
        history = self.get("/api/deployments")["items"]
        self.assertCountEqual(history, [success, failure])
        for private in ("example.invalid", "demo.pem", "dummy-private-key", "known_hosts", str(self.root)):
            self.assertNotIn(private, json.dumps(history))
