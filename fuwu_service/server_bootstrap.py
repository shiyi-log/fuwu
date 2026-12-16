"""为新建的 Lightsail Ubuntu 服务器生成一次性初始化脚本。"""

from __future__ import annotations

import base64
import re
from pathlib import Path

from .errors import ReleaseError
from .projects import validate_project_id
from .validation import project_value, validate_channel


_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
_ED25519_HEADER = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20"


def _deploy_key(public_key: str) -> str:
    # 只把公钥算法和公钥本身写入启动脚本，丢弃本机生成的用户、主机名等注释。
    if isinstance(public_key, str):
        match = re.fullmatch(r"ssh-ed25519 ([A-Za-z0-9+/]{68})(?:[ \t][^\r\n]*)?\n?", public_key)
        if match and base64.b64decode(match[1]).startswith(_ED25519_HEADER):
            return "ssh-ed25519 " + match[1]
    raise ReleaseError("invalid_deploy_key", "部署公钥格式错误。", 422)


def startup_script(public_key: str, project: str, channel: str) -> str:
    """仅在指定项目和渠道下安装文件切换脚本，不向实例传送任何私钥。"""
    project_value(validate_project_id, project)
    validate_channel(channel)
    key = _deploy_key(public_key)
    try:
        receiver = (_SCRIPTS / "fuwu-deploy").read_text(encoding="utf-8")
        hook = (_SCRIPTS / "examples/deploy-release-file").read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        raise ReleaseError("deploy_bootstrap_unavailable", "缺少服务器初始化脚本。", 503) from None
    hook = hook.replace("__FUWU_CHANNEL__", channel)
    # 只适用于新机。若已有同名文件或用户则停止，最后才安装登录公钥。
    # Lightsail 会在脚本前插入 /bin/sh 引导段，Ubuntu 上不能依赖 Bash 解释用户数据。
    script = f"""#!/bin/sh
set -eu
umask 077
test -x /usr/bin/python3
for path in /usr/local/bin/fuwu-deploy /etc/fuwu-deploy /var/lib/fuwu-deploy /srv/fuwu-releases /home/fuwudeploy; do
    if [ -e "$path" ] || [ -L "$path" ]; then exit 1; fi
done
useradd --no-create-home --user-group --home-dir /home/fuwudeploy --shell /bin/sh fuwudeploy
install -d -o root -g root -m 0755 /etc/fuwu-deploy /etc/fuwu-deploy/hooks /srv/fuwu-releases /srv/fuwu-releases/{project}
install -d -o fuwudeploy -g fuwudeploy -m 0700 /var/lib/fuwu-deploy /srv/fuwu-releases/{project}/{channel}
cat > /usr/local/bin/fuwu-deploy <<'FUWU_RECEIVER'
{receiver.rstrip()}
FUWU_RECEIVER
cat > /etc/fuwu-deploy/hooks/{project} <<'FUWU_HOOK'
{hook.rstrip()}
FUWU_HOOK
chmod 0755 /usr/local/bin/fuwu-deploy /etc/fuwu-deploy/hooks/{project}
install -d -o root -g fuwudeploy -m 0750 /home/fuwudeploy /home/fuwudeploy/.ssh
echo 'restrict {key}' > /home/fuwudeploy/.ssh/authorized_keys
chown root:fuwudeploy /home/fuwudeploy/.ssh/authorized_keys
chmod 0640 /home/fuwudeploy/.ssh/authorized_keys
"""
    if len(script.encode()) >= 16 * 1024:
        raise ReleaseError("deploy_bootstrap_unavailable", "服务器初始化脚本过大。", 503)
    return script
