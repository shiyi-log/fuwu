# API 接口文档

本文介绍 Fuwu 的项目管理、发行发布和匿名下载 HTTP 接口。管理接口的请求和响应使用 UTF-8 JSON。服务默认由轻量 HTTP 入口提供，也可通过 Django 适配器运行。

## 其他项目接入 Fuwu

以 GitHub 仓库 `example-org/my-app` 和 Fuwu 项目 ID `my-app` 为例。以下示例使用 Bash、`curl`、`jq`、`git` 和 `shasum`。请替换为实际的 HTTPS 部署地址、项目 ID 和仓库。

```bash
set -euo pipefail
FUWU_BASE='https://fuwu.example.com'
FUWU_PROJECT='my-app'
FUWU_REPOSITORY='example-org/my-app'
DOWNLOAD_BASE="$FUWU_BASE/api/downloads/$FUWU_PROJECT"
```

请先在 Fuwu 登记并启用项目，绑定对应的 GitHub 仓库，并配置对象存储。给项目 CI 分配一个仅授权目标项目的发行管理员（`release-manager`）账号。私有仓库的读取凭据由 Fuwu 管理员在系统设置中配置 GitHub PAT。

### CI 认证

将 `FUWU_USERNAME` 和 `FUWU_PASSWORD` 作为 CI 保密环境变量注入。登录接口返回 `data.accessToken` 和 `data.expiresAt`，账号会话有效期为 48 小时。发布请求使用 `Authorization: Bearer <accessToken>`，需要 `release.storage.publish` 和目标项目权限。安装器的查版本和下载请求可以匿名发送。

```bash
: "${FUWU_USERNAME:?请设置 FUWU_USERNAME}" "${FUWU_PASSWORD:?请设置 FUWU_PASSWORD}"
FUWU_ACCESS_TOKEN=$(
  jq -nc '{username: env.FUWU_USERNAME, password: env.FUWU_PASSWORD}' |
    curl -fsS --proto '=https' -H 'Content-Type: application/json' \
      --data-binary @- "$FUWU_BASE/api/auth/login" |
    jq -er 'select(.code == 0) | .data.accessToken | strings | select(length > 0)'
)
```

### 发布稳定版

假设当前目录已有构建产物 `my-app-1.2.3.tar.gz`，且本地已有指向构建提交的标签 `v1.2.3`。从实际制品生成校验文件和 v1 清单。`assets` 可以包含 `python` 或 `docker` 制品，文件名须与上传到 GitHub Release 的资产名一致。

```bash
VERSION='1.2.3'
TAG="v$VERSION"
ARCHIVE="my-app-$VERSION.tar.gz"
REVISION=$(git rev-parse "$TAG^{commit}")
SIZE=$(wc -c < "$ARCHIVE" | tr -d '[:space:]')
shasum -a 256 "$ARCHIVE" > SHA256SUMS
SHA256=$(awk 'NR == 1 {print $1}' SHA256SUMS)

jq -n --arg repository "$FUWU_REPOSITORY" --arg version "$VERSION" \
  --arg tag "$TAG" --arg revision "$REVISION" --arg archive "$ARCHIVE" \
  --argjson size "$SIZE" --arg sha256 "$SHA256" '{
    schemaVersion: 1, repository: $repository, version: $version,
    tag: $tag, revision: $revision, releaseId: ($repository + "@" + $tag),
    draft: false, prerelease: false,
    assets: {python: [{path: $archive, size: $size, sha256: $sha256}]}
  }' > manifest.json
```

