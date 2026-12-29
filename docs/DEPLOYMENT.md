# 启动与部署说明

本文说明如何安装和更新 Fuwu 本身。如需从管理台手动将项目的发行部署到 AWS Lightsail 或其他 Linux 服务器，见[通过 SSH 部署发行](SSH_DEPLOYMENT.md)。

## 环境要求

- 直接运行后端：Python 3.14 和 uv。
- 容器部署：Docker Engine 与 Docker Compose 插件。
- 从源码运行 Vben 前端：Node.js 22.18.0 和 pnpm 10.33.0。
- 为 SQLite 数据库、受保护 staging 作业和对象存储凭据提供持久化空间。

## 直接运行后端

在仓库根目录安装依赖并准备 staging 目录：

```bash
uv sync --frozen
mkdir -p data/staging
chmod 700 data/staging
export FUWU_DATABASE="$PWD/data/fuwu.sqlite3"
export FUWU_STAGING_DIR="$PWD/data/staging"
```

首次创建超级管理员。命令会交互式读取用户名、显示名称和密码，不设默认账号：

```bash
uv run --frozen python -m fuwu_service.accounts bootstrap --database "$FUWU_DATABASE"
```

仓库根目录的 `fuwu.config.json` 保存首个超级管理员的用户名、显示名称和密码环境变量名称，不保存密码本身。也可以通过配置文件初始化：

```bash
export FUWU_SUPERADMIN_PASSWORD='部署环境中的强密码'
uv run --frozen python -m fuwu_service.accounts bootstrap-config --database "$FUWU_DATABASE"
```

该命令只允许在空账号库中创建一次超级管理员；成员注册、停用和密码重置由登录后的超级管理员在“账号管理”页面执行，接口权限为 `users.manage`。

### Fuwu 在线更新包

