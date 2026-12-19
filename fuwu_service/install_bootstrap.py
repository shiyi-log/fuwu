"""把已经在管理机核准的安装规则装入新机，或为旧机生成一次性接入脚本。"""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
from pathlib import Path

from .errors import ReleaseError
from .install_profiles import load_profiles, receiver_profiles


def enrollment_script(profiles: dict) -> str:
    # 目标机只允许调用固定接收器。配置及接收器由系统管理员持有，部署用户不能替换。
    receiver = Path(__file__).with_name("install_receiver.py").read_text(encoding="utf-8")
    config = json.dumps(receiver_profiles(profiles), ensure_ascii=False, sort_keys=True)
    receiver_marker = "FUWU_RECEIVER_PY_" + hashlib.sha256(receiver.encode()).hexdigest()[:16]
    config_marker = "FUWU_PROFILES_" + hashlib.sha256(config.encode()).hexdigest()[:16]
    if receiver_marker in receiver or config_marker in config:
        raise ReleaseError("deploy_bootstrap_unavailable", "初始化脚本含有保留标记。", 503)
    return f"""#!/bin/sh
set -eu
umask 077
test "$(id -u)" -eq 0
id fuwudeploy >/dev/null
test -x /usr/bin/sudo
test -x /usr/sbin/visudo
test ! -L /etc/fuwu-install
install -d -o root -g root -m 0700 /etc/fuwu-install
work=$(mktemp -d /etc/fuwu-install/.new.XXXXXXXX)
trap 'rm -rf "$work"' EXIT
cat > "$work/receiver" <<'{receiver_marker}'
{receiver.rstrip()}
{receiver_marker}
cat > "$work/config" <<'{config_marker}'
{config}
{config_marker}
cat > "$work/wrapper" <<'FUWU_WRAPPER'
#!/bin/sh
exec /usr/bin/sudo -n -- /etc/fuwu-install/receiver "$@"
FUWU_WRAPPER
echo 'fuwudeploy ALL=(root) NOPASSWD: /etc/fuwu-install/receiver' > "$work/permission"
/usr/sbin/visudo -cf "$work/permission" >/dev/null
chmod 0700 "$work/receiver"
chmod 0600 "$work/config"
mv -fT "$work/receiver" /etc/fuwu-install/receiver
mv -fT "$work/config" /etc/fuwu-install/profiles.json
install -o root -g root -m 0440 "$work/permission" /etc/sudoers.d/fuwu-install
install -o root -g root -m 0755 "$work/wrapper" /usr/local/bin/fuwu-install
"""


def with_installer(script: str, profiles: dict) -> str:
    # 登录公钥最后生效，防止云端刚能 SSH 就被误判为完成初始化。
    marker = "install -d -o root -g fuwudeploy"
    prefix, separator, suffix = script.partition(marker)
    if not separator:
        raise ReleaseError("deploy_bootstrap_unavailable", "初始化脚本缺少登录配置。", 503)
    data = (prefix + enrollment_script(profiles) + separator + suffix).encode()
    compressed = base64.b64encode(gzip.compress(data, mtime=0)).decode()
    result = f"""#!/bin/sh
set -eu
umask 077
script=$(mktemp)
trap 'rm -f "$script"' EXIT
echo '{compressed}' | base64 -d | gzip -dc > "$script"
/bin/sh "$script"
"""
    if len(result.encode()) >= 16 * 1024:
        raise ReleaseError("deploy_bootstrap_unavailable", "预置脚本超出云端大小限制，请缩减安装配置。", 422)
    return result


if __name__ == "__main__":
    profiles = load_profiles()
    if not profiles:
        raise SystemExit("缺少已核准的项目安装配置。")
    print(enrollment_script(profiles))
