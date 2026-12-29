# API 接口文档

本文描述 fuwu 的通用管理 HTTP 接口。请求和响应使用 UTF-8 JSON；基础路径为 `/`。服务默认由轻量 HTTP 入口提供，也可通过 Django 适配器运行相同的接口与领域逻辑。

首次接入请参阅[项目接入指南](PROJECT_INTEGRATION.md)，其中有生成制品清单、发布 GitHub Release、等待同步任务和匿名下载校验的完整示例。

## 通用约定

- 除健康检查、登录和邮件验证码找回密码接口外，管理接口需要 `Authorization: Bearer <会话>`。
- JSON 请求体必须为对象，最大 65,536 字节。响应设置 `Cache-Control: no-store`。
- `requestId` 依次取 `Idempotency-Key`、`X-Request-ID`、请求体 `requestId`，未提供时由服务生成。AWS 账号、Lightsail、服务器部署、对象存储设置、GitHub 授权及检查、远端 staging、自动同步接口均由服务生成日志请求 ID。创建服务器、提交部署和补登记外部部署时，请求体中的 `requestId` 单独用于防止重复执行。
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
| `aws.accounts.manage` | AWS 全局账号管理、身份验证及按区域查看 Lightsail 实例。与发行读取和服务器部署权限组合可创建计费实例、导入和移除部署目标 |
| `release.storage.deploy` | 手动部署、补登记及查询部署记录与目标，需同时拥有 `release.storage.read` |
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
| `POST` | `/api/projects/{id}/repository-migration` | `projects.manage`、超级管理员、全项目范围及安全连接；有发行历史时需显式传入 `preserve_history: true` | 200 |
| `GET`、`POST`、`DELETE` | `/api/settings/github-authorization` | `settings.manage`；写入需安全连接 | 200 |
| `POST` | `/api/settings/github-authorization/check` | `settings.manage`；需安全连接 | 200 |
| `GET` | `/api/releases` | `release.storage.read` 和项目范围 | 200 |
| `GET`、`POST` | `/api/aws-accounts` | AWS 账号管理及安全连接 | 200、201 |
| `PATCH`、`DELETE` | `/api/aws-accounts/{id}` | AWS 账号管理及安全连接 | 200 |
| `POST` | `/api/aws-accounts/{id}/verify` | AWS 账号管理及安全连接 | 200 |
| `GET` | `/api/aws-accounts/{id}/instances?region={region}` | AWS 账号管理及安全连接 | 200 |
| `GET` | `/api/aws-accounts/{id}/lightsail/options?region={region}` | AWS 账号管理、发行读取、服务器部署及安全连接 | 200 |
| `POST` | `/api/aws-accounts/{id}/lightsail/servers` | AWS 账号管理、发行读取、服务器部署、项目范围及安全连接 | 202 |
| `GET` | `/api/deployments/profiles?project={id}&channel={channel}` | AWS 账号管理、发行读取、服务器部署、项目范围及安全连接 | 200 |
| `POST` | `/api/deployments/targets/lightsail` | AWS 账号管理、发行读取、服务器部署、项目范围及安全连接 | 201 新增、200 复用 |
| `DELETE` | `/api/deployments/targets/{targetId}?project={id}` | AWS 账号管理、发行读取、服务器部署、项目范围及安全连接 | 200 |
| `POST` | `/api/installations/plan` | AWS 账号管理、发行读取、服务器部署和项目授权 | 200，预览复用或创建 |
| `POST` | `/api/installations` | 同上，新建须确认计费 | 202，返回任务 |
| `GET` | `/api/installations?project={id}` | 同上 | 200，项目安装历史 |
| `GET` | `/api/installations/{jobId}?project={id}` | 同上 | 200 或 404 |
| `GET` | `/api/deployments/targets?project={id}` | 发行读取、服务器部署和项目范围 | 200 |
| `POST` | `/api/deployments` | 发行读取、服务器部署、项目范围及安全连接 | 202 |
| `GET` | `/api/deployments?project={id}` | 发行读取、服务器部署和项目范围 | 200 |
| `GET` | `/api/deployments/{jobId}?project={id}` | 发行读取、服务器部署和项目范围 | 200 |
| `POST` | `/api/deployment-records` | 安全连接、发行读取、服务器部署及项目范围 | 201 仅登记已完成的外部部署 |
| `GET` | `/api/deployment-records?project={id}&channel=beta&includeManual=true&dateFrom=YYYY-MM-DD&dateTo=YYYY-MM-DD` | 发行读取、服务器部署和项目范围；默认查询 beta 部署记录 | 200 |
| `GET`、`HEAD` | `/api/downloads/{project}/{channel}/latest.json` | 公开；仅已发布 stable 指针 | 200；未发布或校验失败为 404/502 |
| `GET`、`HEAD` | `/api/downloads/{project}/versions.json` | 公开；按版本号排序的 stable 发行列表 | 200 |
| `GET`、`HEAD` | `/api/downloads/{project}/{version}/{filename}` | 公开；仅已发布 stable 制品 | 200；对象不存在为 404 |
| `GET`、`HEAD` | `/api/downloads/heyue/bootstrap/install.sh` | 公开；固定 Heyue 匿名安装引导 | 200；资产不可用为 503 |
| `GET`、`HEAD` | `/api/downloads/heyue/bootstrap.py` | 公开；固定 Heyue Python 安装引导 | 200；资产不可用为 503 |
| `GET`、`HEAD` | `/releases/{storage-key}` | 公开；Heyue 对象存储兼容入口，仅已发布 stable 对象 | 200；未知键、遍历或未发布对象为 404 |
| `GET` | `/api/release-storage/status` | `release.storage.read` 和项目范围 | 200 |
| `GET` | `/api/release-storage/latest?project={id}` | `release.storage.read` 和项目范围；按项目绑定仓库读取 GitHub | 200；没有正式 Release 为 404 |
| `POST` | `/api/release-storage/publish` | `release.storage.publish` 和项目范围 | 201；幂等重放为 200 |
| `POST` | `/api/release-storage/sync-latest` | `release.storage.publish` 和项目范围；排队同步最新正式版 | 202 返回任务 ID；相同项目/频道的活动任务返回原任务 |
| `GET` | `/api/release-storage/sync-jobs/{jobId}?project={id}` | `release.storage.publish` 和项目范围；读取本项目同步任务 | 200 任务状态和脱敏结果；其他项目任务为 404 |
| `POST` | `/api/release-storage/stage-remote` | `release.storage.publish` | 201；按项目授权下载 GitHub Release 资产到受保护 staging job |
| `POST` | `/api/release-storage/rollback` | `release.storage.rollback`、项目范围和超级管理员 | 200 |
| `GET` | `/api/release-storage/audit` | `release.storage.read` 和项目范围 | 200 |
| `GET` | `/api/logs` | `logs.read` 和项目范围 | 200 |
| `GET` | `/api/settings` | 已登录 | 200 |
| `PATCH` | `/api/settings` | `settings.manage` | 200 |
| `GET` | `/api/runtime-status` | `settings.manage`；只读 SQLite 查询和限时对象存储 HEAD | 200 |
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

