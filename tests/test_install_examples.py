"""离线检查安装适配器，不调用真实云端、安装器、Docker 或系统服务。"""
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
from unittest.mock import Mock
import zipfile

import pytest


EXAMPLES = Path(__file__).resolve().parents[1] / "fuwu_service" / "install_examples"
REVISION = "b" * 40


def _archive(path, members):
    with tarfile.open(path, "w:gz") as tar:
        for name, body in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))


def _adapter(monkeypatch, name, args, *, engine=True):
    # 仅运行嵌入的本地逻辑，子进程全部替换为调用记录。
    path = EXAMPLES / name
    code = path.read_text().split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
    monkeypatch.setattr(sys, "argv", ["-", *map(str, args)])
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setattr(shutil, "which", lambda *_: "/usr/bin/docker" if engine else None)
    for function in ("check_call", "call", "run"):
        monkeypatch.setattr(subprocess, function, Mock(return_value=0))
    namespace = {}
    exec(compile(code, str(path), "exec"), namespace)
    return namespace


@pytest.mark.parametrize("script", ["heyue-nile.sh", "tron.sh", "python-web.sh"])
def test_install_example_syntax_and_arguments(script):
    path = EXAMPLES / script
    subprocess.run(["/bin/sh", "-n", path], check=True)
    result = subprocess.run(["/bin/sh", path, "/no-file", "1.2.3", "beta", REVISION, "/opt/demo", "0"])
    assert result.returncode != 0


def test_heyue_only_nile_and_pinned_package(tmp_path, monkeypatch):
    archive = tmp_path / "heyue-python-1.2.3.tar.gz"
    _archive(archive, {"scripts/build_python_release.py": b"""
def validate_python_archive(source, version, revision, checkout):
    if source.name != "heyue-python-1.2.3.tar.gz" or version != "1.2.3" or revision != "b" * 40:
        raise ValueError
"""})
    _adapter(monkeypatch, "heyue-nile.sh", [archive, "1.2.3", REVISION, "/opt/heyue-python"])
    command = subprocess.run.call_args.args[0]
    assert command[:2] == ["/bin/bash", "scripts/install_heyue.sh"]
    assert "--new-test-install" in command
    assert command[command.index("--network") + 1] == "nile"
    assert command[command.index("--preverified-python-archive") + 1] == str(archive)
    assert command[command.index("--revision") + 1] == REVISION
    assert command[command.index("--web-port") + 1] == "2222"
    with pytest.raises(ValueError):
        _adapter(monkeypatch, "heyue-nile.sh", [archive, "1.2.3", "a" * 40, "/opt/heyue-python"])
    subprocess.run.assert_not_called()


def test_tron_uses_local_package_and_installs_only_missing_dependencies(tmp_path, monkeypatch):
    path = tmp_path / "tron-python-1.2.3.tar.gz"
    client = b"""
class DockerDeployment:
    def __init__(self, root):
        self.root = root
    def deploy(self, manifest, body, *, update):
        global received
        received = self.root, manifest, body, update
"""
    name = "backend/scripts/fuwu_release_client.py"
    meta = {"project": "tron", "repository": "shiyi-log/tron", "version": "1.2.3", "schemaVersion": 1,
            "revision": REVISION, "tag": "v1.2.3",
            "files": {name: {"sha256": hashlib.sha256(client).hexdigest(), "size": len(client)}}}
    _archive(path, {"tron-1.2.3/release.json": json.dumps(meta).encode(), "tron-1.2.3/" + name: client})
    result = _adapter(monkeypatch, "tron.sh", [path, "1.2.3", REVISION, "/opt/tron-fuwu"])
    root, manifest, body, update = result["client"]["received"]
    assert str(root) == "/opt/tron-fuwu" and body == path.read_bytes() and not update
    assert manifest["revision"] == REVISION and manifest["version"] == "1.2.3"
    assert all(call.args[0][0] == "docker" for call in subprocess.check_call.call_args_list)
    _adapter(monkeypatch, "tron.sh", [path, "1.2.3", REVISION, "/opt/tron-fuwu"], engine=False)
    apt = subprocess.check_call.call_args_list[0].args[0]
    assert apt[:2] == ["/bin/sh", "-ec"] and apt[-1] == "engine"
    assert "signed-by=/etc/apt/keyrings/fuwu-docker.asc" in apt[2]
    assert "docker-compose-plugin" in apt[2] and "--no-remove" in apt[2]
    with pytest.raises(SystemExit):
        _adapter(monkeypatch, "tron.sh", [path, "1.2.3", "a" * 40, "/opt/tron-fuwu"])
    subprocess.check_call.assert_not_called()


def test_python_web_requires_zipapp_entrypoint(tmp_path, monkeypatch):
    path = tmp_path / "app.pyz"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("index.html", "example")
    with pytest.raises(SystemExit):
        _adapter(monkeypatch, "python-web.sh", [path, "/opt/python-web", 18081])
    subprocess.call.assert_not_called()
    subprocess.check_call.assert_not_called()
