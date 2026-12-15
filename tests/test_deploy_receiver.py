"""在临时目录模拟目标机和项目脚本，全程不连接 SSH。"""

import fcntl
import hashlib
import io
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
RECEIVER = SCRIPTS / "fuwu-deploy"
EXAMPLE = SCRIPTS / "examples" / "deploy-static-page"


class DeployReceiverTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.hooks = self.root / "hooks"
        self.hooks.mkdir(mode=0o755)
        self.hook = self.hooks / "demo"
        self.state = self.root / "state"
        self.state.mkdir(mode=0o700)
        self.site = self.root / "site"
        self.site.mkdir()
        self.page = self.site / "index.html"
        self.page.write_bytes(b"before")
        self.body = b"<h1>release</h1>"
        self.digest = hashlib.sha256(self.body).hexdigest()
        self.args = ["demo", "stable", "1.2.10", "index.html", self.digest, str(len(self.body))]
        self.receiver = runpy.run_path(str(RECEIVER))["main"]
        self.receiver.__globals__.update(HOOKS=self.hooks, STATE=self.state, HOOK_OWNER=os.geteuid())
        self.install(EXAMPLE.read_text().replace("/srv/fuwu-site", str(self.site))
                     .replace("#!/usr/bin/python3 -I", "#!/usr/bin/env python3"))

    def install(self, script):
        self.hook.write_text(script)
        self.hook.chmod(0o755)

    def receive(self):
        return self.receiver(self.args, io.BytesIO(self.body))

    def assert_clean(self):
        self.assertEqual([item.name for item in self.state.iterdir()], ["demo.lock"])

    def test_example_replaces_only_stable_html(self):
        self.args[1] = "beta"
        self.assertEqual(self.receive(), 24)
        self.args[1], self.args[3] = "stable", "other.html"
        self.assertEqual(self.receive(), 24)
        self.assertEqual(self.page.read_bytes(), b"before")
        self.args[3] = "index.html"
        self.assertEqual(self.receive(), 0)
        self.assertEqual(self.page.read_bytes(), self.body)
        self.assertEqual(self.page.stat().st_mode & 0o777, 0o644)
        self.assert_clean()

    def test_rejects_invalid_identifiers_and_arguments_before_receiving(self):
        invalid = [(0, "../demo"), (0, "a..b"), (0, "demo_"), (1, "dev"), (2, "v1.2.3"), (2, "1.02.3"),
                   (3, "SHA256SUMS"), (3, "manifest.json"), (3, "a/b"), (3, "x;exit"), (3, "-f"),
                   (4, "f" * 63), (5, "0"), (5, "-1"), (5, "1.0"), (5, "1" * 10000), (5, str(2**63))]
        for index, value in invalid:
            with self.subTest(index=index, value=value[:30]):
                args = self.args.copy()
                args[index] = value
                self.assertEqual(self.receiver(args, None), 20)
        self.assertEqual(self.receiver(self.args[:-1], None), 20)
        self.assertEqual(self.receiver([*self.args, "extra"], None), 20)
        self.assertEqual(list(self.state.iterdir()), [])

    def test_wrong_size_or_digest_never_reaches_hook(self):
        for data in (self.body[:-1], self.body + b"x", b"x" * len(self.body)):
            self.assertEqual(self.receiver(self.args, io.BytesIO(data)), 22)
            self.assertEqual(self.page.read_bytes(), b"before")
            self.assert_clean()

    def test_refuses_missing_or_untrusted_hooks_and_public_state(self):
        self.hook.chmod(0o775)
        self.assertEqual(self.receive(), 23)
        self.hook.unlink()
        self.assertEqual(self.receive(), 23)
        self.hook.symlink_to(EXAMPLE)
        self.assertEqual(self.receive(), 23)
        self.hook.unlink()
        self.install("#!/bin/sh\nexit 0\n")
        self.state.chmod(0o755)
        self.assertEqual(self.receive(), 23)
        self.state.chmod(0o700)
        self.receiver.__globals__["HOOK_OWNER"] = os.geteuid() + 1
        self.assertEqual(self.receive(), 23)
        self.assertEqual(list(self.state.iterdir()), [])

    def test_project_lock_and_timeout(self):
        with (self.state / "demo.lock").open("xb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertEqual(self.receive(), 21)
        self.install("#!/bin/sh\nexec sleep 10\n")
        self.receiver.__globals__["HOOK_TIMEOUT"] = 0.1
        self.assertEqual(self.receive(), 25)
        self.assert_clean()
        self.receiver.__globals__["HOOK_TIMEOUT"] = 5
        self.install("#!/bin/sh\nexit 0\n")
        self.assertEqual(self.receive(), 0)

    def test_cli_streams_binary_and_hides_script_output(self):
        # 子进程只改本地配置路径，以真实入口验证标准输入输出及退出码。
        local = self.root / "receiver"
        local.write_text(RECEIVER.read_text().replace("/etc/fuwu-deploy/hooks", str(self.hooks))
                         .replace("/var/lib/fuwu-deploy", str(self.state))
                         .replace("HOOK_OWNER = 0", f"HOOK_OWNER = {os.geteuid()}"))
        data = b"\xff\x00" * (1024 * 1024)
        digest = hashlib.sha256(data).hexdigest()
        args = ["demo", "beta", "1.2.10", "demo+linux.bin", digest, str(len(data))]
        script = """#!/bin/sh
set -eu
echo hidden
echo hidden >&2
test "$#" -eq 4
test "$(basename "$1")" = demo+linux.bin
test -f "$1"
test ! -x "$1"
test "$2" = 1.2.10
test "$3" = beta
"""
        for exit_code, expected in [(0, 0), (1, 24)]:
            self.install(script + f'test "$4" = {digest}\nexit {exit_code}\n')
            result = subprocess.run([sys.executable, "-I", local, *args], input=data, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, expected)
            self.assertEqual(result.stdout, b"FUWU_DEPLOY_OK\n" if expected == 0 else b"")
            self.assertEqual(result.stderr, b"")
            self.assert_clean()