从 0.2.4 起，Fuwu 自身的正式发行、标签解析和更新包下载统一使用 [shiyi-work/fuwu](https://github.com/shiyi-work/fuwu/releases)。这项调整不改变管理台内其他项目绑定的仓库。

**从 0.2.3 及更早版本升级**。旧版更新器只查询原仓库，不能自动发现组织仓库的首个版本。由宿主操作员按下方 bootstrap 的保护要求完成一次切换。已有托管安装保留现有服务单元、配置和静态目录链接，先核对组织标签解析出的提交、正式附件的 `SHA256SUMS` 和 `fuwu-update.json`，备份 SQLite 和配置，在独立版本目录安装锁定依赖。确认无活动任务后原子切换 `current`，只重启 Fuwu 服务。检查版本、静态资源、登录及项目范围，并确认系统更新页能读取组织 Release。失败时先切回原版本并复查健康状态，避免覆盖切换后的业务数据。此次手动迁移不会生成在线更新任务。

自 0.2.5 起，托管的 `fuwu-server` 在启动时核对安装根、当前版本和虚拟环境路径。若 `.venv/.lock` 是当前服务用户所有的单链接空普通文件且存在组写或其他用户写权限，启动过程将其设为仅属主可读写的 `0600`。异常文件保留原状并记录警告，后续升级仍执行完整目录预检。升级后请核实 `current`、健康版本、任务状态及自动创建的 `data/backups/fuwu-<jobId>.sqlite3`，并确认新版本目录能通过下一次升级预检。

管理台“系统更新”页面由 `fuwu.update.manage` 权限保护。页面用 `GET /api/system-update` 检查最新正式 Release；确认后通过 HTTPS `POST /api/system-update` 提交版本 tag，并轮询 `/api/system-update/jobs/{jobId}` 显示下载、校验、备份、切换、重启及健康检查状态。每个正式 GitHub Release 包含由同一 `SOURCE_SHA` 构建的 `fuwu-update-X.Y.Z.tar.gz`，以及列出源码包和更新包摘要的 `SHA256SUMS`。更新包根目录固定包含 `fuwu-update.json`、`.python-version`、`manage.py`、`pyproject.toml`、`uv.lock`、`config/`、`fuwu_service/`、`release_api/` 和构建后的 `frontend/apps/web-antd/dist/`；清单中的 `formatVersion=1`、`project=fuwu`、`version`、`tag`、`revision` 必须分别与 Release 及精确提交一致。

在线更新时会从 GitHub 精确标签引用解析 40 位提交 SHA，附注标签需要逐层解析至提交。更新包中的 `revision` 必须与该提交一致。失败时仅清理本任务创建且仍能确认归属的目录，回滚未通过健康检查时保留新旧版本。

首次在线安装前必须由宿主操作员完成一次 bootstrap。旧的直接运行方式不会自动变成可更新安装：更新器只接受 root 所有、受保护的版本目录、有效 `current` 链接、经 `current` 路由到活动版本的 Nginx `dist` 链接，以及已运行的 `fuwu-server.service`。在线更新 worker 以 root systemd transient unit 运行，只接收固定安装根目录、绝对数据库路径、服务端口及系统工具路径，不导入应用 `.env` 中的密钥。生产 bootstrap 应先保存旧源码、构建后的静态资源、Nginx 配置与 SQLite 一致性快照，再按以下布局迁移；`.env`、`fuwu.config.json`、数据库、staging、logs 和 secrets 必须留在版本目录之外：

```text
/www/wwwroot/fuwu/
  .env
  fuwu.config.json
  fuwu.sqlite3
  staging/
  logs/
  data/
  releases/
    v0.1.0/
    v0.1.1/
  current -> /www/wwwroot/fuwu/releases/v0.1.1
  frontend/apps/web-antd/dist -> /www/wwwroot/fuwu/current/frontend/apps/web-antd/dist
```

`fuwu-server.service` 应由 root 管理，工作目录使用稳定路径 `/www/wwwroot/fuwu`，并启动 `/www/wwwroot/fuwu/current/.venv/bin/fuwu-server`。服务环境必须明确设置 `FUWU_INSTALL_ROOT=/www/wwwroot/fuwu`、`FUWU_DATABASE=/www/wwwroot/fuwu/fuwu.sqlite3`、`FUWU_STAGING_DIR=/www/wwwroot/fuwu/staging` 和 `FUWU_CONFIG_FILE=/www/wwwroot/fuwu/fuwu.config.json`；保留现有 `.env` 供应用密钥配置使用，并读回 `systemctl show` 确认这些路径与服务配置一致。从 0.1.2 起，配置 `FUWU_INSTALL_ROOT` 后默认根配置及相对 GitHub 凭据路径均以稳定安装根解析；显式 `FUWU_CONFIG_FILE` 和 `FUWU_GITHUB_CREDENTIALS_FILE` 仍优先。首次从 0.1.1 引导时，应将现有配置与受保护凭据文件固定为绝对路径，避免切换版本后丢失全局授权。Nginx 静态目录必须跟随 `current` 链接，否则 Python 服务切换后前端仍可能留在旧版本。bootstrap 需短暂停服完成接管；启用前读回服务版本、登录/API、静态资源、SQLite `PRAGMA integrity_check` 和 systemd 开机启动状态。之后每次在线更新会在 `data/backups/` 创建权限为 `0700` 的备份目录和权限为 `0600` 的 SQLite 一致性备份；更新器不替换 `.env`、根配置、凭据、数据库、staging 或日志。

bootstrap 按以下顺序执行，每一步都保留读回结果：

1. 记录当前进程的启动方式、端口与源码 revision；在权限为 `0700` 的备份目录保存旧源码、静态目录、配置和 Nginx vhost，用 SQLite backup API 创建权限为 `0600` 的一致性快照并验证 `PRAGMA integrity_check`。
2. 将校验过摘要和清单的更新包解到最终版本路径，在该路径运行 `uv sync --frozen --no-dev --project <版本目录> --python <Python 3.14 绝对路径>`。检查版本目录及其文件由 root 所有、不可由组或其他用户写入；依赖准备成功后再停旧进程。
3. 备份后将原静态目录替换为经过 `current` 的链接，原子建立 `current`，安装下述 systemd 单元并执行 `systemctl daemon-reload`、`systemctl enable --now fuwu-server.service`。Nginx 配置如有变化，使用实际运行的 Nginx 二进制先检查配置，再重载。
4. 读回 `systemctl show` 的工作目录、启动命令和非机密固定路径，确认服务为 active 且已启用开机启动；检查本机 `/healthz` 的版本、公开 HTTPS 登录页和 API、前端静态资源及数据库完整性。

示例 `/etc/systemd/system/fuwu-server.service` 如下；安装根、端口和工具路径应与宿主实际环境一致。`.env` 继续保存现有应用配置。systemd 的 `EnvironmentFile` 会覆盖同名 `Environment` 项，迁移前应核对 `.env` 中的固定路径、Host 和 Port 与单元一致，或移除这些同名项，并在启动后读回实际生效值：

```ini
[Unit]
Description=Fuwu release service
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=/www/wwwroot/fuwu
EnvironmentFile=-/www/wwwroot/fuwu/.env
Environment=PATH=/usr/local/bin:/usr/bin:/bin
Environment=FUWU_INSTALL_ROOT=/www/wwwroot/fuwu
Environment=FUWU_DATABASE=/www/wwwroot/fuwu/fuwu.sqlite3
Environment=FUWU_STAGING_DIR=/www/wwwroot/fuwu/staging
Environment=FUWU_CONFIG_FILE=/www/wwwroot/fuwu/fuwu.config.json
Environment=FUWU_GITHUB_CREDENTIALS_FILE=/www/wwwroot/fuwu/secrets/github_accounts.json
Environment=FUWU_HOST=127.0.0.1
Environment=FUWU_PORT=8088
ExecStart=/www/wwwroot/fuwu/current/.venv/bin/fuwu-server
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
```

bootstrap 验收失败时，先停新 systemd 服务，恢复保存的静态目录、Nginx 配置和旧启动方式，再验证原服务与数据；只在确认数据库被变更且需要恢复时，停服后使用一致性快照恢复数据库。旧版源码的人工恢复副本可能没有 `fuwu-update.json`，应按原启动方式恢复，不能视为在线更新器可接受的活动 release，也不能据此宣称完成了在线更新的自动回滚验收。

自 0.2.9 起，打包时读取上一正式版更新包，核对 GitHub 资产大小、SHA-256、清单版本、标签提交和主线祖先关系。只合入 `js/`、`jse/` 和 `css/` 中名称带八位内容哈希的脚本和样式。同名文件内容不一致、缺少上版正式包或校验失败均会阻止打包。首页、运行配置及固定名称的资源仅来自新构建。生产切换仍只改变 `current` 链接。

`fuwu-update.json` 的 `frontendAssets` 记录本次前端构建的指纹路径和 SHA-256，不含从上一版复制的文件。仅 0.2.8 可按文件名读取无索引的原始资源。以后只复制上一版索引中的文件，避免多代累积。跨多个版本的旧标签页还可使用下方的按需读取机制。回滚后的新版标签页不在保证范围内。

### 0.3.1 托管站点旧标签页兼容

对使用本机 `fuwu-server` 的 HTTPS 站点，将 [Nginx 示例](../scripts/examples/fuwu-static-compat.conf) 放在对应的 HTTPS server 内，替换原静态目录规则，端口应与实际回环监听地址一致。先备份站点配置，用正在运行的 Nginx 二进制执行配置检查后再平滑重载。旧版服务在缺少文件时仍会返回 404。需要停用时恢复原静态规则，重新检查并重载。

Nginx 首先读取活动目录，只有未命中的脚本或样式才交给本机服务。服务要求当前链接匹配运行版本，只读受保护的历史版本目录，用该版本自身的 `frontendAssets` 核对原路径和 SHA-256。历史首页、配置、无索引版本及继承文件不在查找范围内。不把旧文件回填到活动目录。长期兼容依赖保留对应的完整恢复目录，删除目录后该版独有资源不再可用。该功能不会自动清理恢复副本。

0.3.1 首次启动幂等创建 `manual_deployment_records`。旧表和自动任务不受影响。回退应用时保留新增表和审计记录，旧版界面仅能读取原先的自动任务。无需手动执行 Django 迁移。

### 复现在线升级包

本地复现需要 Python 3.14、Node.js 22.18.0、pnpm 10.33.0、GitHub CLI、上一版正式标签与依赖下载权限。在目标提交的仓库根目录使用空临时目录。

```bash
set -e
SOURCE_SHA="$(git rev-parse HEAD)"
VERSION="$(uv run --frozen python -c 'import tomllib; print(tomllib.load(open("pyproject.toml", "rb"))["project"]["version"])')"
OLD="$(uv run --frozen python -c 'import sys; from scripts.build_update_bundle import previous_version; print(previous_version(sys.argv[1]))' "$VERSION")"
PREVIOUS="$(mktemp -d)"
gh release view "v$OLD" --repo shiyi-work/fuwu --json tagName,isDraft,isPrerelease,assets > "$PREVIOUS/release.json"
gh release download "v$OLD" --repo shiyi-work/fuwu --pattern "fuwu-update-$OLD.tar.gz" --dir "$PREVIOUS"
uv run --frozen python scripts/build_update_bundle.py \
  --source-sha "$SOURCE_SHA" \
  --version "$VERSION" \
  --tag "v$VERSION" \
  --previous-release-dir "$PREVIOUS" \
  --output-dir dist/update
(cd dist/update && shasum -a 256 -c SHA256SUMS)
```

服务通过独立 transient worker 下载并校验 GitHub `SHA256SUMS`、更新包摘要及 `fuwu-update.json`，SQLite backup API 先创建一致性备份；依赖安装在新版本目录完成后，worker 原子切换 `current`，通过 `systemctl restart fuwu-server.service` 重启并检查 `/healthz` 中的版本。切换后的重启或健康检查失败会恢复旧 `current` 并再次验证；切换前失败保留旧版本。HTTP 进程不覆盖自身正在运行的源码。数据库结构迁移不由更新器自动猜测或回滚，版本若引入非兼容 schema 变化须另行制定迁移策略。

0.2.6 管理台每 2 秒查询一次任务。当只读查询遇到 HTTP 408、429、5xx、网络中断或超时，页面保留进度，按 1、2、4、8、10 秒间隔自动重试，连续失败时最多每 10 秒一次。成功读取后重置等待时间。401、403 和任务不存在等错误会停止自动重试。任务成功、失败或回滚后停止轮询并清理已保存的 ID，再单独刷新版本信息。

离开页面时取消计时器。在同一标签页返回系统更新页面时，优先恢复已保存的任务，无需等待最新版本接口返回。首次从 0.2.5 升级时，原先已加载的旧页面不会自动获得新逻辑。服务恢复后可刷新原标签页，按需重新登录并返回系统更新页面。如果浏览器无法保存任务 ID，请保持页面打开。升级提交超时且没有返回任务 ID 时，应先核对服务端状态，避免重复提交。

### 服务器本机修改或恢复密码

服务器操作员可在交互终端运行密码恢复脚本，无需旧密码或 SMTP。使用运行中服务的同一账号数据库，并填写要恢复的邮箱或用户名；省略 `--username` 时会交互询问：

```bash
bash scripts/reset_password.sh --database "$FUWU_DATABASE" --username admin
```

脚本会读取项目根目录的 `.env`。本地库已初始化且 `.env` 中已设置 `FUWU_DATABASE` 时，可直接执行 `bash scripts/reset_password.sh --username admin`，无需再传数据库路径。用同一份本地配置启动后端时，在现有启动命令的 `uv run` 后添加 `--env-file .env`，以确保服务和脚本使用同一个数据库。

也可直接运行 Python 命令，容器部署使用容器内的数据库路径：

```bash
uv run --frozen python -m fuwu_service.accounts reset-password --database "$FUWU_DATABASE" --username admin
docker compose exec api uv run --frozen --no-dev python -m fuwu_service.accounts reset-password --database /data/fuwu.sqlite3 --username admin
```

新密码需为 12 至 256 字符，终端会隐藏输入并要求输入两次。数据库优先使用 `--database`，也可由当前终端或 `.env` 中的 `FUWU_DATABASE` 明确指定；脚本拒绝缺失或未初始化的数据库、未知或停用账号、无隐藏输入能力的终端，不接受 `--password` 参数。两次密码不一致或按 Ctrl+C 取消时，原密码保持不变。直接执行 Python 模块时需自行传入 `--env-file .env` 给 `uv run`，或设置环境变量。

恢复在同一事务中更新密码哈希、撤销该账号全部会话与找回验证码、清除该账号的登录失败限流并写入 `host-cli` 安全事件；客户端级登录限流仍按原规则到期。不修改角色、项目范围或启用状态，也不会修改发行数据。服务无需重启，下次登录使用新密码。执行此命令的权限边界是主机数据库写权限，请在服务主机上通过已授权的运维账号执行。

### 邮箱登录与邮件验证码找回密码

账号用户名可填写邮箱地址。用户在登录页选择”忘记密码”后，请求一次性验证码并通过邮件修改密码；找回接口不会说明邮箱是否已登记。验证码 10 分钟过期，每个邮箱 60 秒冷却、每小时最多发送 3 次，最多允许 5 次错误尝试；成功使用后立即作废并撤销该账号的所有现有会话。默认开发密钥下验证码找回会失败，生产必须配置随机 `DJANGO_SECRET_KEY`。

**完整的 SMTP 配置和测试指南见 [SMTP 配置指南](SMTP_GUIDE.md)**。

要启用发信，给服务进程配置 SMTP 环境变量。`.env.example` 提供字段模板和常见服务商示例，Compose 会将以下值传入 API 容器：

```dotenv
EMAIL_HOST=smtp.example.com
EMAIL_PORT=587
EMAIL_HOST_USER=service@example.com
EMAIL_HOST_PASSWORD=由部署环境安全注入
EMAIL_TIMEOUT=10
EMAIL_USE_TLS=true
EMAIL_USE_SSL=false
DEFAULT_FROM_EMAIL=Fuwu <service@example.com>
```

不要将真实 SMTP 密码写入仓库、镜像或聊天。使用 STARTTLS 时设置 `EMAIL_USE_TLS=true`；使用隐式 SSL 时设置 `EMAIL_USE_SSL=true` 且关闭 TLS。修改 `.env` 后重建或重启 API 容器以加载配置。生产必须同时配置强随机、至少 32 字符的 `DJANGO_SECRET_KEY`，它用于验证码摘要保护；Compose 启动脚本会拒绝开发占位密钥或过短值，轮换已配置的密钥会使尚未使用的验证码失效。

找回密码 POST 接口只接受 HTTPS 或 loopback 请求。Compose 默认只将前端和 API 宿主端口绑定到 `127.0.0.1`，由宿主机 TLS 入口转发至前端 Nginx。配置外层 TLS 代理时，先确认 Nginx 实际看到的代理地址，再将精确地址或 CIDR 写入 `FUWU_TRUSTED_PROXY_CIDRS`。Nginx 只对这些来源读取精确的 `http` 或 `https` `X-Forwarded-Proto` 值；未列入的来源、逗号拼接值和其他输入均按内层 `$scheme` 处理。TLS 入口必须覆盖传入头，不能追加用户提供的值。默认 `FUWU_TRUST_X_FORWARDED_PROTO=0` 不信任协议头；只在完成入口 allowlist 与 Docker 网络隔离后显式设为 `1`，让后端识别前端 Nginx 已净化的 HTTPS 头。若 API 可被其他网络客户端直连，应先修复网络隔离。不要将不受信任的容器加入 API 所在网络。

已有管理员账号可由服务器操作员在本机把唯一活跃超级管理员的用户名改为其可访问的邮箱。该命令不要求知道旧管理员密码，但需能登录服务主机，并要求确认当前账号名和目标邮箱：

```bash
docker compose exec api uv run --frozen --no-dev python -m fuwu_service.accounts set-superadmin-email --database /data/fuwu.sqlite3
```

直接运行部署可将 `--database` 改为 `$FUWU_DATABASE`。命令只修改账号名，不重置密码；完成后管理员可在登录页请求验证码并自行设置新密码。新建实例应在首次 `bootstrap` 时直接使用可访问邮箱作为管理员用户名。

启动轻量 API 服务：

```bash
FUWU_HOST=127.0.0.1 FUWU_PORT=8088 uv run --frozen fuwu-server
```

也可通过 Django 开发服务器检查适配器：

```bash
uv run --frozen python manage.py check
uv run --frozen python manage.py runserver 127.0.0.1:8088 --noreload
```

同一时间同一端口只启动一个服务入口。直接运行时健康检查地址为 `http://127.0.0.1:8088/healthz`；Compose 容器内部健康检查仍使用 `8000`，宿主端口由 `.env` 中的 `FUWU_PORT` 控制，示例为 `8088`。

## 前端开发

使用仓库锁定的 Node.js 和 pnpm 版本：

```bash
cd frontend
pnpm install --frozen-lockfile
cp apps/web-antd/.env.example apps/web-antd/.env.local
pnpm dev:antd
```

开发服务默认监听 `http://127.0.0.1:5666`，将 `/api` 请求代理到 `http://127.0.0.1:8088` 并保留原路径。若需要调整端口或后端地址，在 `apps/web-antd/.env.local` 中设置 `VITE_PORT` 和 `VITE_FUWU_API_PROXY`，代理地址只填后端 origin，不附加 `/api`。开发服务仅监听本机回环地址；指定端口被占用时会报错。上述代理配置用于 Vite 开发服务，生产环境仍由反向代理配置 API 路由。

类型检查和生产构建命令为：

```bash
pnpm --filter @vben/web-antd typecheck
pnpm --filter @vben/web-antd build
```

管理台手动同步 GitHub Release 时，API 在进程内启动后台线程，沿用当前的对象存储实例，无需为发行同步安装 systemd。内存存储仅适用于单进程开发和测试，进程退出后制品丢失，生产环境应配置持久化对象存储。系统自更新仍使用前述宿主 systemd 服务。

同步状态及发布锁默认保存在安装根下的 `data/release-sync/`。可用绝对路径 `FUWU_RELEASE_SYNC_DIR` 覆盖，Compose 使用持久卷内的 `/data/release-sync`。运行账号需能创建目录及写入文件，目录权限设为 `0700`，文件权限设为 `0600`。同一实例的任务、发布服务和管理请求必须使用同一目录。仍按单实例 SQLite 部署。

`fuwu-server` 启动 5 分钟后首次检查 GitHub，之后以 5 分钟为间隔串行执行。它读取系统默认频道，逐项目按版本顺序发布新正式版。浏览器关闭后继续检查。单独运行 Django 视图时仅处理手动请求。

从 GitHub Release 远端 staging 大型 Docker 归档时，手工 `/api/release-storage/stage-remote` 浏览器请求默认超时 15 分钟，可用 `VITE_FUWU_STAGE_REMOTE_TIMEOUT_MS` 调整；Nginx 上游超时应大于浏览器超时。手动同步的 `/api/release-storage/sync-latest` 立即返回 `202` 与任务 ID，管理页通过受权限保护的 `GET /api/release-storage/sync-jobs/{jobId}` 轮询状态，刷新页面会恢复任务。手工 `stage-remote` 完成后仍须单独提交 `/api/release-storage/publish`；手工 staging 在不确定的网络中断后仍保留既有 staging 引用，不能重复引用下载。明确失败会清理未完成的 staging。

## Docker Compose

```bash
cp .env.example .env
chmod 600 .env
```

修改 `.env` 中的 Django 密钥、数据库示例密码、端口和 S3 目标。不要提交 `.env`。然后启动：

```bash
docker compose --env-file .env up --build -d
docker compose ps
```

首次启动后初始化管理员：

```bash
docker compose exec api uv run --frozen --no-dev python -m fuwu_service.accounts bootstrap --database /data/fuwu.sqlite3
```

默认前端端口为 `3331`，API 宿主端口为 `8088`，容器内部端口为 `8000`，数据存于 Compose 命名卷。默认两个端口只绑定回环地址。API 容器同时挂载受保护的 secrets 目录，只读。对外提供服务时，应使用 HTTPS 反向代理并将管理 API 限制在可信网络内。

前端 Nginx 除 `/api/` 外还会将 `/releases/` 原路径代理给 API，并关闭下载代理缓冲。必须从最终公开 HTTPS 域名检查 `/releases/{key}` 与 `/api/downloads/{project}/{version}/{filename}` 的状态、`Content-Type`、`Content-Length`、`Cache-Control` 和 `X-Fuwu-SHA256`；未知发行路径应返回 404，不能回退到管理页面 HTML。

### GitHub 账号授权应该在系统设置里完成

系统设置中的全局“GitHub 账号授权”接受 Personal Access Token。服务会通过 GitHub API 校验账号身份；远端 staging 时再按项目登记的仓库读取 Release。令牌只写入 `fuwu.config.json` 指定的 secrets 文件（默认 `secrets/github_accounts.json`）；该文件及父目录必须分别为 `0600` 和 `0700`，并加入部署主机的秘密管理或持久化卷。也可以使用 `FUWU_GITHUB_CREDENTIALS_FILE` 指向容器外挂载的 secrets 文件。令牌不会进入 SQLite、审计日志、API 响应或前端构建产物。

只有拥有 `settings.manage` 的账号可以查看全局授权；提交或撤销令牌还必须使用 HTTPS，本机回环连接仅适合初始化。远端 Release staging 需要 `release.storage.publish`，按请求项目绑定仓库读取公开或私有 Release，并继续校验远端 `SHA256SUMS` 与 manifest。授权接口为 `GET/POST/DELETE /api/settings/github-authorization`；令牌不得放入项目请求、发布请求或日志。

Compose 启动 MySQL 和 Redis 作为可选部署服务；当前发行、账号、设置与审计仓库仍使用 SQLite。Django migration 仅管理 Django 自有模型，不会迁移发行领域数据。接入其他数据库前必须实现对应仓库适配器、迁移、备份与历史数据读回测试。

## 指定公开仓库匿名读取

全局 GitHub 授权有效，但某个公开仓库的组织策略拒绝该令牌时，可在 Fuwu 服务端的环境文件中仅列入已确认公开的仓库。多个仓库用英文逗号分隔。

```dotenv
FUWU_PUBLIC_GITHUB_REPOSITORIES=example-org/demo,example-org/another
```

- 默认为空。按项目登记的 `owner/repo` 完整匹配，忽略大小写和两端空白。不能使用组织前缀、网址或通配符。未命中时沿用原有授权。
- 这项设置影响 README、正式 Release 发现、清单与制品下载、手动和定时同步。不会更改项目访问权限、全局凭据、GitHub 授权检查或 Fuwu 自身在线更新。
- 修改后重启 Fuwu 服务，使用 Compose 时重建 API 容器。用项目说明和最新正式版本接口核对目标仓库，再核对另一个使用全局授权的项目。
- 匿名读取受 GitHub 公共请求额度限制。若仓库转为私有或无法匿名读取，系统按原接口返回错误，不自动改用其他身份。需要恢复时移除该项并重启，确认全局令牌有对应仓库的读取权限。

## S3 兼容存储

通过 `.env` 设置 `FUWU_STORAGE=s3`，并填写 `FUWU_S3_BUCKET`、`FUWU_S3_REGION`、`FUWU_S3_ENDPOINT` 和 `FUWU_S3_PREFIX`。示例环境文件使用占位值，不绑定实际存储目标。

从旧版升级到 `0.2.2` 前，请同时核对环境变量和系统设置中的托管配置。区域以 `cn-` 开头（忽略大小写和首尾空白）或 Endpoint 指向 AWS 中国区时，S3 驱动会在发出请求前拒绝加载，可能导致服务无法启动。允许列表不能放行该配置。若当前目标属于中国区，请先在旧环境中备份、迁移并校验已有发行文件、清单和版本指针，切换至受支持的目标后再升级。已使用托管配置的实例不能只修改环境变量。

服务端凭据来源可以是系统设置页、环境变量、受保护凭据文件或云平台 IAM role。通过系统设置保存凭据要求 HTTPS 或 localhost 页面及超级管理员权限；进程必须以 root 身份运行，凭据写入 root 所有且权限为 `0600` 的文件，父目录权限为 `0700`。凭据不写入数据库、API 响应、任务状态、日志或前端构建产物。自定义 S3 Endpoint 必须在服务端允许列表中配置，避免服务被用作任意地址代理。

对象上传使用 AWS SigV4。发布时会校验服务端写入权限并执行对象 HEAD 与摘要回读。更新器和下载客户端始终匿名 HTTPS GET，不使用服务端写凭据。配置写入权限与确认匿名下载可用是独立验收项。

## 数据备份与恢复

当前业务数据使用 SQLite。替换镜像前先备份数据库文件和所在目录；需要一致性备份时使用 SQLite backup API，或暂停写入后复制主数据库及 WAL 文件。对象存储发行对象不可变，回滚只改变 `latest.json` 指针，不删除历史发行。

如果发布补偿返回 `pointer_reconciliation_required`，应先核对本地渠道指针、发行审计记录与对象存储的 `latest.json`，完成一致性检查后再恢复发布。

### 已有发行历史的仓库迁移

以下是支持 `preserve_history` 的版本获准上线后的操作计划。v0.3.6 只支持空历史迁移。程序升级和项目来源切换分开审批，升级本身只增建空表 `release_source_bindings`，不会给历史记录自动放行。

1. 确认新仓库的所有权、可见性和读取方式。只读核验目标清单中的仓库、版本、标签、修订、附件及摘要。先确认每个渠道的最高已发布版本与当前指针，记录项目状态、旧仓库和清单摘要。保留可回退的旧程序。
2. 在维护窗口阻止并发发布、同步、部署与回滚，协调全部写入实例。可先停用该项目并等待在途任务结束。停用会影响匿名下载，须提前安排中断。定时轮询默认每五分钟运行，不能靠抢在下一轮之前完成来隔离变更。备份 SQLite、发布索引及配置，保留对象存储的各渠道指针原文与版本标识。用隔离副本执行完整性检查、外键检查及恢复试读。
3. 先在隔离副本完成演练。生产正式切换时仅调用一次[受保护的迁移接口](API.md)，显式指定原仓库、目标仓库和 `preserve_history`。核对返回项目、审计及每个历史版本的仓库、制品键和指针。若请求超时，先查当前绑定与审计，再决定是否重试。严禁直接改表、重写旧清单或重传附件。
4. 恢复轮询前，在隔离环境核验旧版清单、下载 GET/HEAD、摘要、部署模拟和版本回滚。对固定了仓库来源的安装客户端，分别验证迁移后和指针回滚后的清单。服务端能下载旧版并不保证客户端接受其原始来源。若不兼容，暂缓切换并保留客户端的来源校验。
5. 恢复项目启用状态可能触发下一轮自动同步，须单独确认。获准恢复后核对线上旧版下载与新来源校验，监控首次轮询结果。

**失败与回退**

- 预检失败、快照变化或审计写入失败时，确认原来源、原指针、对象及历史绑定未变。排除原因再试。状态不明确时维持维护窗口。
- 切换后尚无新发布时，可通过同一接口交换新旧仓库并再次保留历史。确认所有版本均与原仓库兼容后，才可回退程序。若需恢复快照，应确认快照后无须保留的其他写入，停写后以单独副本验证，再按恢复流程整体切换，保留现状副本和审计。
- 已有多来源版本时，保留支持历史绑定的程序。反向迁移只能更改未来来源。需要恢复服务版本时，通过标准回滚流程单独变更渠道指针。禁止单独降级程序或用旧库覆盖后续发布。若必须整体恢复，先协调数据库、对象版本、渠道指针和新增业务数据，另行审批。

## 验证

```bash
uv run --frozen python manage.py check
uv run --frozen python manage.py makemigrations --check --dry-run
uv run --frozen python manage.py migrate --plan
uv run --frozen --extra dev pytest
```

运行 `python3 scripts/check_deployment.py` 可在不发布宿主端口的临时 Docker 网络中检查随附 Nginx 配置、下载路由头部、HEAD/GET 行为以及可信代理 scheme 处理；该脚本使用 mock API 和临时 TLS 证书，不连接生产系统。构建 API 镜像后，加 `--api-image fuwu-api:0.1.0-acceptance` 会再用真实 API 和全新临时 SQLite 验证：HTTP 和伪造协议头被拒绝，可信 HTTPS 链路可以调用找回接口。测试使用未登记邮箱，不发送邮件。脚本也会在本次临时 API 中发布合成制品，通过 Nginx 的 `/api/downloads/` 和 `/releases/` 入口分别验证 GET 下载内容、摘要和 HEAD 响应头。

该隔离链路测试不能代替真实入口、SMTP、S3、生产数据库备份或匿名客户端下载验收，后者必须分别保存证据。Docker 构建上下文排除了 `.env`、`secrets/`、`data/`、staging、数据库、备份和生成归档，不应把运行配置打入镜像。
