# Fuwu 测试说明

本文说明 Fuwu 在 Mac mini 本地开发、Pull Request、正式发布和生产升级阶段使用的测试流程。

## 1. 开发基线

开发前先从组织仓库主线获取最新代码。下面以 `codex/example-change` 为例，实际使用时替换为本次任务的分支名。个人功能分支推送到个人仓库，再向组织仓库的 `main` 提交 Pull Request。

```bash
git fetch work main
git switch --no-track -c codex/example-change work/main
```

当前仓库的远程约定如下。

```text
origin  https://github.com/shiyi-log/fuwu.git
work    https://github.com/shiyi-work/fuwu.git
```

本地开发不直接在 `main` 上提交业务代码。开始新任务前确认工作区没有未提交改动，或先将已有改动保存到独立分支或 stash。

## 2. Python 环境

项目要求 Python 3.14 和锁定依赖。使用 `uv` 管理虚拟环境和依赖。

```bash
uv sync --frozen --all-extras
```

检查当前 Python 版本和锁文件状态。

```bash
uv run --frozen python --version
uv lock --check
```

## 3. 后端测试

运行完整后端测试。

```bash
uv run --frozen --all-extras pytest -q
```

测试覆盖账号、项目、发行、对象存储、部署、安装、AWS 账号、公开下载、系统更新和 API 权限。测试使用临时数据库、内存对象存储和模拟的 SSH/AWS 边界，不等同于真实生产验收。

运行单个测试文件或用例时，可以缩小范围。

```bash
uv run --frozen --all-extras pytest -q tests/test_deployments.py
uv run --frozen --all-extras pytest -q tests/test_deployment_records.py
uv run --frozen --all-extras pytest -q tests/test_api.py::DjangoApiTests::test_auth_health_and_publish_routes
```

运行仓库来源迁移回归。测试使用临时 SQLite、内存对象存储和模拟 GitHub、SSH，覆盖权限与审计、并发读取、跨渠道多次切换、旧版下载与部署、回滚、失败重试及备份恢复。

```bash
uv run --frozen --all-extras pytest -q tests/test_api.py tests/test_release_integrity.py tests/test_migrated_release_flows.py
```

运行安装、部署和 SSH 回执的离线回归测试。

```bash
uv run --frozen --all-extras pytest -q tests/test_local_python.py tests/test_install_transport.py tests/test_ssh_deploy.py tests/test_deployment_roundtrip.py
```

这些测试用本机 Python 子进程模拟 SSH。部分 Linux 运行器依赖 `LD_LIBRARY_PATH` 加载 `libpython`。如果子进程以 127 退出且没有回执，先检查解释器能否启动。只有测试替身会补入这个变量，真实 SSH 进程仍使用受限环境。

## 4. Django 和仓库检查

轻量 HTTP 适配器与 Django 适配器共用服务边界。提交前运行 Django 检查和迁移检查。

```bash
uv run --frozen python manage.py check
uv run --frozen python manage.py makemigrations --check --dry-run
uv run --frozen python manage.py migrate --plan
python3 -m compileall -q config fuwu_service release_api manage.py scripts
python3 scripts/check_release_version.py
git diff --check
```

发行领域使用 SQLite repository 的启动时幂等建表逻辑。新增领域表时不自动生成 Django model migration，必须补充 repository 初始化、已有数据回填和回归测试。

## 5. 代理和公开下载契约

运行隔离代理检查。该检查使用临时网络、模拟 API 和临时证书，不连接生产系统。

```bash
python3 scripts/check_deployment.py
```

脚本通过 `docker cp` 复制测试文件和仓库内的 Nginx 配置，不要求 Colima 共享宿主机路径。Python 测试镜像需要 OpenSSL，临时 TLS 私钥仅保存在一次性卷内，边缘代理只读挂载。可加 `--api-image <本地测试镜像>` 检查真实 API 的临时数据库和合成制品。

公开发行接口需要分别验证 `GET` 和 `HEAD` 的状态码、响应类型、长度、缓存策略和 `X-Fuwu-SHA256`。生产域名的匿名检查只能证明当前线上入口状态，不能替代本地回归测试。

## 6. 前端测试

前端要求 Node.js 22.18.0 和 pnpm 10.33.0。首次使用或锁文件变化后安装依赖。

```bash
cd frontend
pnpm install --frozen-lockfile
```

运行 Fuwu 管理台业务测试。第一步用 ESM 和 CommonJS 分别加载 Cheerio，验证构建插件中的脚本选择、修改和 HTML 序列化，随后运行管理台 Vitest 套件。

```bash
pnpm test:fuwu
```

单独核对 HTML 依赖链时可在 `frontend` 执行 `node internal/vite-config/check-fuwu-html.mjs`。当前的 `cheerio-select` 和 `css-select` 仍会调用 `domutils.isTag`，锁定版本的补丁通过 `domhandler` 导出该函数。升级相关依赖时，应在移除补丁的干净安装上重新验证这两种加载方式和生产构建。