将安装包、`manifest.json` 和 `SHA256SUMS` 一起上传为 GitHub Release 的资产，确认 Release 已正式发布，再调用 Fuwu 同步。Fuwu 从绑定仓库选择最新正式 Release，校验文件并发布到 `stable`。CI 需要指定标签时，使用[远端暂存接口](#远端-release-staging)传入标签，随后调用 `/api/release-storage/publish`。

```bash
printf 'Authorization: Bearer %s\n' "$FUWU_ACCESS_TOKEN" |
  curl --fail-with-body -sS --proto '=https' --header @- \
    -H 'Content-Type: application/json' \
    --data-binary "$(jq -nc --arg project "$FUWU_PROJECT" '{project: $project, channel: "stable"}')" \
    "$FUWU_BASE/api/release-storage/sync-latest"
```

| HTTP 状态 | 响应字段 | 含义 |
| --- | --- | --- |
| `201` | `status: published` | 已发布并更新稳定版指针 |
| `200` | `status: already_published` | 同一发行已经存在，指针维持原值 |
| `200` | `status: current_newer` | 现有稳定版更新，指针维持原值 |
| `409` | `code: release_conflict` | 相同版本对应不同发行内容 |

`401 unauthorized` 时重新登录获取会话。`403 forbidden` 时核对账号的发布权限和项目范围。CI 可读取下方的 `stable/latest.json` 确认安装器实际会获得的版本。

### 匿名查询版本

`latest.json` 返回当前稳定版指针和 `manifestSha256`。`versions.json` 返回已发布的稳定版列表，按数字版本降序排列。检查当前稳定版时使用指针，历史版本列表用于选择指定版本。

```bash
LATEST=$(curl -fsS --proto '=https' "$DOWNLOAD_BASE/stable/latest.json")
jq '{version, manifestSha256}' <<< "$LATEST"

VERSIONS=$(curl -fsS --proto '=https' "$DOWNLOAD_BASE/versions.json")
jq -r '.versions[].version' <<< "$VERSIONS"
```

### 下载并校验安装包

下载最新稳定版时使用当前指针。

```bash
RELEASE="$LATEST"
```

下载指定版本时，从版本列表选择对应条目。

```bash
RELEASE=$(jq -ce --arg version '1.2.3' '.versions[] | select(.version == $version)' <<< "$VERSIONS")
```

从所选条目读取版本和清单摘要，再下载该版本的清单和安装包。示例按前面的命名规则选择 Python 安装包。Docker 项目可按自己的文件名从 `assets.docker` 选择对应制品。

```bash
(
  VERSION=$(jq -er '.version | select(test("^[0-9]+\\.[0-9]+\\.[0-9]+$"))' <<< "$RELEASE")
  MANIFEST_SHA256=$(jq -er '.manifestSha256 | select(test("^[0-9a-f]{64}$"))' <<< "$RELEASE")
  ARCHIVE="my-app-$VERSION.tar.gz"
  WORK_DIR=$(mktemp -d .fuwu-download.XXXXXX)
  trap 'rm -rf -- "$WORK_DIR"' EXIT

  curl -fsS --proto '=https' -o "$WORK_DIR/manifest.json" "$DOWNLOAD_BASE/$VERSION/manifest.json"
  printf '%s  %s\n' "$MANIFEST_SHA256" "$WORK_DIR/manifest.json" | shasum -a 256 -c -

  ARCHIVE_SHA256=$(jq -er --arg project "$FUWU_PROJECT" --arg version "$VERSION" --arg archive "$ARCHIVE" '
    select(.schemaVersion == 1 and .project == $project and .version == $version)
    | .assets.python
    | if type == "array" then .[] else . end
    | select(.name == $archive)
    | .sha256 | select(test("^[0-9a-f]{64}$"))
  ' "$WORK_DIR/manifest.json")
  curl -fsS --proto '=https' -o "$WORK_DIR/$ARCHIVE" "$DOWNLOAD_BASE/$VERSION/$ARCHIVE"
  printf '%s  %s\n' "$ARCHIVE_SHA256" "$WORK_DIR/$ARCHIVE" | shasum -a 256 -c -
  mv -- "$WORK_DIR/$ARCHIVE" "./$ARCHIVE"
)
```

校验通过后，当前目录中的安装包可交给本项目的安装流程。需要单独取回校验清单时，可请求 `GET /api/downloads/{project}/{version}/SHA256SUMS`。

## 通用约定

- 除健康检查、登录和邮件验证码找回密码接口外，管理接口需要 `Authorization: Bearer <会话>`。
- JSON 请求体必须为对象，最大 65,536 字节。响应设置 `Cache-Control: no-store`。
- `requestId` 依次取 `Idempotency-Key`、`X-Request-ID`、请求体 `requestId`；未提供时由服务生成。对象存储设置、GitHub 授权及检查、远端 staging、自动同步接口始终由服务生成 request ID，避免凭据或调用方提供的重复标识进入敏感操作的审计和幂等范围。
- request ID 长度为 1 至 128 个 ASCII 字母、数字、点、下划线或连字符，且首字符为字母或数字；不符合格式时服务会生成新值。
- 集合接口一般返回 `{"items":[...]}`。登录接口返回 `{"code":0,"data":...}`；其他成功接口返回 JSON 对象。
- 错误响应使用固定错误码和消息，不回显密码、令牌、存储密钥、未知字段值或本机路径。

```json
{"code":"forbidden","message":"permission denied","request_id":"req-example"}
```

## 权限与项目范围

权限由服务端会话决定，不接受客户端声明的角色或权限。项目范围也由服务端账号记录控制；全项目范围仅授予超级管理员。请求越权访问的项目时返回 `403 forbidden`。

| 权限 | 操作 |
| --- | --- |
| `release.storage.read` | 查询发行、存储状态和发行审计 |
| `release.storage.publish` | 发布受保护的 staging/job 作业 |
| `release.storage.rollback` | 回滚渠道指针；同时要求超级管理员和二次确认 |
| `projects.manage` | 登记和更新项目元数据 |
| `users.manage` | 管理账号和密码 |
| `logs.read` | 查询结构化操作日志 |
| `settings.manage` | 更新服务设置；管理对象存储凭据还要求超级管理员 |
| `fuwu.update.manage` | 检查 Fuwu 自身的最新稳定版本 |

渠道固定为 `stable` 与 `beta`。内置角色为 `superadmin`、`release-manager` 与 `viewer`，最终权限由服务端计算。

## 接口目录

未标记为公开的接口均要求有效 Bearer 会话。

| 方法 | 路径 | 访问要求 | 成功状态 |
| --- | --- | --- | --- |
| `GET` | `/healthz` | 公开 | 200 |
| `POST` | `/api/auth/login` | 公开；有效账号密码 | 200 |
| `POST` | `/api/auth/password-reset/code` | 公开；登记邮箱 | 200；无论邮箱是否存在都返回相同响应 |
| `POST` | `/api/auth/password-reset` | 公开；有效邮箱验证码 | 200 |
| `POST` | `/api/auth/logout` | 已登录 | 200 |
| `GET` | `/api/auth/codes` | 已登录 | 200 |
| `POST` | `/api/auth/password` | 当前账号密码 | 200 |
| `GET` | `/api/user/info` | 已登录 | 200 |
| `GET` | `/api/roles` | 已登录 | 200 |
| `GET`、`POST` | `/api/users` | 查询与变更需 `users.manage` | 200、201 |
| `PATCH` | `/api/users/{id}` | `users.manage` | 200 |
| `POST` | `/api/users/{id}/password` | `users.manage` | 200 |
| `GET`、`POST` | `/api/projects` | 已登录查询；创建需 `projects.manage` 和全项目范围 | 200、201 |
| `GET` | `/api/projects/{id}` | 项目范围 | 200 |
| `PATCH` | `/api/projects/{id}` | `projects.manage` 和项目范围 | 200 |
| `GET`、`POST`、`DELETE` | `/api/settings/github-authorization` | `settings.manage`；写入需安全连接 | 200 |
| `POST` | `/api/settings/github-authorization/check` | `settings.manage`；需安全连接 | 200 |
| `GET` | `/api/releases` | `release.storage.read` 和项目范围 | 200 |
| `GET` | `/api/downloads/{project}/{channel}/latest.json` | 公开；仅已发布 stable 指针 | 200；未发布或校验失败为 404/502 |
| `GET` | `/api/downloads/{project}/versions.json` | 公开；仅列出已发布的 stable 版本 | 200；项目不存在或未启用为 404 |
| `GET` | `/api/downloads/{project}/{version}/{filename}` | 公开；仅已发布 stable 制品 | 200；对象不存在为 404 |
| `GET`、`HEAD` | `/api/downloads/heyue/bootstrap/install.sh` | 公开；固定 Heyue 匿名安装引导 | 200；资产不可用为 503 |
| `GET`、`HEAD` | `/api/downloads/heyue/bootstrap.py` | 公开；固定 Heyue Python 安装引导 | 200；资产不可用为 503 |
| `GET` | `/releases/{storage-key}` | 公开；Heyue 对象存储兼容入口，仅已发布 stable 对象 | 200；未知键、遍历或未发布对象为 404 |
| `GET` | `/api/release-storage/status` | `release.storage.read` 和项目范围 | 200 |
| `GET` | `/api/release-storage/latest?project={id}` | `release.storage.read` 和项目范围；按项目绑定仓库读取 GitHub | 200；没有正式 Release 为 404 |
| `POST` | `/api/release-storage/publish` | `release.storage.publish` 和项目范围 | 201；幂等重放为 200 |
| `POST` | `/api/release-storage/sync-latest` | `release.storage.publish` 和项目范围；自动同步最新正式版 | 201 发布；200 已同步或跳过降级 |
| `POST` | `/api/release-storage/stage-remote` | `release.storage.publish` | 201；按项目授权下载 GitHub Release 资产到受保护 staging job |
| `POST` | `/api/release-storage/rollback` | `release.storage.rollback`、项目范围和超级管理员 | 200 |
| `GET` | `/api/release-storage/audit` | `release.storage.read` 和项目范围 | 200 |
| `GET` | `/api/logs` | `logs.read` 和项目范围 | 200 |
| `GET` | `/api/settings` | 已登录 | 200 |
| `PATCH` | `/api/settings` | `settings.manage` | 200 |
| `PATCH` | `/api/settings/storage` | `settings.manage`、超级管理员及安全连接 | 200 |
| `GET` | `/api/system-update` | `fuwu.update.manage` | 200；上游不可用或元数据无效为 502 |
| `POST` | `/api/system-update` | `fuwu.update.manage`、HTTPS | 202 排队；已在执行、版本过期或非升级为 409；未完成宿主 bootstrap 为 503 |
| `GET` | `/api/system-update/jobs/{jobId}` | `fuwu.update.manage` | 200；任务不存在为 404 |

## 登录与账号

首次管理员必须在服务所在机器通过 `bootstrap-config`（从环境变量读取密码）或交互命令创建，详见[部署说明](DEPLOYMENT.md)。根目录配置文件只提供非敏感用户名和密码环境变量名；服务不提供默认密码。登录成功响应包含 `accessToken`、`expiresAt` 和公开用户资料。账号会话自登录起有效 48 小时，服务仅持久化会话摘要。密码以 PBKDF2 哈希保存。

用户名可以是小写邮箱地址，也为兼容既有账号继续接受小写的 3 至 64 位字母、数字、点、下划线或连字符（首位必须为字母或数字）。新建账号建议直接使用可收信邮箱作为用户名；忘记密码功能只对该邮箱账号适用。密码长度为 12 至 256 个字符且不能全为空白。未知账号、错误密码、停用账号和登录限速统一返回 `401 unauthorized`。

`POST /api/auth/password-reset/code` 接受 `{ "email": "user@example.com" }`。服务为登记且启用的邮箱发送 10 分钟有效的一次性验证码；不论邮箱是否存在，响应和 HTTP 状态均相同，避免枚举账号。每个邮箱有 60 秒冷却和每小时 3 次发送上限；未知或停用邮箱不会创建限速记录。SMTP 未配置或发送失败时接口仍不泄露账户存在性；运维需通过部署配置确认邮件服务可用。验证码只保存以 `DJANGO_SECRET_KEY` 保护的 HMAC 摘要，不写入操作日志。

`POST /api/auth/password-reset` 接受 `{ "email": "user@example.com", "code": "123456", "newPassword": "..." }`。只有未过期、未使用且未超过 5 次错误尝试的验证码可修改密码；成功后验证码作废并撤销该账号全部会话。新密码沿用 12 至 256 字符限制。请求体、邮件内容、验证码和新密码不会进入操作日志。两个密码找回接口仅允许直接 HTTPS、无代理头的 loopback 初始化请求，或显式配置可信代理并收到单一 `X-Forwarded-Proto: https` 的请求。带代理头的 loopback 连接不能绕过安全检查；逗号列表、重复协议头、不可信代理和普通 HTTP 请求返回 `400 secure_transport_required`。相同规则适用于对象存储凭据和 GitHub 授权写接口。生产必须设置随机 `DJANGO_SECRET_KEY`；开发默认密钥下找回功能拒绝运行。

更改用户名、角色、直接权限、项目范围、启用状态或密码会撤销该账号现有会话。显示名称变更不会撤销会话。密码修改后需要重新登录。账号对象不包含密码哈希和会话数据；停用账号通过 `PATCH /api/users/{id}` 并设置 `active=false` 完成。

## 项目

`GET /api/projects` 返回当前账号可访问的项目。项目对象包括 `id`、`name`、`repository`、`description`、`public_api`、`build_instructions`、`active` 和 `created_at`。项目说明页面使用绑定仓库的原始 README；`public_api` 和 `build_instructions` 字段仍保留用于兼容既有项目记录和设置接口，不再作为 Heyue 安装说明的唯一来源。

创建项目示例：

```json
{
  "id":"demo-service",
  "name":"示例服务",
  "repository":"example-org/demo-service",
  "description":"通用项目登记示例"
}
```

`id`、`name` 和 `repository` 必填。`id` 为 1 至 63 位小写 slug，允许点、下划线和连字符，不允许路径遍历。名称去除首尾空白后为 1 至 120 个字符；说明、公共 API 和构建方式文本最长各 12,000 个字符。`repository` 接受 `owner/repo` 或不含凭据、查询参数、片段的 GitHub HTTPS 地址。

`PATCH /api/projects/{id}` 可更新非空的 `name`、`description`、`public_api`、`build_instructions` 和布尔 `active`。仓库绑定创建后不可修改，已有发行记录不会随项目说明变更而改写。

`GET /api/projects/{id}/documentation` 按当前账号的项目范围直接读取项目绑定 GitHub 仓库的根目录 README，并返回 `project`、`repository`、`path`、`sha`、`content` 和安全的 `sourceUrl` 元数据。公开仓库不需要 PAT；如果服务端已配置全局 GitHub 授权，接口会仅在服务端向 GitHub 请求时使用它，以支持私有仓库。响应不包含授权令牌，README 也不写入 Fuwu 项目记录。读取失败时返回固定的 `github_documentation_not_found`、`github_documentation_unavailable`、`github_documentation_invalid` 或 `github_documentation_too_large` 错误，不回显 GitHub 响应正文，也不会回退到数据库中的旧说明。

GitHub 授权通过系统设置中的 `GET`、`POST`、`DELETE /api/settings/github-authorization` 管理，是所有项目远端 Release staging 共用的全局配置。请求需要 `settings.manage`；`POST`、`DELETE` 和 `POST /api/settings/github-authorization/check` 还必须使用 HTTPS（本机回环连接可用于初始化）。`POST` 请求仅接受 `{ "token": "..." }`，服务端调用 GitHub `/user` 校验账号身份并检查绑定仓库的读取权限；账号对仓库拥有写入或管理权限不会阻止读取检查，`permissionCheck.readOnly` 只反映账号权限状态。远端 staging 时会将项目仓库与登记值绑定，并使用该全局令牌访问 GitHub Release。响应只包含 `authorized`、`login`、`node_id`、`scopes`、`authorizedAt` 和不含凭据的 `permissionCheck` 元数据；令牌只保存在服务端配置的 0600 secrets 文件，不进入 SQLite、操作日志或任何 API 响应。`POST /api/settings/github-authorization/check` 重新校验既有授权而不刷新保存时间，`DELETE` 会撤销全局授权。

## 版本与发行查询

托管项目发行版本由三个无前导零的非负整数段组成，例如 `1.0.14`；Git 标签格式为 `v<版本号>`，`revision` 必须是 40 位十六进制 Git SHA。Fuwu 自身的版本进位序列仍按单数字段处理，例如 `0.0.9` 的下一版本为 `0.1.0`。

`GET /api/system-update` 需要 `fuwu.update.manage`，固定查询 `shiyi-log/fuwu` 的 GitHub 最新正式 Release，校验稳定标签和元数据后返回 `currentVersion`、`latestVersion`、`updateAvailable`、`tag`、`publishedAt`、固定格式的 `releaseUrl`、纯文本 `notes` 及白名单资产 `name`、`size`、`digest`。资产下载地址和 Release 返回的任意 URL不会传给前端。`POST /api/system-update` 需要相同权限和 HTTPS，请求体严格为 `{ "tag": "vX.Y.Z" }`；服务端重新确认请求 tag 仍是最新正式版且高于当前版本后，返回 `202 { "job": ... }` 并在独立 systemd transient worker 中执行安装。重复任务、Release 已变化或目标不是升级版本返回 `409`；不安全连接返回 `400`；宿主 bootstrap 未完成或 worker 无法启动返回 `503`。`GET /api/system-update/jobs/{jobId}` 查询 `queued`、`running` 或终态任务；状态包括下载、校验、安装、SQLite 备份、切换、重启、健康检查与回滚阶段。该任务 API 只接受由服务端生成的 32 位小写十六进制 job ID。其他方法返回 `405 method_not_allowed`。

在线安装只在宿主已按部署说明创建受保护的 `releases/`、`current` 版本链接和 `fuwu-server.service` 后可用。worker 固定读取正式 GitHub Release 的 `fuwu-update-X.Y.Z.tar.gz` 与 `SHA256SUMS`，核对 GitHub 资产大小、摘要、归档清单和版本/tag 元数据，再通过 SQLite backup API 创建一致性快照；随后在不可变版本目录准备依赖、原子切换 `current`、重启服务并要求 `/healthz` 返回目标版本。切换后的启动或健康检查失败时会原子恢复旧版本并重新验证健康。切换前的下载或安装失败会保留当前运行版本。应用回滚不删除 SQLite 数据，也不回滚数据库结构；未来若增加非向后兼容的数据迁移，必须另行设计迁移回滚契约。

`GET /api/releases` 支持可选 `project`、`channel` 和 `verifyObjects` 查询参数。发行记录包含 `project_id`、`version`、`channel`、`repository`、`tag`、`revision`、`release_id`、`published_at`、`digest`、`manifest_key`、`status`、`latest`、`objectHeadStatus` 和 `artifacts`。`verifyObjects` 默认为 `true`，通过对象存储 HEAD 检查 manifest 和制品，所有对象通过时 `objectHeadStatus` 为 `verified`，任一对象检查失败时为 `unverified`。传入 `verifyObjects=false` 只读取发行元数据并省略 `objectHeadStatus`。其他值返回 HTTP 422（`invalid_verify_objects`）。两种读取方式均要求 `release.storage.read` 和项目范围权限，且无写入操作。`digest` 是规范化 manifest 字节与 `SHA256SUMS` 文件字节拼接后计算的 SHA256，用于识别完整发行输入，各制品另有独立 `sha256`。路由和列表实现位于 `fuwu_service/api.py` 和 `fuwu_service/release_service.py`。

`GET /api/release-storage/status` 支持相同查询参数，返回 provider、前缀、项目和发行计数、对象存储连通性以及最近 validation、publish、rollback 任务摘要。任务进度代表处理阶段，不代表按上传字节计算的实时百分比。

`GET /api/release-storage/audit` 支持 `project` 与 `channel` 查询参数，最多返回最近 100 条发行和指针事件。记录包含事件类型、项目、版本、渠道、操作者、request ID、时间和经筛选的详情。

`GET /api/downloads/{project}/{version}/{filename}` 是面向安装器和升级器的匿名 HTTPS 下载入口。Heyue 的规范 base URL 为 `https://fuwu.1213.cc/api/downloads/heyue`，安装器先读取 `/stable/latest.json`，再按其 `manifestKey` 读取版本化 `manifest.json`、`SHA256SUMS` 和 `assets.python` 中声明的 `heyue-python-X.Y.Z.tar.gz`。服务端只解析数据库中已经发布的 `stable` 发行及其 manifest、校验文件和资产名称，再使用服务端受保护的对象存储凭据流式读取；请求不能指定任意对象键，也不会返回存储凭据。版本段通常使用数字形式 `X.Y.Z`；为兼容 Heyue manifest key 中的 `vX.Y.Z`，服务端也接受带单个前缀 `v` 的同一版本并按数字版本校验，其他路径仍按固定错误拒绝。响应包含 `Content-Length`、`Content-Disposition`、长期不可变缓存和 `X-Fuwu-SHA256`，客户端仍应按 `SHA256SUMS` 或 manifest 再次校验。该入口用于对象存储未开放匿名策略的部署，下载者不需要 GitHub 或 AWS 授权。

`GET /api/downloads/{project}/{channel}/latest.json` 返回当前已发布 stable 渠道的指针 JSON。服务端同时核对数据库发行记录、不可变 `manifest.json` 和指针对象的摘要及字段绑定；`latest.json` 使用 `no-store`，客户端应在每次检查更新时重新获取，再按其中的 `manifestKey` 和摘要校验版本化 manifest。该接口与版本化资产接口共用服务端对象存储代理，因此匿名客户端不需要 GitHub 或 AWS 授权；beta 指针不会通过匿名下载接口暴露。

`GET /api/downloads/heyue/bootstrap/install.sh` 返回 Fuwu 随服务发布的固定、小型 Bash 引导，并带有 `X-Fuwu-SHA256`。引导默认绑定 `https://fuwu.1213.cc/api/downloads/heyue`；测试其他 Fuwu HTTPS 部署时，必须同时显式设置 `FUWU_BASE` 和 `FUWU_BOOTSTRAP_ALLOW_CUSTOM_BASE=1`。它不接受对象键、GitHub 地址或任何凭据。运行时依次匿名读取 stable `latest.json`、版本化 `manifest.json`、`SHA256SUMS` 和 manifest 声明的 Python 资产，校验项目、仓库、版本、标签、revision、摘要、大小、路径和归档成员后，才执行已校验 Python 包中的 `scripts/install_heyue.sh`，并强制安装器继续使用 Fuwu 的匿名对象存储来源。引导和该读取链不会写入或回滚 `latest.json`；脚本响应使用 `no-store`，版本化发行对象仍使用长期 immutable 缓存。

`GET /api/downloads/heyue/bootstrap.py` 返回固定的 Python 包装引导，带有同样的 `X-Fuwu-SHA256` 和 `no-store` 响应头。它只下载并校验本地 `bootstrap/install.sh` 响应后再运行，适用于已具备 `python3` 的全新主机；完整发行校验和安装器执行仍由已校验的 shell 引导完成。

`GET /releases/{storage-key}` 是 Heyue 对象存储客户端的兼容入口。客户端可将 `latest.json` 返回的 `manifestKey` 或 manifest 中已发布资产的 `key` 直接拼接到配置的项目前缀；Fuwu 会将 `releases/{project}/vX.Y.Z/...` 与稳定发行数据库记录和对象摘要逐项绑定，只允许 `latest.json`、`manifest.json`、`SHA256SUMS` 及 manifest 声明的资产。该入口不接受任意对象键、绝对路径、`.`/`..` 段或反斜杠；latest 使用 `no-store`，不可变版本对象使用长期 immutable 缓存并返回 `X-Fuwu-SHA256`。旧 `/api/downloads/...` 入口继续保留。

Heyue 的匿名安装契约不依赖独立的 `install.tar.gz` 或 GitHub 下载地址。当前 Python 归档内包含 `scripts/install_heyue.sh`，安装器应在完成 latest、manifest、SHA256SUMS、项目身份、版本身份、归档路径、大小和摘要校验后，再从临时目录执行该固定入口。任一 Fuwu 读取或校验失败都必须直接失败，不得回退到 GitHub 或其他未登记下载源。Fuwu 不提供写入、发布或回滚能力给匿名客户端；stable 指针只能由受保护的管理发布流程更新。

## 发布

### 远端 Release staging

`GET /api/release-storage/latest?project={id}` 使用项目登记的 GitHub 仓库和系统设置中的全局授权，查询 Release 列表并选择最新的 `draft=false`、`prerelease=false` 版本。该只读接口需要 `release.storage.read` 和项目范围。服务端读取并校验该 Release 的 `manifest.json`、仓库绑定、版本和标签后，返回 `repository`、`tag`、`version`、`revision`、`releaseId`、`githubReleaseId`、`publishedAt`、资产名和受限的 v1 manifest 字段。响应不包含下载 URL、授权令牌或上游未定义字段；没有正式 Release 时返回 `remote_release_not_found`。该接口只发现和校验元数据，不创建 staging。

`POST /api/release-storage/sync-latest` 仅接受 `project` 和可选 `channel`（默认为 `stable`），需要 `release.storage.publish` 与项目范围。服务端按登记仓库发现最新正式 GitHub Release；若该版本尚未发布到目标频道且高于当前指针，则自动下载到新建的受保护 staging job，校验 manifest、SHA256SUMS、资产大小和摘要，再走普通 publish 校验并更新 latest 指针。若同一版本和内容已存在则返回 `already_published`；若 Fuwu 当前频道版本较新则返回 `current_newer` 且不降级。相同版本但内容不同会返回 `409 release_conflict`，停止覆盖。响应不包含凭据或下载 URL。该接口是发行管理页的自动同步入口，页面进入时检查，并在打开期间每 5 分钟检查；检查失败不会绕过校验或更新指针。

```json
{"project":"heyue","channel":"stable"}
```

`POST /api/release-storage/stage-remote` 支持通过全局 GitHub 授权读取私有或公开 Release；未提供 `project` 时使用匿名公开访问。提供 `project` 时，服务端使用系统设置中的全局令牌，并强制仓库与项目绑定一致。服务端根据仓库和标签读取 GitHub Release 元数据，只接受非 draft、非 prerelease 的版本，并将调用方明确列出的根级资产下载到服务端受保护的 staging job。下载优先使用 GitHub Release asset 的 API 地址 `/repos/{owner}/{repo}/releases/assets/{id}`，并以 `Accept: application/octet-stream` 请求；没有 asset `id` 的兼容元数据才使用经过主机校验的 `browser_download_url`。跨主机重定向只允许 GitHub API 或 GitHub 下载域名，并会移除跨主机转发的授权头。请求必须同时提供待发布的 `manifest`；服务端下载并校验远端 `SHA256SUMS` 与 manifest，之后仍须调用普通 publish 接口。普通 staging 响应只包含 job/status 和 staging 引用；该接口不接受任意 URL、请求体凭据或本机路径，也不会更新 `latest.json`。

将 `latest=true` 与 `project`、`staging_ref` 一起提交时，服务端会在同一个 staging 请求中自动执行上述发现、读取 manifest、下载资产和校验步骤，无需客户端提交 `tag`、`assets` 或 `manifest`。成功响应额外包含脱敏的 `release` 摘要；staging 仍须由后续普通 publish 接口提交。发行管理页的自动同步改用 `POST /api/release-storage/sync-latest` 完成 staging 与发布。

```json
{
  "project":"heyue",
  "tag":"v1.0.2",
  "staging_ref":"job-heyue-102",
  "assets":["heyue-python-1.0.2.tar.gz","heyue-docker-1.0.2-linux-amd64.tar.gz"],
  "manifest": {"schemaVersion":1,"repository":"shiyi-log/heyue","version":"1.0.2","tag":"v1.0.2","revision":"...40位 SHA...","releaseId":"...","draft":false,"prerelease":false,"assets":{"docker":[],"python":[]}}
}
```

普通 staging 成功响应只返回 job 标识和状态；使用 `latest=true` 时还会返回经过筛选的 `release` 摘要。资产内容、凭据和远端响应不会写入日志。项目远端 staging 需要先在系统设置提交并验证全局 PAT；若未配置授权，服务端不会从请求体或项目记录读取凭据。

`POST /api/release-storage/publish` 只接受受保护的 staging/job 引用；拒绝任意路径、对象存储 URL、凭据、文件上传和未知字段。

```json
{
  "project":"demo-service",
  "channel":"stable",
  "version":"1.2.3",
  "tag":"v1.2.3",
  "revision":"1111111111111111111111111111111111111111",
  "staging_ref":"job-20261020-001"
}
```

请求允许 `project`、`channel`、`version`、`tag`、`revision`、`staging_ref`、兼容字段 `job_ref` 和 `requestId`。`channel` 默认为 `stable`；`staging_ref` 与 `job_ref` 至少提供一个。

作业须包含 `manifest.json`、`SHA256SUMS` 及 manifest 声明的资产。manifest 必须包含 `schemaVersion=1`、`repository`、`version`、`tag`、40 位 `revision`、`releaseId`、`draft=false`、`prerelease=false` 与 `assets`。服务端会补齐缺省的 `publishedAt`、`verifiedAt`、`verificationSource` 和 `checksums`。资产按 `docker` 或 `python` 分类；项目可只发布其中一种或两种。每个资产声明相对路径、大小和 SHA256。SHA256SUMS 的路径集合必须与资产集合完全一致。

服务按以下顺序操作：校验输入和 manifest、仓库绑定、版本与标签、revision、文件大小及 SHA256；以不可覆盖方式上传至 `releases/{project}/vX.Y.Z/`；逐对象执行 HEAD 并核对长度和摘要；所有不可变对象验证成功后才条件更新相应渠道的 `latest.json`。任何失败都不会将新版本设为 latest。同一项目和版本对应不同发行摘要时返回 `409 release_conflict`。

重复 `requestId` 只有在操作、项目、渠道、操作者和规范化请求内容均相同时才幂等。首次发布返回 `201`；相同请求重放返回 `200`。冲突重用返回 `409 idempotency_conflict`。

对外 v1 manifest 保留 `schemaVersion`、`repository`、`version`、`tag`、`revision`、`releaseId`、`publishedAt`、`draft`、`prerelease`、`assets`、`checksums`、`verifiedAt` 和 `verificationSource` 字段；其中 `verificationSource` 固定为 `heyue-release-storage`。`latest.json` 指向已存在的不可变 manifest 并携带其 SHA256。客户端通过匿名 HTTPS 获取 latest、manifest 与制品，并在暂存前校验 SHA256；客户端不接收写入凭据。

## 回滚

`POST /api/release-storage/rollback` 只将渠道指针切换至同一项目、同一渠道下已经存在的不可变发行，不删除或覆盖历史对象。

```json
{
  "project":"demo-service",
  "channel":"stable",
  "version":"1.2.2",
  "confirm":true,
  "reason":"恢复到此前验证过的发行"
}
```

请求必须包含 `confirm=true` 和非空 `reason`。目标通过 `version` 或发行记录 `release_id` 指定。审计保存回滚前后指针、操作者、request ID、时间、原因、对象键和摘要。

## 操作日志

`GET /api/logs` 支持 `project`、`channel`、`category`、`level` 和 `limit` 查询参数；`limit` 默认 50，范围为 1 至 500。日志仅记录结构化字段和预定义路由模板，不记录请求头、请求体、原始查询文本或未知路径。存储凭据与会话令牌不进入日志；操作日志保留期可由服务设置调整，发行审计单独保存。

## 服务设置与凭据

`GET /api/settings` 返回通用偏好、只读运行信息和存储配置。`PATCH /api/settings` 只接受 `appName`、`timezone`、`defaultChannel` 和 `logRetentionDays`。日志保留天数范围为 7 至 3650；频道为 `stable` 或 `beta`。

对象存储目标和凭据通过 `PATCH /api/settings/storage` 更新。请求必须通过 HTTPS 或 localhost 页面发送，并由具有 `settings.manage` 权限的超级管理员执行。请求字段为 `bucket`、`region`、`endpoint`、`prefix`、`accessKeyId`、`secretAccessKey` 和可选 `sessionToken`。响应只返回 `credentialsConfigured`、`credentialSource`、末四位 `accessKeyHint` 以及 `secretAccessKeyConfigured`、`sessionTokenConfigured` 这些状态或脱敏字段，真实凭据永不回显。凭据只保存到 root 所有、权限为 `0600` 的服务端文件；数据库只存储非敏感目标配置。Endpoint 必须是 AWS S3 地址或管理员预先配置的允许地址。已有发行或指针后不允许修改存储目标，但可以轮换凭据。

响应不包含 Secret Access Key 或 Session Token。具有 `settings.manage` 的用户可看到脱敏后的 Access Key ID 提示；其他登录用户不会收到该提示。更新凭据时 Access Key ID 与 Secret Access Key 必须同时提供；留空凭据仅能沿用现存的受保护凭据文件。

## 常见错误

| HTTP 状态 | 错误码 | 含义 |
| --- | --- | --- |
| 400 | `confirmation_required`、`secure_transport_required`、`superadmin_password_required` | 缺少二次确认、连接不安全或配置初始化密码未提供 |
| 401 | `unauthorized` | 会话无效、过期或认证失败 |
| 403 | `forbidden` | 权限或项目范围不足 |
| 404 | `not_found`、`project_not_found`、`release_not_found`、`github_documentation_not_found` | 目标或绑定仓库 README 不存在 |
| 409 | `release_conflict`、`immutable_object_conflict`、`idempotency_conflict`、`project_repository_mismatch` | 发行、对象、幂等或项目仓库绑定冲突 |
| 422 | `invalid_query`、`invalid_manifest`、`invalid_publish_request`、`invalid_storage_settings`、`invalid_github_token`、`github_token_invalid`、`github_repository_access_denied`、`remote_checksum_mismatch` | 请求、授权或发行数据无效 |
| 502 | `storage_verification_failed`、`remote_release_unavailable`、`github_unavailable`、`github_documentation_unavailable`、`github_documentation_too_large` | 对象校验未通过、GitHub 服务不可用或 README 超过读取上限 |
| 503 | `pointer_reconciliation_required`、`credential_storage_unavailable` | 指针需人工核对或凭据安全存储不可用 |

其他领域错误仍使用固定错误码和安全消息，不包含存储凭据、私有路径或未知输入值。
