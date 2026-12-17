#!/bin/sh
# 仅接收管理员已固定摘要且由接收器复核的 TRON 正式发行包。
set -eu
exec >/dev/null 2>&1
[ "$#" -eq 6 ] && [ "$3" = stable ] && [ "$6" = 18080 ] || exit 1
export PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root DEBIAN_FRONTEND=noninteractive
umask 077
exec python3 -I - "$1" "$2" "$4" "$5" <<'PY'
import hashlib, io, json, os, re, shutil, subprocess, sys, tarfile
from pathlib import Path

_, source, version, revision, root = sys.argv
if (os.geteuid() or sys.version_info < (3, 11) or not Path(source).is_absolute()
        or Path(source).name != f'tron-python-{version}.tar.gz'
        or not re.fullmatch('/opt/[a-zA-Z0-9][a-zA-Z0-9_-]*', root)
        or not re.fullmatch(r'(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}', version)
        or not re.fullmatch('[0-9a-f]{40}', revision)):
    sys.exit(1)
body = Path(source).read_bytes()
manifest = dict(project='tron', repository='shiyi-log/tron', version=version, revision=revision)
with tarfile.open(fileobj=io.BytesIO(body), mode='r:gz') as package:
    def read(name, limit):
        item = package.getmember(f'tron-{version}/{name}')
        if not item.isfile() or not 0 < item.size <= limit:
            sys.exit(1)
        return package.extractfile(item).read()

    meta = json.loads(read('release.json', 8 << 20))
    name = 'backend/scripts/fuwu_release_client.py'
    code = read(name, 1 << 20)
    if (meta.get('schemaVersion') != 1 or any(meta[k] != v for k, v in manifest.items())
            or meta['files'][name] != dict(size=len(code), sha256=hashlib.sha256(code).hexdigest())):
        sys.exit(1)

# 保留已有 Docker。缺少运行时才在新机安装，拒绝移除既有软件包。
run = subprocess.check_call
engine = bool(shutil.which('docker'))
if engine:
    run(['docker', 'info'])
if not engine or subprocess.call(['docker', 'compose', 'version']):
    run(['/bin/sh', '-ec', """
. /etc/os-release
[ "$ID" = ubuntu ] && [ "$VERSION_CODENAME" = noble ]
if [ "$1" = plugin ]; then
    [ "$(dpkg-query -W -f='${db:Status-Status}' docker-ce)" = installed ]
else
    test ! -e /var/run/docker.sock
    test ! -d /var/lib/docker
fi
umask 022
apt-get update
if ! apt-cache policy docker-ce | grep -q 'https://download.docker.com/linux/ubuntu '; then
    apt-get --no-remove install -y ca-certificates curl
    install -d -m 0755 /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/fuwu-docker.asc
    chmod 0644 /etc/apt/keyrings/fuwu-docker.asc
    echo "deb [signed-by=/etc/apt/keyrings/fuwu-docker.asc] https://download.docker.com/linux/ubuntu noble stable" > /etc/apt/sources.list.d/fuwu-docker.list
    apt-get update
fi
if [ "$1" = plugin ]; then
    apt-get --no-remove --no-upgrade install -y docker-compose-plugin
else
    apt-get --no-remove --no-upgrade install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
    systemctl enable --now docker
fi
""", 'sh', 'plugin' if engine else 'engine'])
run(['docker', 'info'])
run(['docker', 'compose', 'version'])

# 调用同包安装器的本地入口，沿用其目录锁、清单校验、服务启动及健康检查。
client = {'__name__': 'tron_installer'}
exec(compile(code, name, 'exec'), client)
client['DockerDeployment'](Path(root)).deploy(manifest, body, update=False)
PY