运行 web-antd 类型检查和生产构建。

```bash
pnpm --filter @vben/web-antd typecheck
pnpm --filter @vben/web-antd build
```

单独运行页面或 API 测试时，使用 Vitest 的源码路径。

```bash
pnpm --filter @vben/web-antd exec vitest run --dom src/views/deployments/index.test.ts
pnpm --filter @vben/web-antd exec vitest run --dom src/api/deployments.test.ts
```

### 网页登录验收

本机安装 Google Chrome 和前端依赖后，在仓库根目录构建管理台并运行以下命令。将示例端口替换为分配给本项目且空闲的本地端口。

```bash
(cd frontend && pnpm --filter @vben/web-antd build)
uv run --frozen python scripts/check_web_login.py --port 18090
```

脚本仅监听 `127.0.0.1`，启动真实 Django API 和刚构建的前端。它在临时 SQLite 数据库中创建只读测试账号和两个项目，用全新的浏览器上下文检查登录拦截、错误提示、成功登录、授权项目范围、刷新和退出，再核对服务端会话已注销。测试结束后自动关闭服务并移除临时数据。可追加 `--screenshots <目录>` 保存空表单、项目列表和退出后的页面。无需线上账号。

## 7. Pull Request 验证

提交 PR 前，至少完成以下检查。

```bash
uv run --frozen --all-extras pytest -q
uv run --frozen python manage.py check
uv run --frozen python manage.py makemigrations --check --dry-run
uv run --frozen python manage.py migrate --plan
uv lock --check
python3 scripts/check_release_version.py
python3 scripts/check_deployment.py
cd frontend
pnpm test:fuwu
pnpm --filter @vben/web-antd typecheck
pnpm --filter @vben/web-antd build
```

PR 必须等待组织仓库 CI 和 `PR Agent - Review` 完成。核对检查对应的 PR 最新提交或 GitHub 为该提交生成的测试合并结果。需要 Shiyi PR Agent 复审时，在 PR 评论中单独发送 `/review`，再确认检查结论和对应提交。

## 8. 版本发布验证

版本字段必须保持一致。至少核对以下位置。

- `pyproject.toml`
- `uv.lock`
- `frontend/apps/web-antd/package.json`
- `frontend/apps/web-antd/.env.example`
- `frontend/apps/web-antd/.env.development`
- `frontend/apps/web-antd/.env.production`
- `.env.example`
- `docker-compose.yml`
- `docs/releases/<version>.md`

版本检查命令如下。

```bash
python3 scripts/check_release_version.py
```

Fuwu 使用三段数字版本和 `vX.Y.Z` 标签。组织仓库的发行标签必须指向已合入 `shiyi-work/fuwu` 主线的精确提交。本机通过 `work/main` 核对，组织仓库的 CD 任务通过其检出目录中的 `origin/main` 核对。组织 CD 对该提交运行 CI，生成源码包、在线更新包和 `SHA256SUMS`。三个附件先上传到草稿，回读并与构建结果逐一比对，摘要通过后发布。

发布只在 `shiyi-work/fuwu` 运行。若推送标签后没有启动 CD，先核实该标签没有运行中的任务、已有发行或草稿，再从该标签手动触发 CD，`ref` 填同一标签并启用 `publish`。组织发布成功后将原始标签和已校验的附件同步到 `shiyi-log/fuwu`，核对两端版本、说明、发行状态及附件摘要。

组织仓库的所有版本共用一个发布并发组，避免多个任务同时更新 Latest。校验和发布期间不要手工更改草稿。若上传中断或回读失败，保留草稿和原始构建结果。排除网络问题后，仅重跑原工作流的发布任务。脚本核对草稿的标签、提交、标题、说明和已有附件，按已核实的草稿 ID 补传缺失文件。若发行已公开、草稿不匹配或附件校验不符，脚本会停止。不要移动标签、覆盖附件或重跑整个构建。

发布完成后下载所有正式资产并核对摘要。

```bash
gh release download vX.Y.Z --repo shiyi-work/fuwu \
  --pattern 'fuwu-*.tar.gz' \
  --pattern 'SHA256SUMS' \
  --dir /tmp/fuwu-release-check

cd /tmp/fuwu-release-check
shasum -a 256 -c SHA256SUMS
```

GitHub Release 成功不代表生产服务已经升级。Release、生产部署和生产业务验收必须分别记录。

## 9. 生产升级后的核验

生产升级使用管理台的系统更新流程。提交升级前记录当前版本、目标版本、浏览器实际加载的前端版本和关键业务基线。确认只发送一次升级请求，并始终查询同一 job ID。0.2.6 页面遇到重启期间的 502 后应自行恢复，直至成功、失败或回滚，不应再次提交升级。若生产未出现 502，单独记录隔离测试与线上实际观测结果。

