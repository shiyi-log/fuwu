"""用临时安装目录和回环 HTTP 服务验证一键安装及同机项目唯一性。"""

import fcntl
import hashlib
import io
import json
import os
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from fuwu_service import install_receiver as receiver


class InstallReceiverTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.config = self.tmp / "etc" / "profiles.json"
        self.state = self.tmp / "state"
        self.old = self.tmp / "releases"
        self.roots = self.tmp / "opt"
        for directory in (self.config.parent, self.state, self.roots):
            directory.mkdir(mode=0o700)
        self.enterContext(patch.multiple(
            receiver, OWNER=os.geteuid(), CONFIG=self.config, STATE=self.state, OLD_RELEASES=self.old,
            ROOT_BASE=self.roots, HEALTH_TIMEOUT=0.1, INSTALL_TIMEOUT=3,
        ))
        self.port = self.enterContext(patch.object(receiver, "port_free", return_value=True))
        self.health = self.enterContext(patch.object(receiver, "healthy", return_value=True))
        self.body = b"\x00\xff" * 4096
        self.profiles = {}
        for index, project in enumerate(("heyue", "tron")):
            self.profiles[project] = {
                "hash": hashlib.sha256(project.encode()).hexdigest(),
                "version": "1.2.3", "channel": "stable", "artifact": "app-1.2.3.tar.gz",
                "sha256": hashlib.sha256(self.body).hexdigest(), "size": len(self.body),
                "revision": "a" * 40, "port": 18080 + index, "healthPath": "/health",
                "root": str(self.roots / project),
                "install": """set -eu
test "$#" -eq 6
test "$(basename "$1")" = app-1.2.3.tar.gz
test "$2" = 1.2.3
test "$3" = stable
test "$4" = aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
echo hidden
echo hidden >&2
mkdir -p "$5"
cp "$1" "$5/artifact"
printf '%s' "$6" > "$5/port"
""",
                "rollback": 'touch "$5/rollback"',
            }
        self.save()

    def save(self):
        self.config.write_text(json.dumps(self.profiles))
        self.config.chmod(0o600)

    def call(self, args, *, body=None, expected=0, reply=""):
        output = io.StringIO()
        with redirect_stdout(output):
            result = receiver.main(args, io.BytesIO(self.body if body is None else body))
        self.assertEqual(result, expected)
        self.assertEqual(output.getvalue(), reply + "\n" if reply else "")

    def args(self, project="heyue"):
        p = self.profiles[project]
        return ["install", project, p["hash"], p["channel"], p["version"], p["artifact"],
                p["sha256"], str(p["size"]), p["revision"]]

    def probe(self, project, expected):
        self.call(["probe", project, self.profiles[project]["hash"]], body=b"", reply="FUWU_" + expected)

    def test_same_machine_can_host_both_projects_but_never_a_second_copy(self):
        self.probe("heyue", "FREE")
        self.call(self.args(), reply="FUWU_INSTALL_OK")
        self.probe("heyue", "OCCUPIED")
        self.probe("tron", "FREE")
        self.call(self.args("tron"), reply="FUWU_INSTALL_OK")
        for project, profile in self.profiles.items():
            with self.subTest(project=project):
                self.probe(project, "OCCUPIED")
                self.call(self.args(project), expected=26)
                self.assertEqual((self.roots / project / "artifact").read_bytes(), self.body)
                self.assertEqual((self.roots / project / "port").read_text(), str(profile["port"]))
                self.assertTrue((self.state / f"{project}.json").is_file())
        self.assertEqual(self.health.call_count, 2)

    def test_existing_project_remains_occupied_after_changing_channel_version_and_path(self):
        self.call(self.args(), reply="FUWU_INSTALL_OK")
        marker = self.state / "heyue.json"
        self.assertEqual(json.loads(marker.read_text())["status"], "installed")
        self.profiles["heyue"].update(channel="beta", version="2.0.0", hash="f" * 64,
                                      root=str(self.roots / "heyue-beta"), port=19090)
        self.save()
        self.probe("heyue", "OCCUPIED")
        self.call(self.args(), expected=26)
        self.assertFalse((self.roots / "heyue-beta").exists())

    def test_timeout_preserves_uncertainty_and_releases_the_machine_lock(self):
        self.profiles["heyue"]["install"] = "exec sleep 10"
        self.profiles["heyue"].pop("rollback")
        self.save()
        with patch.object(receiver, "INSTALL_TIMEOUT", 0.1):
            self.call(self.args(), expected=24)
        self.assertEqual(json.loads((self.state / "heyue.json").read_text())["status"], "uncertain")
        self.probe("heyue", "OCCUPIED")
        self.probe("tron", "FREE")
        self.health.assert_not_called()

    def test_probe_does_not_reserve_or_authorize_overwriting_existing_installations(self):
        self.probe("heyue", "FREE")
        root = self.roots / "heyue"
        root.mkdir()
        (root / "data").write_text("existing")
        self.probe("heyue", "OCCUPIED")
        self.call(self.args(), expected=26)
        self.assertEqual((root / "data").read_text(), "existing")
        old = self.old / "tron" / "beta"
        old.mkdir(parents=True)
        (old / "current").symlink_to("1.0.0")
        self.probe("tron", "OCCUPIED")
        self.call(self.args("tron"), expected=26)
        self.health.assert_not_called()

    def test_machine_lock_excludes_other_projects_and_busy_port_rejects_install(self):
        with (self.state / "install.lock").open("xb") as lock:
            os.fchmod(lock.fileno(), 0o600)
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.probe("heyue", "BUSY")
            self.call(self.args("tron"), expected=21)
        self.port.return_value = False
        self.probe("heyue", "OCCUPIED")
        self.call(self.args(), expected=26)
        self.assertFalse(any(self.roots.iterdir()))

    def test_truncated_extra_and_corrupt_data_leave_no_installation(self):
        for data in (self.body[:-1], self.body + b"x", b"x" * len(self.body)):
            self.call(self.args(), body=data, expected=22)
            self.probe("heyue", "FREE")
        self.assertFalse(any(self.roots.iterdir()))
        self.health.assert_not_called()

    def test_only_approved_artifact_and_profile_are_accepted(self):
        self.call(["probe", "heyue", "d" * 64], reply="FUWU_INCOMPATIBLE")
        for index, value in [(2, "d" * 64), (3, "beta"), (4, "1.2.4"), (5, "other.tar.gz"),
                             (6, "c" * 64), (7, "200"), (8, "b" * 40)]:
            with self.subTest(index=index):
                args = self.args()
                args[index] = value
                self.call(args, expected=23)
        self.config.chmod(0o644)
        self.probe("heyue", "INCOMPATIBLE")
        self.call(self.args(), expected=23)
        self.assertFalse(any(self.roots.iterdir()))

    def test_failed_installer_and_failed_health_preserve_uncertain_state_after_rollback(self):
        self.profiles["heyue"]["install"] += "exit 1\n"
        self.profiles["tron"]["rollback"] += "\nexit 1"
        self.save()
        self.health.return_value = False
        for project, code in (("heyue", 24), ("tron", 25)):
            with self.subTest(project=project):
                self.call(self.args(project), expected=code)
                self.assertTrue((self.roots / project / "rollback").exists())
                self.assertTrue((self.state / f"{project}.json").is_file())
                for file in (self.roots / project).iterdir():
                    file.unlink()
                self.probe(project, "OCCUPIED")
                self.call(self.args(project), expected=26)
        self.health.assert_called_once()


class InstallHealthTests(unittest.TestCase):
    def test_only_direct_http_200_on_configured_path_counts(self):
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(self.path)
                self.send_response(200 if self.path == "/health" else 302)
                self.send_header("Location", "/health")
                self.end_headers()

            def log_message(self, *_):
                pass

        with HTTPServer(("127.0.0.1", 0), Handler) as server, patch.object(receiver, "HEALTH_TIMEOUT", 0.15):
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
            thread.start()
            try:
                profile = {"port": server.server_port, "healthPath": "/health"}
                self.assertFalse(receiver.port_free(server.server_port))
                self.assertTrue(receiver.healthy(profile))
                seen.clear()
                self.assertFalse(receiver.healthy({**profile, "healthPath": "/redirect"}))
                self.assertEqual(set(seen), {"/redirect"})
            finally:
                server.shutdown()
                thread.join(timeout=2)