`PATCH /api/projects/{id}` 可更新非空的 `name`、`description`、`public_api`、`build_instructions` 和布尔 `active`。普通编辑不能改变仓库绑定或已有发行记录。

只有具有全项目范围和 `projects.manage` 权限的超级管理员可通过安全连接调用 `POST /api/projects/{id}/repository-migration`。旧版请求只传 `from_repository`、`to_repository`，仅允许没有发行记录和渠道指针的项目。有历史时须显式确认保留来源。

```json
{
  "from_repository": "old-owner/demo",
  "to_repository": "new-owner/demo",
  "preserve_history": true
}
```

- 仅接受上述字段。`preserve_history` 必须是布尔值，省略等同于 `false`。仓库名不区分大小写，可带一层 `.git` 后缀。当前来源不符、目标已登记给其他项目、保留历史时来源相同、写锁忙或历史不一致会拒绝操作。
- 服务核验所有渠道的已发布记录、清单原文、制品索引、对象 HEAD 摘要和大小、渠道指针。通过后，在同一个 SQLite 事务内复查快照、固定每个历史版本的原始来源与摘要、更新项目并写入 `project_repository_migrated`。成功返回 200 和更新后的项目。审计含操作者、服务端请求 ID、规范化的新旧仓库、保留标志、发行数与渠道。
- 不自动同步或回填新仓库，不写对象或移动指针。新版本只能来自当前登记仓库。旧版读取、下载、部署和回滚继续核对其原始仓库。项目经历多次迁移时，首次固定的版本来源保持不变。回滚版本不会切换仓库。见[迁移和回退步骤](DEPLOYMENT.md#已有发行历史的仓库迁移)。

`GET /api/projects/{id}/documentation` 按当前账号的项目范围直接读取项目绑定 GitHub 仓库的根目录 README，并返回 `project`、`repository`、`path`、`sha`、`content` 和安全的 `sourceUrl` 元数据。公开仓库可以通过服务端的 `FUWU_PUBLIC_GITHUB_REPOSITORIES` 指定匿名读取。其他项目沿用已配置的全局 GitHub 授权。响应不包含授权令牌，README 也不写入 Fuwu 项目记录。读取失败时返回固定的 `github_documentation_not_found`、`github_documentation_unavailable`、`github_documentation_invalid` 或 `github_documentation_too_large` 错误，不回显 GitHub 响应正文，也不会回退到数据库中的旧说明。

GitHub 授权通过系统设置中的 `GET`、`POST`、`DELETE /api/settings/github-authorization` 管理，是默认的全局配置。服务端按已登记的完整仓库名选择读取身份，指定的公开仓库读取项目说明、发现版本、远端暂存、手动和定时同步时都不发送令牌。客户端不能指定读取身份，账号授权检查仍校验令牌。请求需要 `settings.manage`；`POST`、`DELETE` 和 `POST /api/settings/github-authorization/check` 还必须使用 HTTPS（本机回环连接可用于初始化）。`POST` 请求仅接受 `{ "token": "..." }`，服务端调用 GitHub `/user` 校验账号身份并检查绑定仓库的读取权限；账号对仓库拥有写入或管理权限不会阻止读取检查，`permissionCheck.readOnly` 只反映账号权限状态。远端暂存按登记仓库及服务端的公开仓库配置选择读取方式。响应只包含 `authorized`、`login`、`node_id`、`scopes`、`authorizedAt` 和不含凭据的 `permissionCheck` 元数据；令牌只保存在服务端配置的 0600 secrets 文件，不进入 SQLite、操作日志或任何 API 响应。`POST /api/settings/github-authorization/check` 重新校验既有授权而不刷新保存时间，`DELETE` 会撤销全局授权。

## 版本与发行查询

托管项目发行版本由三个无前导零的非负整数段组成，例如 `1.0.14`；Git 标签格式为 `v<版本号>`，`revision` 必须是 40 位十六进制 Git SHA。Fuwu 自身的版本进位序列仍按单数字段处理，例如 `0.0.9` 的下一版本为 `0.1.0`。

`GET /api/system-update` 需要 `fuwu.update.manage`，自 0.2.4 起固定查询 `shiyi-work/fuwu` 的 GitHub 最新正式 Release，校验稳定标签和元数据后返回 `currentVersion`、`latestVersion`、`updateAvailable`、`tag`、`publishedAt`、固定格式的 `releaseUrl`、纯文本 `notes` 及白名单资产 `name`、`size`、`digest`。资产下载地址和 Release 返回的任意 URL不会传给前端。`POST /api/system-update` 需要相同权限和 HTTPS，请求体严格为 `{ "tag": "vX.Y.Z" }`；服务端重新确认请求 tag 仍是最新正式版且高于当前版本后，返回 `202 { "job": ... }` 并在独立 systemd transient worker 中执行安装。重复任务、Release 已变化或目标不是升级版本返回 `409`；不安全连接返回 `400`；宿主 bootstrap 未完成或 worker 无法启动返回 `503`。`GET /api/system-update/jobs/{jobId}` 查询 `queued`、`running` 或终态任务；状态包括下载、校验、安装、SQLite 备份、切换、重启、健康检查与回滚阶段。该任务 API 只接受由服务端生成的 32 位小写十六进制 job ID。其他方法返回 `405 method_not_allowed`。

在线安装只在宿主已按部署说明创建受保护的 `releases/`、`current` 版本链接和 `fuwu-server.service` 后可用。worker 固定读取正式 GitHub Release 的 `fuwu-update-X.Y.Z.tar.gz` 与 `SHA256SUMS`，核对 GitHub 资产大小、摘要、归档清单和版本/tag 元数据，再通过 SQLite backup API 创建一致性快照；随后在不可变版本目录准备依赖、原子切换 `current`、重启服务并要求 `/healthz` 返回目标版本。切换后的启动或健康检查失败时会原子恢复旧版本并重新验证健康。切换前的下载或安装失败会保留当前运行版本。应用回滚不删除 SQLite 数据，也不回滚数据库结构；未来若增加非向后兼容的数据迁移，必须另行设计迁移回滚契约。

`GET /api/releases` 支持可选 `project`、`channel` 和 `verifyObjects` 查询参数。发行记录包含 `project_id`、`version`、`channel`、`repository`、`tag`、`revision`、`release_id`、`published_at`、`digest`、`manifest_key`、`status`、`latest`、`objectHeadStatus` 和 `artifacts`。`verifyObjects` 默认为 `true`，将对象存储 HEAD 返回的大小和摘要与发行记录中的预期值比对，所有对象通过时 `objectHeadStatus` 为 `verified`，任一对象检查失败时为 `unverified`。传入 `verifyObjects=false` 只读取发行元数据并省略 `objectHeadStatus`。其他值返回 HTTP 422（`invalid_verify_objects`）。两种读取方式均要求 `release.storage.read` 和项目范围权限，且无写入操作。`digest` 是规范化 manifest 字节与 `SHA256SUMS` 文件字节拼接后计算的 SHA256，用于识别完整发行输入，各制品另有独立 `sha256`。路由和列表实现位于 `fuwu_service/api.py` 和 `fuwu_service/release_service.py`。

部署任务独立读取并验证选定制品。

`GET /api/deployment-records` 返回项目部署表。接口默认使用 `channel=beta`，支持 `project`、`channel`、`dateFrom`、`dateTo` 和 `status` 查询参数。日期按服务端 `now_iso()` 的 UTC 日期解释，格式为 `YYYY-MM-DD`。接口要求同时拥有 `release.storage.read` 和 `release.storage.deploy`，未指定项目时只返回当前账号项目范围内的记录。

默认只返回自动部署任务，按 `jobId` 幂等更新。增加 `includeManual=true` 后返回自动部署和手工登记的合并结果，按实际部署时间倒序排列。取值只能是 `true` 或 `false`。合并结果附带 `source`（`automatic` 或 `manual`）和 `deployedAt`。旧客户端不传该参数时仍只看到自动部署。自动记录的时间取任务最近更新时间。表中包含 `deploymentDate`、`project`、`channel`、`version`、`artifact`、`targetId`、`targetName`、`status`、`progress`、`message`、`errorCode`、`sha256`、`size`、`actor`、`createdAt` 和 `updatedAt`。

### 手工补登记

`POST /api/deployment-records` 仅登记操作人确认已完成的外部部署。必须通过安全连接，同时具备 `release.storage.read`、`release.storage.deploy` 和相应项目权限。必填字段为 `project`、`channel`、`version`、`targetName`、`deployedAt`、`requestId`。以下示例同时提供可选的制品文件名。

```json
{
  "project": "demo",
  "channel": "stable",
  "version": "1.12.3",
  "targetName": "Singapore-01",
  "deployedAt": "2026-01-02T00:15:00+08:00",
  "artifact": "demo.tar.gz",
  "requestId": "0123456789abcdef0123456789abcdef"
}
```

- `project` 为已启用的注册项目，`channel` 为 `stable` 或 `beta`，版本为三段数字。允许登记没有在 Fuwu 发行的版本。`targetName` 只填服务器名、域名或 IP，长度不超过 128 个字符。不要提交密码、密钥、SSH 命令或含凭据的地址。
- `deployedAt` 为带时区且不晚于当前时间的 ISO 8601 时间，保存为 UTC 秒。操作人和创建时间由服务端生成。`artifact` 为可选文件名，`sha256` 为可选的 64 位十六进制摘要。省略时返回空字符串。未知制品大小返回 `null`。
- 成功返回 HTTP 201 和 `{"record": ...}`。手工记录的 `source=manual`，`jobId` 以 `manual-` 开头，仅作记录编号，`targetId` 为空。`status=succeeded` 和 `progress=100` 表示人工申报完成，不表示服务器回执或制品核验。不会创建部署、安装、发行或 SSH 任务。
- `requestId` 为 32 位小写十六进制。同一操作人和内容重试返回原记录。相同编号请求内容冲突返回 409 `idempotency_conflict`。相同项目、渠道、版本、服务器和实际部署秒重复登记返回 409 `deployment_record_exists`。非安全连接返回 400，无权访问返回 401/403，停用或不存在的项目返回 404，非法字段、日期、版本或摘要返回 422。
- 实现见 `fuwu_service/api.py`、`fuwu_service/deployments.py` 和 `fuwu_service/repository.py`。管理台“服务器部署 → 项目部署登记”默认查询测试版，可切换至正式版。日期筛选按 UTC 解释，表单输入和实际部署时间列使用浏览器本地时区。

#### 提交与回查示例

在已配置会话环境变量 `FUWU_ACCESS_TOKEN` 的终端中运行。下例会写入一条记录，请先将项目、版本、目标和时间改为真实值。每次新登记生成一次请求编号，遇到超时只重试原请求并复用该编号。通过独立的标准输入传递请求头，避免把令牌拼入命令行参数。

```bash
BASE_URL=https://fuwu.ylwg.me
REQUEST_ID=$(python3 -c 'import secrets; print(secrets.token_hex(16))')
BODY=$(printf '{"project":"demo","channel":"stable","version":"1.12.3","targetName":"Singapore-01","deployedAt":"2026-01-02T00:15:00+08:00","artifact":"demo.tar.gz","requestId":"%s"}' "$REQUEST_ID")
printf 'Authorization: Bearer %s\n' "${FUWU_ACCESS_TOKEN:?}" | curl --silent --show-error --fail-with-body --header @- --header 'Content-Type: application/json' --data "$BODY" "$BASE_URL/api/deployment-records"
printf 'Authorization: Bearer %s\n' "${FUWU_ACCESS_TOKEN:?}" | curl --silent --show-error --fail-with-body --header @- "$BASE_URL/api/deployment-records?project=demo&channel=stable&includeManual=true&dateFrom=2026-01-01&dateTo=2026-01-01"
```

写入成功的响应示例中，实际部署时间折算到 UTC 后为前一天，登记时间由服务端独立记录。回查接口返回 `{"items": [...]}`，其中 `source=manual` 的记录为人工申报。

```json
{
  "record": {
    "jobId": "manual-0123456789abcdef0123456789abcdef",
    "source": "manual",
    "project": "demo",
    "channel": "stable",
    "version": "1.12.3",
    "targetName": "Singapore-01",
    "targetId": "",
    "deployedAt": "2026-01-01T16:15:00Z",
    "deploymentDate": "2026-01-01",
    "artifact": "demo.tar.gz",
    "sha256": "",
    "size": null,
    "actor": "user:example",
    "createdAt": "2026-01-03T09:30:00Z",
    "updatedAt": "2026-01-03T09:30:00Z",
    "status": "succeeded",
    "progress": 100,
    "message": "手工补登记，未经自动部署核验",
    "errorCode": null
  }
}
```

### 旧标签页指纹资源

托管轻量服务的 `GET/HEAD /js/<名称>-<指纹>.js`、`/jse/…`、`/css/<名称>-<指纹>.css` 供静态目录未命中时使用。仅返回可验证的已安装旧版公开脚本与样式，无需登录。完整性检查通过时返回 200、对应媒体类型、`Cache-Control: no-store` 和 `X-Fuwu-Asset: historical`。缺失或无效返回 404。没有写操作或幂等键。见 `fuwu_service/historical_assets.py` 与 `fuwu_service/server.py`。

`GET /api/release-storage/status` 支持 `project` 和 `channel` 查询参数，返回 provider、前缀、项目和发行计数、对象存储连通性以及最近 validation、publish、rollback 任务摘要。任务进度代表处理阶段，不代表按上传字节计算的实时百分比。

`GET /api/runtime-status` 返回应用版本、只读 SQLite 查询延迟和对象存储连通性，不暴露主机指标、路径、数据库内容或凭据。SQLite 探测使用独立只读连接和 100 毫秒锁等待；对象存储检查使用最多 3 秒的只读 bucket HEAD。未配置对象存储时状态为 `not_configured`，整体状态为 `degraded`，内存存储不会被描述为持久化外部存储。接口需要 `settings.manage`。成功的运行状态探测不写操作日志，避免占用 SQLite 写锁。

`GET /api/release-storage/audit` 支持 `project` 与 `channel` 查询参数，最多返回最近 100 条发行和指针事件。记录包含事件类型、项目、版本、渠道、操作者、request ID、时间和经筛选的详情。

公开下载入口支持 `GET` 和 `HEAD`。成功的 `HEAD` 返回与下载一致的类型、长度、缓存策略和 `X-Fuwu-SHA256`，响应无正文。制品只核对存储元数据，不打开文件流。

`GET /api/downloads/{project}/{version}/{filename}` 是面向安装器和升级器的匿名 HTTPS 下载入口。Heyue 的规范 base URL 为 `https://fuwu.1213.cc/api/downloads/heyue`，安装器先读取 `/stable/latest.json`，再按其 `manifestKey` 读取版本化 `manifest.json`、`SHA256SUMS` 和 `assets.python` 中声明的 `heyue-python-X.Y.Z.tar.gz`。服务端只解析数据库中已经发布的 `stable` 发行及其 manifest、校验文件和资产名称，再使用服务端受保护的对象存储凭据流式读取；请求不能指定任意对象键，也不会返回存储凭据。版本段通常使用数字形式 `X.Y.Z`；为兼容 Heyue manifest key 中的 `vX.Y.Z`，服务端也接受带单个前缀 `v` 的同一版本并按数字版本校验，其他路径仍按固定错误拒绝。响应包含 `Content-Length`、`Content-Disposition`、长期不可变缓存和 `X-Fuwu-SHA256`，客户端仍应按 `SHA256SUMS` 或 manifest 再次校验。该入口用于对象存储未开放匿名策略的部署，下载者不需要 GitHub 或 AWS 授权。

`GET /api/downloads/{project}/{channel}/latest.json` 返回当前已发布 stable 渠道的指针 JSON。服务端同时核对数据库发行记录、不可变 `manifest.json` 和指针对象的摘要及字段绑定；`latest.json` 使用 `no-store`，客户端应在每次检查更新时重新获取，再按其中的 `manifestKey` 和摘要校验版本化 manifest。该接口与版本化资产接口共用服务端对象存储代理，因此匿名客户端不需要 GitHub 或 AWS 授权；beta 指针不会通过匿名下载接口暴露。

`GET /api/downloads/heyue/bootstrap/install.sh` 返回 Fuwu 随服务发布的固定、小型 Bash 引导，并带有 `X-Fuwu-SHA256`。引导默认绑定 `https://fuwu.1213.cc/api/downloads/heyue`；测试其他 Fuwu HTTPS 部署时，必须同时显式设置 `FUWU_BASE` 和 `FUWU_BOOTSTRAP_ALLOW_CUSTOM_BASE=1`。它不接受对象键、GitHub 地址或任何凭据。运行时依次匿名读取 stable `latest.json`、版本化 `manifest.json`、`SHA256SUMS` 和 manifest 声明的 Python 资产，校验项目、仓库、版本、标签、revision、摘要、大小、路径和归档成员后，才执行已校验 Python 包中的 `scripts/install_heyue.sh`，并强制安装器继续使用 Fuwu 的匿名对象存储来源。引导和该读取链不会写入或回滚 `latest.json`；脚本响应使用 `no-store`，版本化发行对象仍使用长期 immutable 缓存。

`GET /api/downloads/heyue/bootstrap.py` 返回固定的 Python 包装引导，带有同样的 `X-Fuwu-SHA256` 和 `no-store` 响应头。它只下载并校验本地 `bootstrap/install.sh` 响应后再运行，适用于已具备 `python3` 的全新主机；完整发行校验和安装器执行仍由已校验的 shell 引导完成。

`GET /releases/{storage-key}` 是 Heyue 对象存储客户端的兼容入口。客户端可将 `latest.json` 返回的 `manifestKey` 或 manifest 中已发布资产的 `key` 直接拼接到配置的项目前缀；Fuwu 会将 `releases/{project}/vX.Y.Z/...` 与稳定发行数据库记录和对象摘要逐项绑定，只允许 `latest.json`、`versions.json`、`manifest.json`、`SHA256SUMS` 及 manifest 声明的资产。该入口不接受任意对象键、绝对路径、`.`/`..` 段或反斜杠；latest 使用 `no-store`，不可变版本对象使用长期 immutable 缓存并返回 `X-Fuwu-SHA256`。旧 `/api/downloads/...` 入口继续保留。

Heyue 的匿名安装契约不依赖独立的 `install.tar.gz` 或 GitHub 下载地址。当前 Python 归档内包含 `scripts/install_heyue.sh`，安装器应在完成 latest、manifest、SHA256SUMS、项目身份、版本身份、归档路径、大小和摘要校验后，再从临时目录执行该固定入口。任一 Fuwu 读取或校验失败都必须直接失败，不得回退到 GitHub 或其他未登记下载源。Fuwu 不提供写入、发布或回滚能力给匿名客户端；stable 指针只能由受保护的管理发布流程更新。

## 发布

### 远端 Release staging

`GET /api/release-storage/latest?project={id}` 使用项目登记的 GitHub 仓库和系统设置中的全局授权，查询 Release 列表并选择最新的 `draft=false`、`prerelease=false` 版本。该只读接口需要 `release.storage.read` 和项目范围。服务端读取并校验该 Release 的 `manifest.json`、仓库绑定、版本和标签后，返回 `repository`、`tag`、`version`、`revision`、`releaseId`、`githubReleaseId`、`publishedAt`、资产名和受限的 v1 manifest 字段。响应不包含下载 URL、授权令牌或上游未定义字段；没有正式 Release 时返回 `remote_release_not_found`。该接口只发现和校验元数据，不创建 staging。

`POST /api/release-storage/sync-latest` 仅接受 `project` 和可选 `channel`（省略时读取系统设置的 `defaultChannel`，未配置时为 `stable`），需要 `release.storage.publish` 与项目范围。接口持久化排队并返回 `202 {"job":{...}}`，不等待制品传输。相同项目/频道已有活动任务时返回该任务 ID，其他频道或项目已有活动任务时返回 `409 release_sync_in_progress`。任务在 API 进程的后台线程执行，共享当前实例的发布服务和对象存储。任务状态默认写到安装根目录下的 `data/release-sync/jobs.json`。服务端按项目登记仓库发现最新正式 GitHub Release；若该版本尚未发布到目标频道且高于当前指针，则下载到受保护 staging、校验 manifest、SHA256SUMS、资产大小和摘要，再走普通 publish 校验并更新 latest 指针。若内容已存在且对象核验通过则结果为 `already_published`；若当前频道版本较新则为 `current_newer` 且不降级；冲突以 `release_conflict` 记录为失败任务。凭据、staging 路径不写入任务文件或响应。

管理页使用 `GET /api/release-storage/sync-jobs/{jobId}?project={id}` 每两秒读取任务。查询要求 `release.storage.publish` 并校验项目范围，任务 ID 不属于所请求项目时统一返回 404。页面按账号、项目和频道在 `sessionStorage` 保存任务引用，刷新后恢复轮询。服务端保留最近 100 条终态任务，清理后的任务返回 404。遇到 403 或 404 时页面清除对应任务引用，临时故障只重试查询。进程中断后，下次查询或入队时会把失联任务标为 `release_worker_lost`。查询只允许 GET，不返回操作者标识或任何授权值。

```json
{"project":"heyue","channel":"stable"}
```

发行管理页会在“GitHub 最新正式版”卡片内显示检查和同步失败的具体原因，例如缺少 `manifest.json` 或 `SHA256SUMS`。会话过期仍由统一认证流程处理。

`POST /api/release-storage/stage-remote` 提供 `project` 时，服务端校验项目范围与仓库绑定，按该绑定选择匿名读取或沿用全局授权。未提供 `project` 时使用匿名公开访问。指定标签时，请同时提供 `staging_ref`、`tag`、制品文件名数组 `assets` 和待发布的 `manifest`。服务端根据仓库和标签读取 GitHub Release 元数据，只接受非 draft、非 prerelease 的版本，并将调用方明确列出的根级资产下载到受保护的 staging job。下载优先使用 GitHub Release asset 的 API 地址 `/repos/{owner}/{repo}/releases/assets/{id}`，并以 `Accept: application/octet-stream` 请求。没有 asset `id` 的兼容元数据才使用经过主机校验的 `browser_download_url`。跨主机重定向只允许 GitHub API 或 GitHub 下载域名，并会移除跨主机转发的授权头。服务端会校验远端 `SHA256SUMS`、清单和制品。该接口不接受任意 URL、请求体凭据或本机路径，也不会更新 `latest.json`。

将 `latest=true` 与 `project`、`staging_ref` 一起提交时，服务端会在同一个 staging 请求中自动执行上述发现、读取 manifest、下载资产和校验步骤。此时不能同时提交 `tag`、`assets` 或 `manifest`。暂存后仍须调用普通 publish 接口提交。进入、切换项目和刷新发行管理页只查询数据。点击同步时，页面调用 `POST /api/release-storage/sync-latest` 完成 staging 与发布。

`fuwu-server` 每 5 分钟按系统默认频道检查所有启用项目，从已发布的最高版本起，按版本号升序发布新增的正式版。单个项目失败不会中断其他项目，该项目在下一轮从失败版本重试。回滚不会触发再次发布旧版本。定时检查与手动发布共用写锁。发布中更改存储设置或项目资料返回 `409 release_mutation_in_progress`。

```json
{
  "project":"heyue",
  "tag":"v1.0.2",
  "staging_ref":"job-heyue-102",
  "assets":["heyue-python-1.0.2.tar.gz","heyue-docker-1.0.2-linux-amd64.tar.gz"],
  "manifest": {
    "schemaVersion":1,"repository":"shiyi-work/heyue","version":"1.0.2","tag":"v1.0.2",
    "revision":"...40位 SHA...","releaseId":"shiyi-work/heyue@v1.0.2","draft":false,"prerelease":false,
    "assets":{
      "python":[{"path":"heyue-python-1.0.2.tar.gz","size":1234,"sha256":"...64位摘要..."}],
      "docker":[{"path":"heyue-docker-1.0.2-linux-amd64.tar.gz","size":5678,"sha256":"...64位摘要..."}]
    }
  }
}
```

示例中的提交、大小和摘要需替换为实际值。指定标签和 `latest=true` 两种方式成功时均返回 HTTP 201，包含 `status`、`job`、`staging_ref` 和经过筛选的 `release` 摘要。发布请求沿用响应中的 `staging_ref`。私有仓库需要管理员在系统设置中配置有效的全局 PAT。公开仓库可匿名读取，已有全局令牌时可按[公开仓库配置](DEPLOYMENT.md#指定公开仓库匿名读取)对指定仓库使用匿名访问。服务端不会从请求体或项目记录读取凭据。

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

作业须包含 `manifest.json`、`SHA256SUMS` 及 manifest 声明的资产。manifest 必须包含 `schemaVersion=1`、`repository`、`version`、`tag`、40 位 `revision`、`releaseId`、`draft=false`、`prerelease=false` 与 `assets`。服务端会补齐缺省的 `publishedAt`、`verifiedAt`、`verificationSource` 和 `checksums`。缺省时间以首次写入的不可变清单为准，重试与跨频道推广沿用该时间。资产按 `docker` 或 `python` 分类；项目可只发布其中一种或两种。每个资产声明文件名、大小和 SHA256。文件必须直接位于作业根目录，公开下载不支持子目录。SHA256SUMS 的路径集合必须与资产集合完全一致。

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

## 手动部署到服务器

### 导入和移除 Lightsail 目标

以下三个接口均要求 `aws.accounts.manage`、`release.storage.read`、`release.storage.deploy`、项目授权和安全连接。目标和接收器的配置见[服务器部署指南](SSH_DEPLOYMENT.md)。

1. 从 `GET /api/aws-accounts/{id}/instances?region={region}` 获取实例。由 Fuwu 创建且 `managed=true` 的实例需等待 `loginReady=true`，沿用返回的项目和渠道，使用 `profileId="managed"`。
2. 对已有主机，请先调用 `GET /api/deployments/profiles?project=demo&channel=stable`。响应 `items` 中的每项仅含 `id` 和 `name`，从中选取对应的 SSH 配置 ID。此步骤只读取匹配的服务端配置，导入时才验证 SSH 登录。
3. 调用 `POST /api/deployments/targets/lightsail`，仅提交以下六个字符串字段。`accountKey` 取自 Fuwu 账号记录的 `id`，请勿填写 AWS 的 12 位 `accountId`。`instanceRef` 使用当前区域实例列表返回的非空值。

```json
{
  "project": "demo",
  "channel": "stable",
  "accountKey": "0123456789abcdef0123456789abcdef",
  "region": "ap-southeast-1",
  "instanceRef": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
  "profileId": "demo-ssh"
}
```

服务端从 AWS 重新查验实例并验证 SSH 登录，不接收客户端指定的主机地址、密钥或命令。成功返回 `target` 和布尔值 `created`。首次导入为 201，重复导入相同绑定为 200 并返回原目标。使用 `target.id` 作为后续部署的 `targetId`。导入本身不会提交部署。

实例身份、状态或地址变化返回 `409 lightsail_instance_changed`，SSH 配置失效或登录失败返回 `409 deploy_profile_unavailable` 或 `409 deploy_login_failed`。同一项目、渠道内的实例或主机地址存在不同绑定时返回 `409 deploy_target_conflict`，配置文件无效返回 `503 invalid_deploy_config`。

`DELETE /api/deployments/targets/{targetId}?project=demo` 使用空请求体，只允许移除已导入的目标。成功返回 `{"deleted":true}`，保留历史、凭据和云实例。不存在的导入目标返回 404，有活动任务时返回 `409 deploy_target_busy`。此接口不会停止 AWS 计费。

### 选择目标和提交部署

`GET /api/deployments/targets?project=demo` 的 `items` 仅列出当前能通过 SSH 登录的目标，每项包含 `id`、`name`、`project`、`channel`，导入项另有 `source="lightsail"`。有登录或配置失效的导入目标时，响应另含 `unavailable` 数组，供管理员核对或移除。客户端从 `/api/releases?project=demo&channel=stable&verifyObjects=false` 选择已发布版本和非空制品。服务端独立校验版本、制品和目标的绑定。遇到 AWS 复核失败或实例已变更时，发送前会停止任务。

`POST /api/deployments` 只接受以下六个字段。提交要求 HTTPS 或本机直连。

```json
{
  "project": "demo",
  "channel": "stable",
  "version": "1.2.3",
  "artifact": "index.html",
  "targetId": "demo-lightsail",
  "requestId": "f03079f645754332964fd591d71b6a2c"
}
```

部署接口的操作日志请求 ID 由服务生成。请求体 `requestId` 专用于部署幂等，每次新操作使用随机 32 位小写十六进制字符串。相同操作人用相同参数重试会返回原任务，包括终态。更换操作人或参数复用此标识会返回 `409 idempotency_conflict`。同一目标存在活动任务时，其他提交返回 `409 deploy_target_busy`。清单不匹配时返回 `409 deploy_target_changed`。不接收主机、连接凭据、远端命令或自定义下载地址。

提交和单任务查询返回 `{"job": {...}}`。任务包含 `jobId`、`project`、`version`、`channel`、`artifact`、`targetId`、`targetName`、`sha256`、`size`、`actor`、`status`、`progress`、`message`、`errorCode`、`createdAt`、`updatedAt`。状态为 `queued`、`running`、`succeeded` 或 `failed`。进度为阶段百分比，失败时也会到 100。查询其他项目下的任务返回 404，越权查询项目返回 403。列表以 `items` 返回本项目最多 50 条任务，活动任务优先，其余按提交顺序倒排。

## 操作日志

`GET /api/logs` 支持 `project`、`channel`、`category`、`level` 和 `limit` 查询参数；`limit` 默认 50，范围为 1 至 500。日志仅记录结构化字段和预定义路由模板，不记录请求头、请求体、原始查询文本或未知路径。存储凭据与会话令牌不进入日志；操作日志保留期可由服务设置调整，发行审计单独保存。

## 服务设置与凭据

`GET /api/settings` 返回通用偏好、只读运行信息和存储配置。`PATCH /api/settings` 只接受 `appName`、`timezone`、`defaultChannel` 和 `logRetentionDays`。日志保留天数范围为 7 至 3650；频道为 `stable` 或 `beta`。

对象存储目标和凭据通过 `PATCH /api/settings/storage` 更新。请求必须通过 HTTPS 或 localhost 页面发送，并由具有 `settings.manage` 权限的超级管理员执行。请求字段为 `bucket`、`region`、`endpoint`、`prefix`、`accessKeyId`、`secretAccessKey` 和可选 `sessionToken`。响应只返回 `credentialsConfigured`、`credentialSource`、末四位 `accessKeyHint` 以及 `secretAccessKeyConfigured`、`sessionTokenConfigured` 这些状态或脱敏字段，真实凭据永不回显。凭据只保存到 root 所有、权限为 `0600` 的服务端文件；数据库只存储非敏感目标配置。

使用 AWS S3 时将 `endpoint` 留空，服务端根据 `region` 生成区域地址，例如 `https://s3.ap-southeast-1.amazonaws.com`。桶名只填在 `bucket` 中。自定义 Endpoint 必须是管理员预先允许的 HTTPS 地址。

对象存储不支持 AWS 中国区。判断区域是否以 `cn-` 开头时忽略大小写和首尾空白。即使填写其他区域，显式指定 AWS 中国区 Endpoint 也会被拒绝，包括已加入允许列表的地址。区域或地址不符合要求时，接口在写入配置、凭据或发送 S3 请求前返回 `422 invalid_storage_settings`。

具有 `settings.manage` 权限的账号通过 `GET /api/settings` 可读取 `storage.destinationLocked`。只要已有发行记录或版本指针，所有项目共用的存储目标就会锁定。保存时服务端在写锁内重新检查，变更目标返回 `409 storage_destination_locked`，原 S3 目标仍可轮换凭据。如果此时 `readOnly.provider` 为 `MemoryObjectStore`，请在重启前备份发行文件、清单和指针，迁移并校验后再切换存储。设置页不会自动迁移历史对象。

响应不包含 Secret Access Key 或 Session Token。具有 `settings.manage` 的用户可看到脱敏后的 Access Key ID 提示；其他登录用户不会收到该提示。更新凭据时 Access Key ID 与 Secret Access Key 必须同时提供；留空凭据仅能沿用现存的受保护凭据文件。

## 常见错误

| HTTP 状态 | 错误码 | 含义 |
| --- | --- | --- |
| 400 | `confirmation_required`、`secure_transport_required`、`superadmin_password_required` | 缺少二次确认、连接不安全或配置初始化密码未提供 |
| 401 | `unauthorized` | 会话无效、过期或认证失败 |
| 403 | `forbidden` | 权限或项目范围不足 |
| 404 | `not_found`、`project_not_found`、`release_not_found`、`github_documentation_not_found` | 目标或绑定仓库 README 不存在 |
| 409 | `release_conflict`、`release_mutation_in_progress`、`release_sync_in_progress`、`immutable_object_conflict`、`idempotency_conflict`、`project_repository_mismatch`、`project_repository_migration_conflict`、`project_repository_conflict` | 发行、对象、幂等或项目仓库绑定冲突 |
| 422 | `invalid_query`、`invalid_project_repository_migration`、`invalid_manifest`、`invalid_publish_request`、`invalid_storage_settings`、`invalid_github_token`、`github_token_invalid`、`github_repository_access_denied`、`remote_checksum_mismatch` | 请求、授权或发行数据无效 |
| 502 | `storage_verification_failed`、`remote_release_unavailable`、`github_unavailable`、`github_documentation_unavailable`、`github_documentation_too_large` | 对象校验未通过、GitHub 服务不可用或 README 超过读取上限 |
| 503 | `pointer_reconciliation_required`、`credential_storage_unavailable` | 指针需人工核对或凭据安全存储不可用 |

其他领域错误仍使用固定错误码和安全消息，不包含存储凭据、私有路径或未知输入值。

## AWS 账号

所有接口均要求全局权限 `aws.accounts.manage` 和安全传输。生产使用 HTTPS，开发允许无代理头的直接本机请求。请求 ID 由服务端生成。只在新增或轮换时提交凭据。参见[账号与区域指南](AWS_ACCOUNTS.md)。

| 方法 | 路径 | 参数与结果 |
| --- | --- | --- |
| GET | `/api/aws-accounts` | 返回 `items` 和 `regions` |
| POST | `/api/aws-accounts` | 提交 `name`、`region`、`accessKeyId`、`secretAccessKey` 和可选的 `sessionToken`。STS 核验成功后返回 201 |
| PATCH | `/api/aws-accounts/{id}` | 提交名称和区域，省略所有凭据字段时保留原凭据，成组提交时替换。验证成功返回 200 |
| POST | `/api/aws-accounts/{id}/verify` | 空对象，重新验证并返回账号 |
| DELETE | `/api/aws-accounts/{id}` | 移除本地配置，返回 `{"deleted":true}` |
| GET | `/api/aws-accounts/{id}/instances?region=ap-northeast-1` | 查询指定账号和区域，返回 `items` |

公开账号字段为 `id`、`name`、`region`、`accountId`、`arn`、`verifiedAt`、`updatedAt`、`temporary`。路径使用 Fuwu 生成的 32 位十六进制 ID。账号不存在返回 404，名称冲突、并发变更或轮换到其他账号返回 409，区域及凭据校验失败返回 422，存储异常返回 503。

### 查询实例和创建服务器

实例字段有 `name`、`state`、`publicIpAddress`、`privateIpAddress`、`availabilityZone`、`blueprintName`、`bundleId` 和 `instanceRef`。运行中、具备公网 IPv4 且可识别的 Linux 实例可获得绑定实例身份、名称和地址的 64 位十六进制 `instanceRef`。该字段为空时不可导入。根据权限和绑定情况，响应还可包含 `managed`、`project`、`channel`、`loginReady`。仅 `loginReady=true` 表示本次 SSH 登录验证通过。云端状态为 `running` 时仍需等待服务器初始化和登录验证。

创建选项和创建请求还要求 `release.storage.read` 与 `release.storage.deploy` 权限。创建仅限授权的已启用项目。所需 IAM 权限、主机公钥核对和私钥备份见 [AWS 账号与 Lightsail 指南](AWS_ACCOUNTS.md)。

- `GET /api/aws-accounts/{id}/lightsail/options?region={region}` 返回可用区字符串列表 `zones`、镜像列表 `blueprints`（`id`、`name`）和套餐列表 `bundles`（`id`、`name`、美元月费 `price`）。
- `POST /api/aws-accounts/{id}/lightsail/servers` 只接受下表字段。确认月费后每次提交创建一台 Ubuntu 双栈实例，服务端会复核可用区、镜像、套餐及价格。

| 字段 | 约束 |
| --- | --- |
| `region`、`zone` | 选定区域及该区域当前可用的可用区 |
| `project`、`channel` | 项目 ID 及 `stable` 或 `beta` |
| `name` | 2 至 63 位英文字母、数字或短横线，首尾须为字母或数字 |
| `blueprint`、`bundle` | 查询选项返回的镜像 ID 和套餐 ID |
| `price` | 确认时的套餐月费，JSON 数字 |
| `requestId` | 每次新建使用独立的 32 位小写十六进制随机标识 |

成功返回 202，例如 `{"name":"demo-web","region":"ap-southeast-1","status":"submitted"}`。提交成功后刷新实例列表，等待 `loginReady=true`。AWS 创建的实例会持续计费，导入、移除和部署均不负责销毁实例。

同一 AWS 账号下，原操作人复用已确认提交的请求标识和相同参数，会得到原提交结果。遇到 `409 lightsail_create_uncertain` 或响应丢失，先在原账号、区域核对实例，切勿换标识重复创建。参数冲突返回 `409 lightsail_create_conflict`，选项或价格变更返回 `409 lightsail_options_changed`，请求字段错误返回 `422 lightsail_create_invalid`，受管凭据不可用返回 `503 lightsail_credentials_unavailable`。

## 一键安装与主机复用

使用 Bearer 会话、HTTPS 或本机直连。四个接口都检查 `aws.accounts.manage`、`release.storage.read`、`release.storage.deploy` 和项目范围。[安装准备与恢复](INSTALL_ADAPTERS.md)列出了适配器、目录和权限要求。

- `POST /api/installations/plan` 接受 `accountKey, region, project, channel, version, artifact`。校验已发布制品、服务端审批、现有机器与项目占用。返回 `planId, action, instanceRef, serverName, profileName, port, healthPath`，可能附带 `notice`。预览不会创建或安装。返回 `reuse` 时指向原实例，`create` 的实例引用为空字符串。
- `POST /api/installations` 提交前述六项、原样的 `planId, action, instanceRef, serverName` 及 32 位小写十六进制 `requestId`。新建额外需要 `zone, blueprint, bundle, price, confirmBilling`，仅接受 `ubuntu_24_04` 及布尔值 true。复用时禁止携带这些字段。后台复核套餐后才创建，校验制品、执行核准的安装器并探测本机健康状态。相同操作者用相同编号及内容重试返回原任务，不同内容返回 409 `idempotency_conflict`。
- 提交和单条查询返回 `job`。用 `GET /api/installations/{jobId}?project={id}` 读取状态 `queued/running/succeeded/failed`、百分比、消息、失败码、服务器名及成功时的目标机本地地址。其他项目或不存在的任务返回 404 `install_not_found`。集合查询返回最近 100 条 `items`。
- 计划变化返回 409 `install_plan_changed`，目标或新机创建冲突返回 409 `install_target_busy`，缺少费用确认返回 422 `install_billing_required`，未核准的版本或制品返回 409 `install_artifact_unsupported`。任务执行后失败请先核对云端状态。代码入口为 `fuwu_service/api.py`、`fuwu_service/installations.py`、`fuwu_service/install_receiver.py` 和 `release_api/urls.py`。
