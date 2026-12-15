"""离线验证新机启动脚本及其实际交付的接收器和项目脚本。"""

import base64
import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fuwu_service import server_bootstrap
from fuwu_service.errors import ReleaseError


KEY = "ssh-ed25519 " + base64.b64encode(b"\0\0\0\x0bssh-ed25519\0\0\0\x20" + bytes(range(32))).decode()


def payload(script, marker):
    return script.split(f"<<'{marker}'\n", 1)[1].split(f"\n{marker}\n", 1)[0]


class ServerBootstrapTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.script = server_bootstrap.startup_script(KEY + " test@local\n", "demo", "beta")

    def test_script_grants_only_the_dedicated_key_and_installs_trusted_code(self):
        self.assertTrue(self.script.startswith("#!/bin/sh\n"))
        self.assertLess(len(self.script.encode()), 16 * 1024)
        # 只检查语法，不在本机执行创建用户或写系统目录的命令。
        subprocess.run(["/bin/sh", "-n"], input=self.script, text=True, timeout=5, check=True)
        # 模拟 Lightsail 拼接引导段，遇到预先存在的目录必须在 useradd 之前退出。
        guard = self.script.split("useradd ", 1)[0].replace("/usr/local/bin/fuwu-deploy", "/")
        result = subprocess.run(["/bin/sh"], input="#!/bin/sh\n" + guard + "exit 99\n",
                                text=True, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertNotIn("pipefail", self.script)
        self.assertNotIn("[[", self.script)
        self.assertIn("/home/fuwudeploy --shell /bin/sh fuwudeploy", self.script)
        self.assertIn(f"echo 'restrict {KEY}' > /home/fuwudeploy/.ssh/authorized_keys", self.script)
        self.assertIn("chmod 0755 /usr/local/bin/fuwu-deploy /etc/fuwu-deploy/hooks/demo", self.script)
        self.assertIn("-m 0700 /var/lib/fuwu-deploy /srv/fuwu-releases/demo/beta", self.script)
        for unexpected in ("test@local", "sudo", "PRIVATE KEY", "__FUWU_CHANNEL__"):
            self.assertNotIn(unexpected, self.script)
        self.assertEqual(payload(self.script, "FUWU_RECEIVER"),
                         (server_bootstrap._SCRIPTS / "fuwu-deploy").read_text().rstrip())

    def test_rejects_bad_inputs_and_missing_assets(self):
        for args in ((KEY + "\necho unsafe", "demo", "beta"), (KEY, "demo;id", "beta"),
                     (KEY, "demo", "beta\n"), ("ssh-ed25519 " + "A" * 68, "demo", "beta"),
                     ("ssh-rsa AAAA", "demo", "beta"), (None, "demo", "beta")):
            with self.subTest(args=args), self.assertRaises(ReleaseError):
                server_bootstrap.startup_script(*args)
        with patch.object(server_bootstrap, "_SCRIPTS", self.root), self.assertRaises(ReleaseError) as error:
            server_bootstrap.startup_script(KEY, "demo", "stable")
        self.assertEqual(error.exception.code, "deploy_bootstrap_unavailable")

    def install(self):
        # 重定向到临时目录后再运行原始入口，覆盖接收器与脚本间的参数和回执。
        self.channel = self.root / "releases/demo/beta"
        self.channel.mkdir(mode=0o700, parents=True)
        self.current = self.channel / "current"
        (self.root / "state").mkdir(mode=0o700)
        (self.root / "hooks").mkdir(mode=0o755)
        self.receiver = self.root / "fuwu-deploy"
        self.receiver.write_text(payload(self.script, "FUWU_RECEIVER")
                                 .replace("/etc/fuwu-deploy/hooks", str(self.root / "hooks"))
                                 .replace("/var/lib/fuwu-deploy", str(self.root / "state"))
                                 .replace("HOOK_OWNER = 0", "HOOK_OWNER = os.geteuid()"))
        hook = self.root / "hooks/demo"
        hook.write_text(payload(self.script, "FUWU_HOOK")
                        .replace("#!/usr/bin/python3 -I", "#!/usr/bin/env python3")
                        .replace("/srv/fuwu-releases", str(self.root / "releases")))
        hook.chmod(0o755)

    def receive(self, data, version, *, channel="beta", expected=0):
        command = [sys.executable, "-I", self.receiver, "demo", channel, version, "demo+linux.bin",
                   hashlib.sha256(data).hexdigest(), str(len(data))]
        result = subprocess.run(command, input=data, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, expected, result.stderr)
        self.assertEqual(result.stdout, b"FUWU_DEPLOY_OK\n" if expected == 0 else b"")

    def test_install_switch_and_reselect_version_without_overwriting(self):
        self.install()
        active = self.current / "demo+linux.bin"
        original = b"\x00\xff" * 600_000
        self.receive(original, "1.0.0")
        self.assertEqual(self.current.readlink(), Path("1.0.0"))
        self.assertEqual(active.read_bytes(), original)
        self.assertEqual(active.stat().st_mode & 0o777, 0o400)
        self.receive(b"new", "1.1.0")
        self.receive(b"changed", "1.0.0", expected=24)
        self.receive(b"other", "1.2.0", channel="stable", expected=24)
        self.assertEqual(active.read_bytes(), b"new")
        self.receive(original, "1.0.0")
        self.assertEqual(active.read_bytes(), original)
        self.assertEqual((self.channel / "1.1.0/demo+linux.bin").read_bytes(), b"new")

    def test_never_follow_release_symlinks_or_overwrite_non_pointer(self):
        self.install()
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        (self.channel / "1.0.0").symlink_to(elsewhere)
        self.receive(b"forbidden", "1.0.0", expected=24)
        self.assertFalse(list(elsewhere.iterdir()))
        self.assertFalse(self.current.is_symlink())
        self.current.write_bytes(b"reserved")
        self.receive(b"forbidden", "2.0.0", expected=24)
        self.assertEqual(self.current.read_bytes(), b"reserved")
