"""通过本机替身校验一键安装的 SSH 传输协议，不连接云服务器。"""
import dataclasses
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fuwu_service import install_transport
from fuwu_service.errors import ReleaseError
from fuwu_service.ssh_deploy import DeployTarget
from tests.local_python import start_local_python


PROFILE = "a" * 64
RECEIVER = "/usr/local/bin/fuwu-install"


class InstallTransportTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        key = self.directory / "identity"
        key.write_text("canary")
        key.chmod(0o600)
        hosts = self.directory / "known_hosts"
        hosts.touch(mode=0o600)
        self.target = DeployTarget("test-1", "主机", "tron", "stable", "host.invalid", 2233, "deploy", key, hosts)
        self.source = self.enterContext(tempfile.TemporaryFile())
        self.source.write(b"test")
        self.source.seek(0)
        self.meta = dict(version="1.13.0", artifact="tron-python-1.13.0.tar.gz", sha256="b" * 64, size=4,
                         revision="c" * 40, profile_hash=PROFILE)
        self.ssh = self.enterContext(patch.object(install_transport.subprocess, "Popen", side_effect=self.reply))
        self.output = b""
        self.returncode = 0

    def reply(self, _command, **options):
        # 保留真实管道、标准输入和进程回收，明确只启动本机测试子进程。
        script = "import sys;sys.stdout.buffer.write(bytes.fromhex(sys.argv[1]));sys.exit(int(sys.argv[2]))"
        return start_local_python(["-c", script, self.output.hex(), str(self.returncode)], **options)

    def probe(self):
        return install_transport.probe(self.target, PROFILE)

    def install(self):
        install_transport.install(self.target, self.source, **self.meta)

    def expect_error(self, operation, code):
        with self.assertRaises(ReleaseError) as caught:
            operation()
        self.assertEqual(caught.exception.code, code)
        for hidden in ("canary", self.target.host, str(self.directory)):
            self.assertNotIn(hidden, caught.exception.message)

    def test_probe_and_install_use_fixed_commands_and_checked_target(self):
        self.output = b"FUWU_FREE\n"
        self.assertEqual(self.probe(), "free")
        (command,), options = self.ssh.call_args
        self.assertEqual(command[-4:], [RECEIVER, "probe", "tron", PROFILE])
        self.assertEqual(options["stdin"], subprocess.DEVNULL)
        self.output = b"FUWU_INSTALL_OK\r\n"
        self.install()
        (command,), options = self.ssh.call_args
        self.assertEqual(command[-10:], [RECEIVER, "install", "tron", PROFILE, "stable", "1.13.0",
                                         self.meta["artifact"], "b" * 64, "4", "c" * 40])
        self.assertIs(options["stdin"], self.source)
        self.assertEqual(install_transport._INSTALL_TIMEOUT, 3600)
        for (command,), options in self.ssh.call_args_list:
            self.assertEqual(command[:4], ["/usr/bin/ssh", "-F", "/dev/null", "-T"])
            for option in ("BatchMode=yes", "StrictHostKeyChecking=yes", "ForwardAgent=no",
                           "UserKnownHostsFile=./known_hosts", "IdentitiesOnly=yes", "./identity"):
                self.assertIn(option, command)
            self.assertNotIn("canary", str(command))
            self.assertEqual(options["cwd"], self.directory)
            self.assertEqual(options["stderr"], subprocess.DEVNULL)
            self.assertFalse(options.get("shell"))
            self.assertNotIn("SSH_AUTH_SOCK", options["env"])
            self.assertNotIn("LD_LIBRARY_PATH", options["env"])

    def test_probe_only_accepts_explicit_state_with_successful_exit(self):
        for value in ("occupied", "busy", "incompatible"):
            self.output = ("FUWU_" + value.upper() + "\r\n").encode()
            self.assertEqual(self.probe(), value)
        self.returncode, self.output = 127, b""
        self.assertEqual(self.probe(), "incompatible")
        for code, output in ((0, b""), (0, b"FUWU_FREE\n\n"), (0, b"canary\nFUWU_FREE"),
                             (127, b"FUWU_FREE"), (255, b"FUWU_FREE"), (255, b"")):
            with self.subTest(code=code, output=output):
                self.returncode, self.output = code, output
                self.expect_error(self.probe, "install_probe_failed")
        self.ssh.side_effect = OSError("canary")
        self.expect_error(self.probe, "install_probe_failed")

    def test_install_maps_errors_and_requires_exact_healthy_reply(self):
        self.output = b"FUWU_INSTALL_OK"
        for code, error in ((21, "install_target_busy"), (22, "install_artifact_mismatch"),
                            (23, "install_profile_unavailable"), (24, "install_hook_failed"),
                            (25, "install_health_failed"), (26, "install_already_present"), (255, "install_ssh_failed")):
            with self.subTest(code=code):
                self.returncode = code
                self.expect_error(self.install, error)
        self.returncode = 0
        for output in (b"", b"FUWU_DEPLOY_OK", b"FUWU_INSTALL_OK\n\n", b"FUWU_INSTALL_OK canary"):
            with self.subTest(output=output):
                self.output = output
                self.expect_error(self.install, "install_ssh_failed")

    def test_rejects_bad_fields_and_rechecks_credentials_before_connecting(self):
        for key, bad in (("revision", "f" * 39), ("profile_hash", "a" * 64 + "\n"), ("artifact", "bad;cmd"),
                         ("sha256", "a" * 63), ("size", True), ("size", 0), ("version", "1.0.0;cmd")):
            with self.subTest(key=key), self.assertRaises(ReleaseError):
                install_transport.install(self.target, self.source, **{**self.meta, key: bad})
        with self.assertRaises(ReleaseError):
            install_transport.probe(self.target, "not-a-hash")
        with self.assertRaises(ReleaseError):
            install_transport.probe(dataclasses.replace(self.target, project="bad;cmd"), PROFILE)
        self.target.identity_file.chmod(0o644)
        self.expect_error(self.probe, "invalid_deploy_config")
        self.expect_error(self.install, "invalid_deploy_config")
        self.ssh.assert_not_called()

    def test_timeout_and_overlong_reply_stop_and_reap_the_subprocess(self):
        for operation, action, error, limit in (
            (self.probe, "pass", "install_probe_failed", 0.2),
            (self.install, "os.close(1)", "install_ssh_timeout", 0.2),
            (self.install, "os.write(1,b'x'*65536)", "install_ssh_failed", 2),
        ):
            def stalled(_command, **options):
                script = f"import os,time;{action};time.sleep(5)"
                self.process = start_local_python(["-c", script], **options)
                return self.process

            with self.subTest(error=error), patch.multiple(install_transport, _PROBE_TIMEOUT=limit, _INSTALL_TIMEOUT=limit):
                self.ssh.side_effect = stalled
                self.expect_error(operation, error)
                self.assertIsNotNone(self.process.returncode)
                self.assertTrue(self.process.stdout.closed)
