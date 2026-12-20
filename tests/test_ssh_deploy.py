"""本地模拟部署目标与 SSH 回执，不连接真实主机。"""
import dataclasses
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fuwu_service.errors import ReleaseError
from fuwu_service import ssh_deploy
from fuwu_service.ssh_deploy import load_targets, send_artifact, validate_artifact_name
from tests.local_python import start_local_python


class SSHDeployTests(unittest.TestCase):
    def setUp(self):
        self.run_ssh = self.enterContext(patch("fuwu_service.ssh_deploy.subprocess.Popen"))
        self.run_ssh.side_effect = self.local_reply
        self.output = b"FUWU_DEPLOY_OK\n"
        self.returncode = 0
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.directory = self.root / "secrets" / "deploy"
        self.directory.mkdir(mode=0o700, parents=True)
        self.path = self.directory / "targets.json"
        self.identity = self.directory / "demo.pem"
        self.hosts = self.directory / "known_hosts"
        self.identity.write_text("private-canary", encoding="utf-8")
        self.identity.chmod(0o400)
        self.hosts.write_text("hosts-canary", encoding="utf-8")
        self.hosts.chmod(0o644)
        self.row = {
            "id": "demo-1", "name": "演示", "project": "foo", "channel": "stable",
            "host": "example.invalid", "port": 2222, "user": "deploy-user",
            "identityFile": self.identity.name, "knownHostsFile": self.hosts.name,
        }
        self.write_targets(self.row)
        self.enterContext(patch.dict(os.environ, {"FUWU_DEPLOY_TARGETS_FILE": str(self.path)}))
        self.source = self.enterContext(tempfile.TemporaryFile())
        self.source.write(b"test")
        self.source.seek(0)
        self.metadata = {"version": "1.10.2", "artifact": "demo-1.10.2+linux.tar.gz", "sha256": "a" * 64, "size": 4}

    def local_reply(self, _command, **options):
        # 执行固定的本地替身，保留真实的文件输入、管道与进程回收行为。
        program = "import os,sys; os.write(1, bytes.fromhex(sys.argv[1])); sys.exit(int(sys.argv[2]))"
        self.process = start_local_python(["-c", program, self.output.hex(), str(self.returncode)], **options)
        return self.process

    def write_targets(self, *rows):
        self.path.write_text(json.dumps({"targets": rows}), encoding="utf-8")
        self.path.chmod(0o640)

    def assert_safe_error(self, code, status, operation, *args, **kwargs):
        with self.assertRaises(ReleaseError) as caught:
            operation(*args, **kwargs)
        self.assertEqual((caught.exception.code, caught.exception.status), (code, status))
        for value in ("canary", self.row["host"], self.row["user"], str(self.root)):
            self.assertNotIn(value, str(caught.exception))

    def test_runtime_default_empty_and_public_fields(self):
        with patch.dict(os.environ, {"FUWU_DEPLOY_TARGETS_FILE": "", "FUWU_INSTALL_ROOT": str(self.root)}):
            target, = load_targets()
            self.assertEqual(target.public(), {key: self.row[key] for key in ("id", "name", "project", "channel")})
            with self.assertRaises(dataclasses.FrozenInstanceError):
                target.host = "changed.invalid"
            self.assertNotIn("example.invalid", repr(target))
            self.assertNotIn(str(self.root), repr(target))
            self.path.unlink()
            self.assertEqual(load_targets(), [])
        self.assertEqual(load_targets(), [])
        self.write_targets()
        self.assertEqual(load_targets(), [])
        self.run_ssh.assert_not_called()

    def test_all_targets_must_be_valid_and_unique(self):
        for text in ("{canary", "[]", "{}", '{"targets":{}}', '{"targets":[null]}'):
            with self.subTest(text=text):
                self.path.write_text(text, encoding="utf-8")
                self.assert_safe_error("invalid_deploy_config", 503, load_targets)
        self.write_targets(self.row, self.row)
        self.assert_safe_error("invalid_deploy_config", 503, load_targets)
        bad_values = {
            "id": ["../target", "A"], "name": ["   ", "bad\nname", None],
            "project": ["foo/bar", "foo..bar", "foo-"], "channel": ["dev", []],
            "host": ["-bad", "user@host", "host:2222", "host invalid", "https://example.invalid", "1.2.3.456"],
            "port": [0, True, 65536, "22"], "user": ["-root", "user name", "deploy;other"],
            "identityFile": ["../demo.pem", "./demo.pem", str(self.identity), "absent.pem"],
            "knownHostsFile": ["../known_hosts", str(self.hosts), "absent", self.identity.name],
            "command": ["custom-command"],
        }
        for field, values in bad_values.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    self.write_targets(self.row, {**self.row, "id": "second", field: value})
                    self.assert_safe_error("invalid_deploy_config", 503, load_targets)

    def test_rejects_relative_paths_traversal_and_symlinks(self):
        linked = self.root / "linked"
        linked.symlink_to(self.directory, target_is_directory=True)
        for path in ("targets.json", self.directory / ".." / "deploy" / self.path.name, linked / self.path.name):
            with self.subTest(path=path), patch.dict(os.environ, {"FUWU_DEPLOY_TARGETS_FILE": str(path)}):
                self.assert_safe_error("invalid_deploy_config", 503, load_targets)
        for path in (self.path, self.hosts, self.identity):
            with self.subTest(path=path):
                original = path.rename(path.with_suffix(".saved"))
                path.symlink_to(original)
                self.assert_safe_error("invalid_deploy_config", 503, load_targets)
                path.unlink()
                original.rename(path)

    def test_checks_permissions_and_rechecks_before_connection(self):
        self.identity.chmod(0o600)
        target, = load_targets()
        for path, mode in (
            (self.identity, 0o640), (self.identity, 0o700), (self.hosts, 0o664),
            (self.path, 0o606), (self.directory, 0o770),
        ):
            with self.subTest(path=path, mode=mode):
                previous = path.stat().st_mode & 0o777
                path.chmod(mode)
                self.assert_safe_error("invalid_deploy_config", 503, load_targets)
                path.chmod(previous)
        self.hosts.unlink()
        self.assert_safe_error("invalid_deploy_config", 503, send_artifact, target, self.source, **self.metadata)
        self.run_ssh.assert_not_called()

    def test_only_approved_command_and_checked_file_are_forwarded(self):
        for host in ("example.invalid", "192.0.2.1", "2001:db8::1"):
            with self.subTest(host=host):
                self.write_targets({**self.row, "host": host, "channel": "beta"})
                target, = load_targets()
                send_artifact(target, self.source, **self.metadata)
                (command,), options = self.run_ssh.call_args
                self.assertEqual(command[:4], ["/usr/bin/ssh", "-F", "/dev/null", "-T"])
                self.assertEqual(command[-12:], [
                    "-p", "2222", "-l", "deploy-user", host,
                    "/usr/local/bin/fuwu-deploy", "foo", "beta", "1.10.2", self.metadata["artifact"], "a" * 64, "4",
                ])
                for option in (
                    "BatchMode=yes", "StrictHostKeyChecking=yes", "IdentitiesOnly=yes", "ForwardAgent=no",
                    "IdentityAgent=none", "ClearAllForwardings=yes", "GlobalKnownHostsFile=/dev/null",
                    "UserKnownHostsFile=./known_hosts", "UpdateHostKeys=no", "./demo.pem",
                ):
                    self.assertIn(option, command)
                self.assertNotIn("private-canary", str(command))
                self.assertFalse(options.get("shell"))
                self.assertEqual(options["cwd"], self.directory)
                self.assertIs(options["stdin"], self.source)
                self.assertEqual(options["stderr"], subprocess.DEVNULL)
                self.assertEqual(ssh_deploy._SSH_TIMEOUT, 600)
                self.assertNotIn("SSH_AUTH_SOCK", options["env"])
                self.assertNotIn("LD_LIBRARY_PATH", options["env"])

    def test_invalid_metadata_or_target_never_starts_ssh(self):
        target, = load_targets()
        for name in ("SHA256SUMS", "manifest.json", ".file", "-name", "foo/bar", "foo;bad", "a" * 256, "a\n", None):
            with self.subTest(name=name):
                self.assert_safe_error("invalid_deploy_artifact", 422, validate_artifact_name, name)
        for field, value in (
            ("version", "v1.0.0"), ("version", "1.0.0;bad"), ("artifact", "manifest.json"), ("sha256", "a" * 63),
            ("sha256", "Z" * 64), ("size", 0), ("size", True), ("size", "4"),
        ):
            with self.subTest(field=field, value=value):
                code = "invalid_version" if field == "version" else "invalid_deploy_artifact"
                self.assert_safe_error(code, 422, send_artifact, target, self.source, **{**self.metadata, field: value})
        for field in ("host", "user", "project", "channel"):
            changed = dataclasses.replace(target, **{field: "-bad"})
            self.assert_safe_error("invalid_deploy_config", 503, send_artifact, changed, self.source, **self.metadata)
        self.run_ssh.assert_not_called()

    def test_failures_are_fixed_and_only_exact_acknowledgement_succeeds(self):
        target, = load_targets()
        for returncode, code, status in (
            (20, "deploy_arguments_rejected", 502), (21, "deploy_target_busy", 409),
            (22, "deploy_artifact_mismatch", 502), (23, "deploy_receiver_unavailable", 502),
            (24, "deploy_hook_failed", 502), (25, "deploy_hook_timeout", 504), (255, "deploy_ssh_failed", 502),
        ):
            with self.subTest(returncode=returncode):
                self.returncode = returncode
                self.assert_safe_error(code, status, send_artifact, target, self.source, **self.metadata)
        self.returncode = 0
        for output in (b"", b"canary\nFUWU_DEPLOY_OK\n", b"FUWU_DEPLOY_OK\n\n", b"FUWU_DEPLOY_OK canary"):
            with self.subTest(output=output):
                self.output = output
                self.assert_safe_error("deploy_ssh_failed", 502, send_artifact, target, self.source, **self.metadata)
        self.run_ssh.side_effect = FileNotFoundError("canary")
        self.assert_safe_error("deploy_ssh_unavailable", 503, send_artifact, target, self.source, **self.metadata)

    def test_overlong_reply_and_timeout_stop_and_reap_process(self):
        target, = load_targets()
        for action, timeout, code, status in (
            ("os.write(1, b'x' * 65536)", 2, "deploy_ssh_failed", 502),
            ("pass", 0.15, "deploy_ssh_timeout", 504),
            ("os.close(1)", 0.15, "deploy_ssh_timeout", 504),
        ):
            with self.subTest(action=action), patch.object(ssh_deploy, "_SSH_TIMEOUT", timeout):
                def stalled_receiver(_command, **options):
                    program = f"import os,time; {action}; time.sleep(5)"
                    self.process = start_local_python(["-c", program], **options)
                    return self.process

                self.run_ssh.side_effect = stalled_receiver
                self.assert_safe_error(code, status, send_artifact, target, self.source, **self.metadata)
                self.assertIsNotNone(self.process.returncode)
                self.assertTrue(self.process.stdout.closed)
