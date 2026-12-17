#!/bin/sh
# 仅供明确批准的 Nile 专用测试安装。正式上线不可复用此确认参数。
set -eu
exec >/dev/null 2>&1
[ "$#" -eq 6 ] && [ "$3" = stable ] && [ "$6" = 2222 ] || exit 1
umask 077
exec python3 -I - "$1" "$2" "$4" "$5" <<'PY'
import os, runpy, subprocess, sys, tarfile, tempfile
from pathlib import Path

_, source, version, revision, root = sys.argv
artifact = Path(source)
if (os.geteuid() or not artifact.is_absolute() or artifact.name != f"heyue-python-{version}.tar.gz"
        or not Path(root).is_absolute() or sys.version_info < (3, 11)):
    sys.exit(1)
with tempfile.TemporaryDirectory() as directory:
    # 仅从管理员已审阅并固定摘要的制品取出官方校验器，使用它校验整个包并解压。
    validator = Path(directory) / "validator.py"
    with tarfile.open(artifact, "r:gz") as package:
        item = package.getmember("scripts/build_python_release.py")
        if not item.isfile() or not 0 < item.size <= 1 << 20:
            sys.exit(1)
        validator.write_bytes(package.extractfile(item).read())
    checkout = Path(directory) / "source"
    runpy.run_path(str(validator))["validate_python_archive"](artifact, version, revision, checkout)
    subprocess.run([
        "/bin/bash", "scripts/install_heyue.sh", "--action", "install", "--mode", "python",
        "--network", "nile", "--new-test-install", "--configuration", "web",
        "--tag", "v" + version, "--revision", revision,
        "--release-source", "object-storage", "--release-storage-channel", "stable",
        "--release-storage-base-url", "https://fuwu.1213.cc/api/downloads/heyue",
        "--preverified-python-archive", source, "--preverified-python-archive-version", version,
        "--project-dir", root, "--api-port", "2221", "--web-port", "2222", "--web-host", "127.0.0.1",
    ], cwd=checkout, stdin=subprocess.DEVNULL, check=True)
PY
