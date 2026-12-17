"""验证一键安装白名单和目标机配置的一致性，不执行安装脚本。"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fuwu_service import install_profiles, install_receiver
from fuwu_service.errors import ReleaseError


class InstallProfileTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.directory = self.root / "secrets"
        self.directory.mkdir(mode=0o700)
        self.path = self.directory / "install-profiles.json"
        self.script = self.directory / "install.sh"
        self.script.write_text("echo test-only\n")
        self.script.chmod(0o600)
        self.enterContext(patch.dict(os.environ, {"FUWU_INSTALL_ROOT": str(self.root), "FUWU_INSTALL_PROFILES": ""}))
        self.demo = {
            "name": "测试", "repository": "org/demo", "version": "1.0.1", "channel": "stable",
            "artifact": "demo.tar.gz", "sha256": "d" * 64, "size": 1234, "revision": "a" * 40,
            "port": 18081, "healthPath": "/health", "root": "/opt/demo", "install": "install.sh",
        }
        self.heyue = dict(self.demo, repository="shiyi-log/heyue", install="heyue-nile.sh",
                          root="/opt/heyue-python", port=2222, healthPath="/api/health",
                          artifact="heyue-python-1.0.1.tar.gz")
        self.tron = dict(self.demo, repository="shiyi-log/tron", install="tron.sh", root="/opt/tron-fuwu",
                         port=18080, healthPath="/", artifact="tron-python-1.0.1.tar.gz")

    def save(self, **rows):
        self.path.write_text(json.dumps(rows))
        self.path.chmod(0o600)

    def invalid(self):
        with self.assertRaises(ReleaseError) as caught:
            install_profiles.load_profiles()
        self.assertEqual((caught.exception.code, caught.exception.status), ("install_profile_unavailable", 503))
        self.assertNotIn(str(self.root), str(caught.exception))
        self.assertNotIn("test-only", str(caught.exception))

    def test_path_default_override_permissions_and_missing_config(self):
        self.assertEqual(install_profiles.load_profiles(), {})
        self.save(demo=self.demo)
        other = self.path.rename(self.directory / "approved.json")
        with patch.dict(os.environ, {"FUWU_INSTALL_PROFILES": str(other)}):
            self.assertEqual(set(install_profiles.load_profiles()), {"demo"})
            other.chmod(0o640)
            self.invalid()
        self.path.symlink_to(other)
        self.invalid()
        with patch.dict(os.environ, {"FUWU_INSTALL_PROFILES": "relative.json"}):
            self.invalid()

    def test_scripts_are_local_regular_files_and_must_be_readable(self):
        self.save(demo=self.demo)
        self.script.chmod(0o666)
        self.invalid()
        self.script.unlink()
        self.invalid()
        self.script.symlink_to(self.path)
        self.invalid()
        self.script.unlink()
        self.script.write_text("exit 0")
        self.directory.chmod(0o777)
        self.invalid()

    def test_hash_binds_project_artifact_and_script_content(self):
        undo = self.directory / "undo.sh"
        undo.write_text("exit 0")
        self.save(demo=dict(self.demo, rollback="undo.sh"))
        original = install_profiles.load_profiles()["demo"]
        self.assertEqual(original["rollback"], "exit 0")
        self.assertEqual(original["install"], self.script.read_text())
        self.assertEqual(install_profiles.load_profiles()["demo"], original)
        for name, row in [("other", self.demo), ("demo", dict(self.demo, sha256="c" * 64))]:
            self.save(**{name: dict(row, rollback="undo.sh")})
            self.assertNotEqual(original["hash"], install_profiles.load_profiles()[name]["hash"])
        self.save(demo=dict(self.demo, rollback="undo.sh"))
        self.script.write_text("exit 1")
        self.assertNotEqual(original["hash"], install_profiles.load_profiles()["demo"]["hash"])

    def test_receiver_can_use_all_three_approved_templates(self):
        self.save(heyue=self.heyue, tron=self.tron, demo=dict(self.demo, artifact="app.pyz", install="python-web.sh"))
        (self.directory / "tron.sh").write_text("echo test-only")
        profiles = install_profiles.load_profiles()
        self.assertIn("Nile", profiles["heyue"]["name"])
        self.assertNotIn("test-only", profiles["tron"]["install"])
        receiver = install_profiles.receiver_profiles(profiles)
        self.path.write_text(json.dumps(receiver))
        with patch.object(install_receiver, "CONFIG", self.path), patch.object(install_receiver, "OWNER", os.geteuid()):
            for key, profile in receiver.items():
                self.assertNotIn("repository", profile)
                self.assertNotIn("name", profile)
                self.assertEqual(install_receiver.load_profile(key, profile["hash"]), profile)

    def test_duplicate_json_keys_or_overlapping_resources_are_not_accepted(self):
        self.save(demo=self.demo)
        raw = json.dumps(self.demo)
        self.path.write_text('{"demo":' + raw + ',"demo":' + raw + '}')
        self.invalid()
        for change in ({"port": 2221}, {"port": 2222}, {"root": self.heyue["root"]}):
            self.save(demo={**self.demo, **change}, heyue=self.heyue)
            self.invalid()

    def test_invalid_fields_and_cross_project_installer_bindings(self):
        self.save(tron=dict(self.tron, root="/opt/tron.1"))
        self.invalid()
        for key, value in (
            ("install", "../install.sh"), ("rollback", "/tmp/install.sh"), ("rollback", "tron.sh"),
            ("sha256", "g" * 64), ("revision", "x"), ("size", True), ("port", False),
            ("root", "/opt/demo/subdir"), ("artifact", "../demo"), ("healthPath", "/../wrong"),
            ("healthPath", "//wrong"), ("healthPath", "/a//b"),
            ("healthPath", "https://example.invalid"), ("channel", "unknown"), ("version", "01.0.0"),
            ("name", []), ("repository", False), ("install", "python-web.sh"), ("unexpected", 42),
        ):
            with self.subTest(key=key, value=value):
                self.save(demo={**self.demo, key: value})
                self.invalid()
        for name, row in (("heyue", self.heyue), ("tron", self.tron)):
            for change in ({"repository": "other/repo"}, {"artifact": "wrong.pyz"}, {"channel": "beta"},
                           {"port": 4123}, {"healthPath": "/wrong"}):
                self.save(**{name: dict(row, **change)})
                self.invalid()
            self.save(demo=row)
            self.invalid()
