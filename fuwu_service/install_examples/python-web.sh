#!/bin/sh
# 自包含的 Python zipapp 读取 HOST 和 PORT，使用 systemd 临时身份运行。
set -eu
exec >/dev/null 2>&1
[ "$#" -eq 6 ] && [ "$6" -ge 1024 ] && [ "$6" -le 65535 ] || exit 1
umask 077
exec python3 -I - "$1" "$5" "$6" <<'PY'
import os, re, shutil, subprocess, sys, zipfile
from pathlib import Path

_, source, root, port = sys.argv
app = Path(source)
directory = Path(root)
if (os.geteuid() or not app.is_absolute() or app.suffix != ".pyz"
        or not re.fullmatch(r"/opt/[a-zA-Z0-9][a-zA-Z0-9._-]*", root) or ".." in root
        or not port.isdecimal() or not 1024 <= int(port) <= 65535):
    sys.exit(1)
with zipfile.ZipFile(app) as archive:
    if archive.namelist().count("__main__.py") != 1:
        sys.exit(1)
unit = f"fuwu-{directory.name}.service"
if subprocess.call(["systemctl", "cat", unit]) == 0:
    sys.exit(1)
# 只创建全新目录与服务文件，避免接管同名服务或覆盖已有程序。
directory.mkdir()
directory.chmod(0o755)
target = directory / "app.pyz"
shutil.copyfile(app, target)
target.chmod(0o644)
config = Path("/etc/systemd/system") / unit
with config.open("x") as stream:
    stream.write(f"""[Unit]
After=network.target
[Service]
DynamicUser=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=yes
NoNewPrivileges=yes
WorkingDirectory={root}
Environment=HOST=127.0.0.1 PORT={port}
ExecStart=/usr/bin/python3 -I {target}
Restart=on-failure
[Install]
WantedBy=multi-user.target
""")
config.chmod(0o644)
subprocess.check_call(["systemctl", "daemon-reload"])
subprocess.check_call(["systemctl", "enable", "--now", unit])
PY