从 0.2.6 升级到 0.2.7 时，使用全新浏览器会话直接加载生产站点。将首页与系统更新脚本的响应摘要和 0.2.6 正式包对照。不预载新版前端，不拦截请求或模拟响应。确认升级后保持同一标签页打开，期间不刷新、不点击查询。用浏览器和代理日志核对提交次数、同一任务的查询状态码及时间。只有实际观察到任务查询返回 502、随后自行返回 200 并显示成功，才能记为本次生产 502 恢复通过。另开全新会话验证未登录访问、登录、项目列表与版本。

从 0.2.8 升至 0.2.9 时，沿用以上直接加载和只提交一次的约束。启动前不要预先打开退出确认框。任务成功后在原标签页点击「退出登录」，确认原版按钮脚本首次按需加载返回 200 且摘要与 0.2.8 正式包一致。核对退出请求、登录表单、再次登录和项目列表。检查整个过程的页面加载次数，单独用新窗口验证新版入口与配置。

```bash
uv run --frozen --all-extras pytest -q tests/test_update_bundle.py tests/test_system_update.py
```

从 0.2.9 升级到 0.3.0 时，直接使用生产页面，不预载新版、不拦截请求，也不提前打开退出框。记录同一任务的提交次数、真实响应序列、重试间隔和终态。原标签页从升级到退出再登录全程仅加载一份文档。另开窗口核对新版入口与身份。

静态资源按相对路径与 SHA-256 比对，不能仅凭总文件数判断。校验三个正式包后按以下步骤检查。

1. 将 0.2.8 的指纹资源与 0.2.9 的 `frontendAssets` 比对，确定后者专为 0.2.8 额外保留的文件。
2. 确认 0.3.0 的指纹文件恰好为 0.3.0 和 0.2.9 两份本代索引的并集。相同路径必须内容一致。剔除本版重新使用的文件后，前一步的旧文件均应从活动目录消失。首页和固定配置以新版为准。
3. 枚举生产活动静态目录，检查缺失、多余及摘要不符的文件。原标签页退出时应首次成功加载 0.2.9 的按钮脚本。验收结束后再单独检查一个已淘汰的 0.2.8 脚本地址，区分主动验证产生的 404 和用户操作期间的加载错误。保留用于恢复的历史版本目录。

从 0.3.0 升级至 0.3.1 时，保留原标签页，直接通过生产管理台提交一次。记录实际响应序列，同一任务出现连续 502 后自行返回 200 且成功才算本轮连续中断验收通过。分别验证原页面及未刷新的 0.2.9 页面退出和重新登录。此前保留的标签页若已关闭，必须区分真实原页面与按正式包重建的旧页面。后者要在升级前打开，核对入口和脚本摘要，升级后首次使用未加载的按钮脚本，检查历史响应标记、原始摘要及页面文档加载次数。

对照当前及上一个原始构建与更新包，枚举活动静态目录。更早版本的独有文件不得复制进去。保留的历史资源可按需返回，缺少本代索引或校验失败时应返回 404。手工补登记使用隔离数据库验证写入、重复提交、权限范围、UTC 日期筛选和不触发部署。在生产只检查表单、数据查询与既有记录，实际补录业务数据需有明确的部署事实。

在仓库根目录执行以下测试，覆盖连续断连、等待时间上限、刷新恢复、页面卸载和提交超时。

```bash
(cd frontend && pnpm --filter @vben/web-antd exec vitest run --dom src/views/system-update/index.test.ts src/api/request.test.ts)
```

升级成功至少核对以下内容。

```bash
curl -fsS https://fuwu.ylwg.me/healthz
```

还要确认：

- `healthz` 返回目标版本
- 服务进程处于 active 状态
- `current` 链接指向目标版本目录
- updater 任务为 `succeeded` 且进度为 100
- 关键登录和项目读取接口正常
- SQLite 完整性和备份结果正常
- 目标版本的部署记录表可以读取

健康检查通过只代表服务就绪。它不能单独证明所有业务流程和外部依赖都已验收。

## 10. 失败处理

- 测试失败时保留完整错误输出，先区分代码失败、环境依赖失败和外部服务失败。
- 发布任务超时先查询原任务、当前版本、`current` 链接和服务日志，再决定是否继续。
- 生产升级结果不明确时停止后续写操作，不重复提交更新任务。
- 数据库迁移或对象存储状态不明确时，先保留当前版本和备份，不执行强制覆盖。
- 生产回退必须使用已验证的旧版本和明确的恢复路径，并重新执行同一套健康和业务核验。

测试输出、日志和文档中不得出现密码、Bearer Token、Cookie、AWS 密钥、SSH 私钥或完整的敏感连接信息。
