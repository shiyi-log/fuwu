# fuwu 通用发行管理服务

fuwu 为多个软件项目提供发行记录、制品校验、稳定版与测试版渠道指针、回滚、权限控制和审计。项目之间按独立仓库标识和授权范围隔离。

接入已有项目时，参阅[将项目的 GitHub Release 发布到 Fuwu](docs/PROJECT_INTEGRATION.md)。示例涵盖生成发行清单、CI 登录、异步同步、按标签发布以及安装器匿名下载和校验。

在[「AWS 账号」](docs/AWS_ACCOUNTS.md)管理多个账号、验证身份并按区域查看或创建 Lightsail 实例。从实例列表导入部署目标后，即可选择发行版本和制品，通过 SSH 部署到服务器。

在「服务器部署」中使用[一键安装与主机复用](docs/INSTALL_ADAPTERS.md)。先找同账号、同区域中没有安装当前项目的受管主机。无合适主机时，确认套餐和费用后再创建。每台机器每个项目只能初装一次。

已经手工部署到其他服务器的项目，可在「服务器部署 → 项目部署登记」补录。也可调用 [手工补登记 API](docs/API.md#手工补登记) 写入和查询。仅保存事实记录，不会执行部署。

## 技术栈

- 后端：Python 3.14、uv、轻量 HTTP 服务及 Django API 适配器。
- 前端：Vben Admin 5.7.0、Vue 3、Ant Design Vue。
- 前端运行环境：Node.js 22.18.0、pnpm 10.33.0。
- 数据仓库：初始实现使用 SQLite；仓库接口可替换。Compose 中的 MySQL、Redis 服务不代表应用已接入这两种数据仓库。
- 制品存储：S3 兼容接口与 AWS SigV4；安装器和更新器通过匿名 HTTPS 读取。

## 项目说明来源

项目注册时保存 GitHub `owner/repository` 作为代码来源。管理台的“项目说明”页面通过 `GET /api/projects/{id}/documentation` 直接读取该仓库根目录的 `README.md`，所以项目的安装方法、构建入口和使用说明只需在原项目 GitHub README 中维护。公开仓库不需要 PAT；私有仓库可使用 Fuwu 系统设置中受保护的全局 GitHub 授权。读取失败会显示固定错误，不会用 Fuwu 数据库中旧的说明字段伪装成最新内容。

若公开仓库不接受全局令牌，可在服务端设置 `FUWU_PUBLIC_GITHUB_REPOSITORIES=example-org/demo` 并重启。只对完整匹配的仓库匿名读取 README、发行清单和制品。其他项目沿用全局授权，详见[公开仓库配置](docs/DEPLOYMENT.md#指定公开仓库匿名读取)。

## 本地启动

需要 Python 3.14 和 uv。在仓库根目录运行：

```bash
uv sync --frozen
mkdir -p data/staging
chmod 700 data/staging
export FUWU_DATABASE="$PWD/data/fuwu.sqlite3"
export FUWU_STAGING_DIR="$PWD/data/staging"
uv run --frozen python -m fuwu_service.accounts bootstrap --database "$FUWU_DATABASE"
FUWU_HOST=127.0.0.1 FUWU_PORT=8088 uv run --frozen fuwu-server
```

管理员初始化为交互式流程，只需对新数据库执行一次。仓库根目录的 `fuwu.config.json` 内置首个超级管理员的非敏感配置；如需按该配置初始化，可将密码放在配置指定的环境变量中，再执行：

```bash
export FUWU_SUPERADMIN_PASSWORD='请在部署环境中设置的强密码'
uv run --frozen python -m fuwu_service.accounts bootstrap-config --database "$FUWU_DATABASE"
```

明文密码不会写入配置文件、数据库、日志或 API 响应；也可以继续使用上面的交互式 `bootstrap` 命令。健康检查地址为 `http://127.0.0.1:8088/healthz`。本地默认使用 SQLite 和内存对象存储。

超级管理员登录后可在“账号管理”中注册成员、配置角色/权限和项目范围、停用账号及重置成员密码；成员可在个人资料中使用当前密码修改自己的密码。密码、角色、权限、项目范围和停用状态变更会撤销受影响账号的现有会话。

登录账号可使用邮箱作为用户名；登录页提供邮件验证码找回密码。启用该功能前需在部署环境配置 SMTP，详见 [SMTP 配置指南](docs/SMTP_GUIDE.md)。现有管理员首次绑定邮箱可通过服务器本机 `set-superadmin-email` 命令完成，见[部署说明](docs/DEPLOYMENT.md)。

忘记密码且尚未配置邮件时，服务器操作员可执行 `bash scripts/reset_password.sh --database "$FUWU_DATABASE" --username admin`，在终端隐藏输入两次新密码。脚本会读取项目根目录的 `.env`；其中已配置 `FUWU_DATABASE` 时，可简化为 `bash scripts/reset_password.sh --username admin`。成功后撤销目标账号的全部会话和找回验证码；具体容器命令见[部署说明](docs/DEPLOYMENT.md)。

前端在另一终端启动：

```bash
cd frontend
pnpm install --frozen-lockfile
cp apps/web-antd/.env.example apps/web-antd/.env.local
pnpm dev:antd
```

开发前端默认监听 `http://127.0.0.1:5666`，并将 `/api` 请求转发至 `http://127.0.0.1:8088`，保留原请求路径。可在 `frontend/apps/web-antd/.env.local` 中用 `VITE_PORT` 调整前端端口、用 `VITE_FUWU_API_PROXY` 设置后端 origin（不附加 `/api`）。端口被占用时启动会报错，避免自动切换到其他端口。

## Docker Compose

```bash
cp .env.example .env
chmod 600 .env
```

编辑 `.env` 中的部署配置和示例密码，然后启动：

```bash
docker compose --env-file .env up --build -d
docker compose ps
docker compose exec api uv run --frozen --no-dev python -m fuwu_service.accounts bootstrap --database /data/fuwu.sqlite3
```

默认管理界面端口为 `3331`，API 宿主端口为 `8088`（容器内部仍为 `8000`）。首次启动后通过交互命令创建管理员。对外部署应使用 HTTPS 反向代理，并限制 API 端口的网络访问。

Compose 可启动 MySQL 与 Redis 服务，但当前业务数据仍保存在 SQLite。切换数据库前，需要实现对应 repository adapter、迁移和读回验证。

## 存储凭据

系统设置允许超级管理员通过安全连接保存对象存储凭据。凭据保存在服务端 root 所有、权限为 `0600` 的独立文件中；Bucket、区域、Endpoint 和前缀等非敏感配置保存在数据库。API 仅返回配置状态和受限权限用户可见的 Access Key 脱敏提示，不返回 Secret Access Key 或 Session Token。环境变量或云平台 IAM role 也可提供服务端凭据。客户端发行下载始终使用匿名 HTTPS。

系统设置支持全局 GitHub Personal Access Token。服务端只接受安全连接中的令牌，调用 GitHub `/user` 校验账号后，将令牌写入 `fuwu.config.json` 指定的 `0600` secrets 文件（可用 `FUWU_GITHUB_CREDENTIALS_FILE` 覆盖路径）；令牌不写入 SQLite、响应或日志。远端 Release staging 会按项目登记的仓库使用该全局授权读取私有 Release，并校验远端 `SHA256SUMS` 后再进入普通发布流程。

## 部署发行到服务器

1. 进入「AWS 账号」→「查看 Lightsail 实例」，选择账号和区域。可点击「创建服务器」并核对月费，也可在「全部云实例」中选择已有 Linux 主机。**创建后 AWS 持续计费，移除部署目标不会删除实例或停止计费。**
2. 点击「导入部署目标」。新机沿用创建时的项目、渠道和专用 SSH 凭证。已有主机需选择服务端预置的 [SSH 配置](docs/fixtures/deploy-profiles.example.json)。点击「导入并选择版本」，验证登录成功后进入「服务器部署」。
3. 选择已发布版本和单个制品，核对服务器、文件大小与 SHA-256 后确认部署。在「部署记录」查看进度和结果。也可从项目的「发行版本」带入版本，选择已登记且可登录的服务器。部署不改变发行渠道指针。

Fuwu 创建的服务器会自动安装接收器和默认项目脚本。默认脚本校验制品并切换版本目录，运行应用还需按项目说明安装和检查服务。已有主机需提前安装接收器和项目脚本。普通 Linux 主机也可直接使用[静态目标清单](docs/fixtures/deploy-targets.example.json)，详见[服务器部署指南](docs/SSH_DEPLOYMENT.md)。

## 文档

- [项目台账](PROJECT_LEDGER.md)
- [API 接口文档](docs/API.md)
- [SMTP 配置指南](docs/SMTP_GUIDE.md) - 邮箱验证码找回密码配置
- [Heyue 匿名安装与源码归档说明](docs/HEYUE_BUILD_INSTRUCTIONS.md)
- [启动与部署说明](docs/DEPLOYMENT.md)
- [发行一致性说明](docs/PUBLISH_CONSISTENCY.md)
- [版本记录](docs/VERSION_HISTORY.md)

CI 检查 Markdown 结构、产品版本一致性、Python 与 Django、后端测试，以及 Vben 前端组件/单元测试、类型检查和生产构建。真实对象存储权限、生产部署和外部客户端验收需分别记录，不能由本地测试或镜像健康检查替代。

正式源码归档不包含预构建的前端 `dist`；从源码部署时运行上述前端生产构建，或使用 Dockerfile 的构建阶段生成。部署应使用与已验证提交一致的前端产物。
