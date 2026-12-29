# 版本记录

托管项目发行版本使用无前导零的三段 SemVer 数字，每段可包含多位数字，例如 `1.0.14`；Git 标签在数字版本前加 `v`。Fuwu 自身版本沿用单数字进位序列：某段到达 9 后向左进位并将低位归零，例如 `0.0.9` 的下一版为 `0.1.0`、`0.9.9` 的下一版为 `1.0.0`；该序列不使用 `0.0.10`。

## 版本一览

| 版本 | 源码状态 | 日期 | 数据迁移 | API 兼容性 | 验证状态 |
| --- | --- | --- | --- | --- | --- |
| `0.0.1` | 已进入当前历史 | 待核实 | SQLite 首次建表；无跨库迁移 | 初始项目、发行、制品、渠道与 latest 接口 | 不将当前候选测试追溯为该版独立验收 |
| `0.0.2` | 本地标签 `v0.0.2` 与远端 Release 存在；远端历史及说明清理待完成 | 2026-10-20 | SQLite 表初始化幂等；未声明向 MySQL/Redis 迁移 | 增加账号、项目范围、项目导航、日志和服务设置；保持既有 v1 manifest 字段 | Release/PR 元数据只读复核完成；远端资料替换与标签工作流检查待完成 |
| `0.0.3` | GitHub Release 已发布；`v0.0.3` 固定提交 `566603e` | 2026-10-21 | 保持 SQLite；无生产数据迁移声明 | 增加系统设置中的托管存储配置及项目构建说明；发行读取和 v1 manifest 保持兼容 | GitHub Actions 和 CD 发布工作流全部通过；本机无缓存 Docker 构建、Compose 健康、API 和登录/访问验证通过；云端主机部署、外部存储和生产环境未由此证明 |
| `0.0.4` | GitHub Release 已发布；`v0.0.4` 固定提交 `cfc2de2` | 2026-10-21 | 保持 SQLite；无生产数据迁移声明 | 增加 GitHub 项目授权、远端 Release staging、根目录配置初始化和成员管理界面；保持既有发布与 v1 manifest 兼容 | 102 项 pytest、80 项子测试、Django/迁移、编译、前端 typecheck/build、CI/CD、Release 资产和源码归档校验通过；真实私有 PAT、对象存储、云端部署和生产验收不由此版本自动证明 |
| `0.0.6` | 当前候选工作树；本轮准备创建正式标签与 Release | 2026-10-24 | 保持 SQLite；无数据迁移 | 将 GitHub 授权统一为 `/api/settings/github-authorization` 全局接口；增加 Heyue Python/shell Bootstrap；远端 staging、publish 和 v1 manifest 字段保持兼容 | 本地 `126 passed`、92 subtests、Django check、`uv build`、Bootstrap 编译和远端 8088/Bootstrap 只读验收通过；Heyue `v1.0.5` 发布与 stable 指针由联合发布流程单独记录 |
| `0.0.7` | GitHub Release 已发布；标签固定 `4844ae4` | 2026-10-24 | 保持 SQLite；无数据迁移 | Heyue Bootstrap 强绑定 stable 指针与不可变 manifest，并固定传入已核验版本和交互模式；stable/latest 指针保持兼容 | 本地 `127 passed`、92 subtests、Django check、`uv lock --check`、`uv build`、嵌入 Python/Shell 语法和 argv 回归通过；远端 8088 健康、8000 未监听、真实 Bootstrap `--help` 通过；Heyue stable 保持 `v1.0.4` |
| `0.0.8` | GitHub Release 已发布；标签固定 `468972d` | 2026-10-25 | 保持 SQLite；无数据迁移 | Heyue Shell Bootstrap 将 Python 主体写入受保护临时文件后启动，交互安装器继承调用端 TTY；stable/latest、匿名下载和固定安装 argv 契约保持兼容 | 本地 `133 passed`、94 subtests、Django check、`uv lock --check`、`uv build`、Shell/Python 编译和 PTY 回归通过；生产 revision `468972d`、8088 健康 200、线上 Bootstrap 摘要读回通过；Heyue 测试服务器修复后完整安装待复验 |
| `0.0.9` | GitHub Release 与生产部署已完成；生产 revision `6271b07` | 2026-11-10 | 保持 SQLite；无数据迁移 | 托管项目发行版本接受完整三段 SemVer；latest GitHub Release 改为 `release.storage.read` 只读权限；新增受 `release.storage.publish` 保护的 `/api/release-storage/sync-latest`，自动发现、暂存、校验并发布新正式版，避免降级和同版本覆盖 | 后端 `139 passed`、96 subtests，Django check、迁移漂移检查、前端 focused Vitest `28 passed`、typecheck 和生产构建通过；本地内存存储真实自动发布与制品 SHA256 校验通过；生产健康检查通过，但生产自动同步写入验收待完成 |
| `0.1.0` | GitHub Release 已发布；标签/原生产提交 `3172ed1` | 2026-11-16 | SQLite 幂等增加三张恢复表，原有业务记录保持；旧代码对加表库回退兼容已演练 | 核心拆分兼容旧导入；增加邮箱恢复，代理 HTTPS 判定收紧；发行及匿名下载契约兼容 | 后端167、前端73、CI/CD、真实S3隔离发布回退、生产升级与公网资产摘要通过；SMTP未配置，真实邮件投递待验收 |
| `0.1.1` | 正式 Release 已发布；标签固定 `ab52d74fe79234944136b7d4ef7bdd7f12485c96`；首次生产 bootstrap 完成后已在线升级至 `0.1.2` | 2026-11-23 | 无 schema 迁移；更新前使用 SQLite backup API 创建一致性快照 | 新增受权限保护的自更新检查、安装任务、状态查询、systemd 重启、版本健康检查与失败回滚；既有发行管理 API 保持兼容 | 后端188/158 subtests、前端82/typecheck/build、精确提交 CI/CD 及正式源码/更新包摘要通过；首次 bootstrap 与后续管理台 `0.1.1 → 0.1.2` 成功任务分别验收；生产未故障注入验证自动回滚 |
| `0.1.2` | GitHub Latest Release 已发布；标签与生产 revision 为 `bcec84936ba147d0ac4ded6ccc1f5d0e98d561b6`；管理台实际在线更新成功 | 2026-11-23 | 无 schema 迁移 | 配置 `FUWU_INSTALL_ROOT` 时，默认配置及相对 GitHub 凭据路径以稳定安装根解析；显式覆盖优先级、现有 API 和更新包格式保持兼容 | 本地后端193/158 subtests、前端82/typecheck/build、Django/迁移/版本/锁文件/编译、精确提交 CI/CD 和正式资产摘要通过；生产任务 succeeded/100%，健康版本、静态文件、数据库/备份完整性、配置保持与刷新恢复均读回通过 |
| `0.1.3` | 准备发布；当前工作树候选 | 2026-11-27 | 无 schema 迁移 | 增加 SMTP 自动检测工具、完善 SMTP 文档；新增受控降级版本列表端点；强制更新深层依赖修复安全漏洞；既有 API 保持兼容 | 待验证 |
| `0.1.4` | 已发布，标签固定 `86da729` | 2026-12-10 | 无 schema 迁移 | Fuwu 服务端每 5 分钟检查全部启用项目，按版本顺序同步正式发行到 stable；保留现有 API | 回归覆盖分页、数字排序、失败重试和浏览器只读检查；线上验收随升级记录 |
| `0.1.5` | 已发布 `v0.1.5` | 2026-12-15 | 自动新增 SQLite 部署表和索引 | 增加部署接口和发行元数据查询选项，兼容现有客户端 | 本地模拟 SSH、目标机接收器及管理端测试，真实主机验收另行执行 |
| `0.1.6` | 已发布并升级生产后台 `v0.1.6` | 2026-12-15 | 无数据库迁移，独立账号文件 | 新增 AWS 账号及实例只读查询接口 | 本地模拟 AWS，真实账号另行验收 |
| `0.1.7` | 已发布 `v0.1.7` | 2026-12-15 | 启动时新增 SQLite 的 lightsail_targets 表 | 增加服务器创建、导入、移除和 SSH 探测，保留静态清单 | 本地回归和隔离的真实 Lightsail 实例交付 |
| `0.1.8` | 发行标签 `v0.1.8` | 2026-12-16 | 无新增迁移，需持久化任务目录 | 同步改为 202 及任务查询，新增运行状态和公开 HEAD | 本地前后端、构建与隔离代理通过 |
| `0.1.9` | 发行标签 `v0.1.9` | 2026-12-18 | 启动时幂等增加 `installation_jobs` 表及索引 | 增加一键安装计划、主机复用、计费确认、安装任务和受审批规则约束的目标机接收器；既有部署与发行 API 保持兼容 | 后端 360 passed、494 subtests、前端 203 passed、typecheck/build 通过；真实 Lightsail 验收与正式 CI/CD、Release 资产分别记录 |
| `0.2.0` | 发行标签 `v0.2.0` | 2026-12-18 | 无新增数据库迁移；已有内存发行对象须在重启前迁移和校验 | 管理员读取设置时新增 `storage.destinationLocked`，保留原 S3 目标的凭据轮换 | 回归覆盖 Endpoint 填写、锁定状态、重复提交、凭据清空和错误提示 |
| `0.2.1` | 发行标签 `v0.2.1` | 2026-12-18 | 无数据库迁移；不改变现有存储对象 | 对象存储拒绝 AWS 中国区 `cn-*`，Lightsail 区域与部署接口保持兼容 | [正式发行](https://github.com/shiyi-log/fuwu/releases/tag/v0.2.1) |
| `0.2.2` | 补丁版本 `v0.2.2` | 2026-12-18 | 无新增数据库迁移，旧中国区目标须在升级前处理 | 区域及显式 Endpoint 均受中国区限制，未锁定表单可直接纠正输入 | 见[发行说明](releases/0.2.2.md)中的升级核对项 |
| `0.2.3` | 已发布 `v0.2.3` | 2026-12-19 | SQLite 启动时新增 `deployment_records` 表与索引，并回填现有部署任务 | 新增 beta 项目部署记录查询；其他发行和安装接口保持兼容 | 合并提交 `20936ed`；CD run `50487282668` 成功；源码包、更新包 SHA-256 与 `SHA256SUMS` 一致 |
| `0.2.4` | 已发布 `v0.2.4` | 2026-12-20（UTC） | 无数据迁移，旧安装首次切换需宿主操作 | 完善登录、重登和项目权限初始化，系统更新改用组织仓库，API 字段兼容 | 提交 `a62e6f3`，CD、制品校验、生产升级和线上 Chrome 登录验收通过 |
| `0.2.5` | 已发布 `v0.2.5` | 2026-12-20（UTC） | 无数据库迁移 | 改善托管环境下连续在线升级的兼容性，API 不变 | 提交 `6fc33b0`，管理台在线升级、自动备份恢复和网页登录验收通过 |
| `0.2.6` | 已发布 `v0.2.6` | 2026-12-20（UTC） | 无数据库迁移 | 管理台自动恢复任务查询，API 不变 | 提交 `cc78ecc`，生产重启时自动恢复原任务，升级后登录通过 |
| `0.2.7` | 已发布 `v0.2.7` | 2026-12-21（UTC） | 无数据库迁移 | 沿用 0.2.6 的系统更新接口与重试逻辑 | 提交 `3fe0beb`，线上旧版管理台 502 自动恢复和新版网页登录通过，旧页面退出限制见台账 |
| `0.2.8` | 已发布 `v0.2.8` | 2026-12-21（UTC） | 无数据库结构变更 | 增加指定公开仓库匿名读取，HTTP 接口不变 | 提交 `680ae78`，生产升级、备份验证及 Bot 组织版同步通过 |
| `0.2.9` | 已发布 `v0.2.9` | 2026-12-21（UTC） | 无数据库迁移 | 兼容前一版指纹资源，API 不变 | 提交 `57b5aa9`，生产 502 自动恢复、原标签页退出和重新登录均通过 |
| `0.3.0` | 已发布 `v0.3.0` | 2026-12-21（UTC） | 无数据库迁移 | 沿用认证、系统更新 API 和本代资源索引 | 提交 `3124c72`，连续两次 502 后自动恢复，原标签页重新登录及上一版资源保留验收通过 |
| `0.3.1` | 发行候选 `v0.3.1` | 2026-12-21（UTC） | 启动时幂等新增手工登记表 | 部署记录新增可选合并查询和手工登记，原查询默认行为不变 | 本地补登记写入与回查通过，生产待验收 |
| `0.3.2` | [已发布 `v0.3.2`](https://github.com/shiyi-work/fuwu/releases/tag/v0.3.2) | 2026-12-21（UTC） | 无数据库结构迁移，仓库迁移接口仅允许空发行历史项目 | Heyue 组织仓库、匿名引导和受保护的项目仓库迁移接口 | 发行提交 `8d61cc1`，本次升级前的实际生产版本 |
| `0.3.3` | [已发布 `v0.3.3`](https://github.com/shiyi-work/fuwu/releases/tag/v0.3.3) | 2026-12-26（UTC） | 无数据库迁移 | 管理台沿用原有 API 和项目地址 | 发行提交 `9fd9773`，本次生产升级跳过该版本 |
| `0.3.4` | [已发布并部署 `v0.3.4`](https://github.com/shiyi-work/fuwu/releases/tag/v0.3.4) | 2026-12-26（UTC） | 已自动补建日志时间索引 | API 兼容 | `a62b399`，管理台升级及业务验收通过。历史资源修复后，两组重建旧页补测通过。 |
| `0.3.5` | [已发布并部署 `v0.3.5`](https://github.com/shiyi-work/fuwu/releases/tag/v0.3.5) | 2026-12-27（UTC） | 已自动补建 3 个 SQLite 索引 | 保持发行和状态接口兼容 | `7de390d`，隔离旧库升级、重复初始化和旧版读回通过。12 月 28 日完成生产验收。 |
| `0.3.6` | [已发布 `v0.3.6`](https://github.com/shiyi-work/fuwu/releases/tag/v0.3.6) | 2026-12-29（UTC） | 无数据库迁移 | API 不变 | 发行提交 `ddc2a30`，备份恢复及三种告警验收见[项目台账](../PROJECT_LEDGER.md#fuwu-生产-s3-备份告警与验收)。 |
| `0.3.7` | [发行说明](releases/0.3.7.md) | 2026-12-29（UTC） | 启动时幂等增建历史来源绑定表 | 仓库迁移接口新增可选布尔字段 `preserve_history` | 已验证历史读取、下载、模拟部署、回滚和失败恢复。生产升级与来源切换需单独验收。 |

## 0.3.7 保留发行历史的仓库迁移（2026-12-29 UTC）

- [PR #32](https://github.com/shiyi-work/fuwu/pull/32) 支持按版本固定已验证的来源，新发行只接受当前登记仓库。空历史请求仍可沿用原字段，迁移统一要求全项目管理范围。
- 切换仓库不会改写历史制品。涉及多来源记录时，程序回退和渠道回滚需分别评估，见 [0.3.7 发行说明](releases/0.3.7.md)。

## 0.3.6 备份运维记录与发行校验（2026-12-29 UTC）

- 源码包补充生产升级、S3 备份保留与恢复、告警收件和复位的验收记录。在线更新包不安装这些运维配置。
- 组织仓库核对草稿附件后发布。镜像同步原始标签和附件，标签同步不再触发第二次构建。详见 [v0.3.6 发行说明](releases/0.3.6.md)。

## 0.3.5 批量读取发行记录和任务状态（2026-12-27 UTC）

- 发行列表批量读取渠道指针与制品，任务摘要只读取一次最近的审计记录。保留项目内同一发布时间的版本顺序、任务失败信息及历史空值。
- 交互式 SMTP 检查与自动测试分开执行。验收命令见[测试说明](TESTING.md)，数据库索引和回退注意事项见 [v0.3.5 发行说明](releases/0.3.5.md)。
- 2026-12-28（UTC），生产从 `0.3.4` 在线升级到 `0.3.5`。三份数据库快照均已隔离恢复，升级前后 24 种查询组合的结果一致。服务重启时两次轮询返回 502，原页面自动读回成功。登录、发行管理和双域名下载的实测结果及限制见[项目台账](../PROJECT_LEDGER.md#fuwu-035-生产升级与验收)。

## 0.3.4 运营日志索引、项目接入和前端依赖（2026-12-26 UTC）

- [发行说明](releases/0.3.4.md)列出升级和回退注意事项。[项目接入指南](PROJECT_INTEGRATION.md)包含稳定版同步、任务恢复和制品校验示例。
- 运行 `uv run --frozen --all-extras pytest -q tests/test_administration.py tests/test_management_api.py` 验证已有库补建索引、保留期边界和日志接口。
- 按[前端测试说明](TESTING.md#6-前端测试)检查锁定依赖、构建插件、管理台和生产构建。个人仓库的 11 条目标依赖告警均已修复。

### 生产升级与旧页面兼容

[组织 PR #23](https://github.com/shiyi-work/fuwu/pull/23) 合并到 `a62b399d2b876aa26efcfecf43cc115f779d0238`，[正式 CD](https://github.com/shiyi-work/fuwu/actions/runs/51927581357) 七项通过。生产从管理台一次提交 `0.3.2 → 0.3.4`，重启时同一任务连续两次返回 502，约 3.36 秒后自动读回成功。安装文件、SQLite、备份恢复、日志时间索引、登录、发行管理及双域名下载均已核验。

原标签页随后请求旧按钮脚本时遇到 404，刷新后进入新版。两个站点按[历史资源兼容说明](DEPLOYMENT.md#031-托管站点旧标签页兼容)调整 Nginx，分别验证 98 个旧版独有资源。使用正式包重建的两组旧页面分别直接退出、取消新版提示后退出，均在同一文档内完成重新登录。原升级页的首次失败与补测结论分开记录。详细时间、验证范围和限制见[项目台账](../PROJECT_LEDGER.md#fuwu-034-生产升级与验收)。本次补测与文档更新没有回滚生产或创建新版本。

## 0.3.3 项目导航与管理台（2026-12-26 UTC）

- [发行说明](releases/0.3.3.md)和[管理台信息架构](FRONTEND_INFORMATION_ARCHITECTURE.md)列出了项目工作区、服务器部署、系统设置与账号权限的变化。项目注册入口要求全项目范围，后端授权规则不变。
- 沿用 0.3.2 的数据结构、API、更新包和静态资源兼容机制。无需执行数据库迁移。
- 按[发布前检查](TESTING.md#7-pull-request-验证)运行测试。另用 `uv run --frozen --all-extras pytest -q tests/test_update_bundle.py tests/test_system_update.py` 验证更新器，用 `uv run --frozen python scripts/check_web_login.py --port 0` 在回环地址验证登录与退出。
- 本地验证见[项目台账](../PROJECT_LEDGER.md)。正式发布以组织仓库的标签、CD 结果和 Release 资产为准。生产升级及外部服务验收单独记录。

## 0.3.2 Heyue 组织发行源迁移（2026-12-21 UTC）

- Heyue 安装引导和默认授权检查切换为 `shiyi-work/heyue`。普通项目编辑仍不能修改仓库绑定。
- 新增 `POST /api/projects/{id}/repository-migration`，要求超级管理员、安全连接和全项目范围，并拒绝已有发行或 stable 指针的项目。
- 生产迁移前应备份 SQLite、配置和当前版本目录，先验证组织仓库读取权限，再执行迁移、定向同步和公开下载复测。

## 0.3.1 跨版本标签页兼容与手工补登记（2026-12-21 UTC）

- 见[发行说明](releases/0.3.1.md)及[部署说明](DEPLOYMENT.md#031-托管站点旧标签页兼容)。旧页面兼容依赖历史目录及本代索引。保留已有自动部署记录，回退时无需删表。
- 运行 `uv run --frozen --all-extras pytest -q tests/test_historical_assets.py tests/test_manual_deployment.py tests/test_deployment_records.py`。生产结果单独记录在[台账](../PROJECT_LEDGER.md)。

## 0.3.0 验证跨版本静态资源淘汰（2026-12-21 UTC）

- 已从生产 0.2.9 管理台升级至[正式版 0.3.0](https://github.com/shiyi-work/fuwu/releases/tag/v0.3.0)，活动静态目录保持 228 个文件，0.2.8 独有的 96 个兼容文件全部淘汰。
- 从 0.2.9 进位至 0.3.0，沿用前一版引入的兼容逻辑。运行 `uv run --frozen --all-extras pytest -q tests/test_update_bundle.py tests/test_system_update.py`，核对两次打包产生的索引和目录。
- [发行说明](releases/0.3.0.md)介绍升级和兼容范围。正式包与生产目录的核对方法见[测试说明](TESTING.md#9-生产升级后的核验)，结果记录在[项目台账](../PROJECT_LEDGER.md)。

## 0.2.9 在线升级后保留上一版静态资源（2026-12-21 UTC）

- 生产从 0.2.8 升级至[正式版 0.2.9](https://github.com/shiyi-work/fuwu/releases/tag/v0.2.9)。真实 502 后自动恢复，原标签页无需刷新即可加载旧按钮脚本、退出并重新登录。
- 修复旧标签页打开退出确认框时按需脚本返回 404 的问题。更新清单新增可选字段 `frontendAssets`，旧版更新器仍按原契约验证，服务和数据库不需要迁移。
- 运行 `uv run --frozen --all-extras pytest -q tests/test_update_bundle.py tests/test_system_update.py`，再依照[部署说明](DEPLOYMENT.md#fuwu-在线更新包)校验更新包。[发行说明](releases/0.2.9.md)说明兼容范围，线上结果见[项目台账](../PROJECT_LEDGER.md)。

## 0.2.8 指定公开仓库匿名读取（2026-12-21 UTC）

- 服务器按登记仓库名选择匿名读取或使用既有授权，支持同一轮同步中的不同仓库。Fuwu 升级本身不改变全局凭据、更新包和渠道指针的数据格式。随后单独迁移了 Bot 发行源，并将该项目的 stable 指针切换至组织版 2.6.7。
- 生产已从 0.2.7 升至 0.2.8，完成指定公开仓库读取、版本同步和其他项目配置核对。详见[项目台账](../PROJECT_LEDGER.md)。
- [发行说明](releases/0.2.8.md)记录配置和回退。移除指定项目的环境变量条目并重启可恢复此前的授权方式。

## 0.2.7 从线上 0.2.6 管理台连续升级（2026-12-21 UTC）

- [发行说明](releases/0.2.7.md)提供从 0.2.6 在线升级的操作步骤。使用 `python3 scripts/check_release_version.py` 和 `uv lock --check` 核对发行版本与锁文件。
- 直接通过线上 0.2.6 管理台升级至[正式版 v0.2.7](https://github.com/shiyi-work/fuwu/releases/tag/v0.2.7)。重启期间任务查询出现 502，1.172 秒后自动返回成功。全程未预载、拦截、手动刷新或重新查询。新会话登录与旧页面退出限制见[项目台账](../PROJECT_LEDGER.md)。

## 0.2.6 系统更新任务自动恢复（2026-12-20 UTC）

- [正式版](https://github.com/shiyi-work/fuwu/releases/tag/v0.2.6) 发布后，于 2026-12-21 UTC 从 0.2.5 在线升级。使用已校验的新版前端连接生产服务，真实 502 后自动恢复至成功。验收范围和时间见[项目台账](../PROJECT_LEDGER.md)。
- 只对状态和版本查询进行退避重试。保留原任务进度，刷新后按已保存的任务 ID 继续跟踪。详见[发行说明](releases/0.2.6.md)和[验收说明](TESTING.md#9-生产升级后的核验)。

## 0.2.5 连续在线升级（2026-12-20 UTC）

- 修复托管虚拟环境中 `uv` 锁文件的写权限影响下一次升级预检的问题，保留完整目录保护。版本标签、更新包格式和系统更新 API 不变。
- [正式版 v0.2.5](https://github.com/shiyi-work/fuwu/releases/tag/v0.2.5) 通过[管理台在线更新](DEPLOYMENT.md#fuwu-在线更新包)从 0.2.4 升级。更新器与管理接口 51 项测试通过。自动下载、制品校验、备份、切换重启和新会话登录的验收结果见[项目台账](../PROJECT_LEDGER.md)。

## 0.2.4 网页登录与更新来源（2026-12-20 UTC）

- [版本 v0.2.4](https://github.com/shiyi-work/fuwu/releases/tag/v0.2.4) 对应[发行提交](https://github.com/shiyi-work/fuwu/commit/a62e6f33d447486f6d763e777a234565d2fa5696)。[CD](https://github.com/shiyi-work/fuwu/actions/runs/50690791155) 和生产验收已完成，资产摘要和验收范围见[项目台账](../PROJECT_LEDGER.md)。
- 登录支持慢响应、重复提交保护和旧接口回退。重新认证后重建项目菜单，保留当前页面查询参数及锚点。
- 系统更新从组织仓库读取最新正式版、标签和制品，管理台显示同一来源的链接。0.2.3 及更早版本迁移见[部署说明](DEPLOYMENT.md#fuwu-在线更新包)。
- 验证使用 `python3 scripts/check_release_version.py`、`uv run --frozen --all-extras pytest -q`、前端 `pnpm test:fuwu`、类型检查、生产构建及[网页登录验收](TESTING.md#网页登录验收)。

## 0.2.3 项目部署记录和安装恢复（2026-12-19）

- 修复安装中断后的目标占用判断，收紧安装脚本、接收器路径和机器锁边界；忽略不符合 Fuwu 数字版本契约的 GitHub Release 标签。
- 新增 `deployment_records` SQLite 表与 `GET /api/deployment-records`，按 `jobId` 幂等更新，并回填既有部署任务。服务端日期字段按 UTC 记录。
- “每日测试版部署”表展示 beta 成功记录，可按项目和 UTC 日期范围筛选。数据不会自动轮询，部署完成后可手动刷新。
- 服务器部署页增加跳转至 AWS 账号页的“创建服务器”入口。创建实例仍须人工核对套餐并确认费用。
- 该版本候选没有 Django model 迁移。生产升级会由仓库启动时幂等创建领域 SQLite 表并回填记录。
- PR [#15](https://github.com/shiyi-log/fuwu/pull/15) 已合并，版本元数据 PR [#16](https://github.com/shiyi-log/fuwu/pull/16) 已合并。正式标签 `v0.2.3` 指向 `20936ed4344037351f87436f1dd8a1e4150610ff`；[CD run 50487282668](https://github.com/shiyi-log/fuwu/actions/runs/50487282668) 全部成功，正式 [GitHub Release](https://github.com/shiyi-log/fuwu/releases/tag/v0.2.3) 已发布。
- 源码包 `fuwu-20936ed4344037351f87436f1dd8a1e4150610ff.tar.gz` SHA-256 为 `930104201c7a1f7c319f5cd30c87b30e24ab182a16dc2f6ced62ed0c16f87c27`；更新包 `fuwu-update-0.2.3.tar.gz` SHA-256 为 `f6b35fb90044d409f221e0891b3b786eb868300624f0d7960ea656d66bc4fa48`。从 Release 下载两个附件并按 `SHA256SUMS` 验证通过。
- 正式 CD 不会部署生产服务。本次没有执行 AWS 计费实例创建、Fuwu 生产部署或生产数据写入；生产升级和上线后部署表读回仍需单独执行。

## 0.2.2 对象存储区域和 Endpoint 校验（2026-12-18）

- 修复设置页输入 `cn-` 后无法修改区域的问题。区域限制覆盖大小写、首尾空白和显式中国区 Endpoint，适用于环境变量与托管配置。
- 本版不调整 Lightsail 区域。升级前请按[部署说明](DEPLOYMENT.md#s3-兼容存储)核对旧配置。

## 0.2.1 禁用 AWS 中国区对象存储（2026-12-18）

- 对象存储配置和 S3 驱动在生成 Endpoint 或发出请求前拒绝所有 `cn-` 区域。
- 设置页对中国区显示不可用提示并禁止保存，普通 AWS 区域继续使用原有 Endpoint 规则。
- Lightsail 已有商用区域白名单不变。升级不执行数据库迁移或存储迁移。

## 0.2.0 对象存储设置与锁定提示（2026-12-18）

- 对象存储表单区分配置错误、目标锁定和凭据不可用。已有发行记录或指针时禁用目标编辑，保存时在写锁内再次校验。
- 升级不会自动迁移存储对象。内存存储实例请按[发行说明](releases/0.2.0.md)先备份、迁移并校验，再重启升级。

## 0.1.9 一键安装与主机复用（2026-12-18）

- [发行说明](releases/0.1.9.md)列出安装计划、审批规则、接收器回执、升级备份和 API 变化。安装任务可能产生新的 AWS 计费，提交前必须确认实时套餐和月费。
- 本地运行 `uv run --frozen pytest -q`、`uv run --frozen python manage.py check`、`makemigrations --check --dry-run` 和 `migrate --plan`。前端运行 `pnpm test:fuwu`、`pnpm --filter @vben/web-antd typecheck` 和 `pnpm --filter @vben/web-antd build`。

## 0.1.8 运行状态和后台发行同步（2026-12-16）

- [发行说明](releases/0.1.8.md)列出会话时间、同步客户端适配与升级要求。回退应用时前后端应一起切回，先确认没有正在执行的任务。应用回退不撤销已完成的发行。
- 本地运行 `uv run --frozen pytest -q`、`uv run --frozen python manage.py check`、`makemigrations --check --dry-run` 和 `migrate --plan`。前端运行 `pnpm test:fuwu`、共享表单测试、`pnpm --filter @vben/web-antd typecheck` 和 `pnpm --filter @vben/web-antd build`。本地结果与外部验证范围见项目台账。

## 0.1.7 Lightsail 服务器与部署目标（2026-12-15）

- 新增 Ubuntu 服务器创建、按实例保存 SSH 凭据、可信主机校验与部署导入。选择发行后继续走手工确认、校验和部署历史。详见[发行说明](releases/0.1.7.md)。
- 运行 `uv run --frozen --all-extras pytest -q`、Django 系统检查、迁移检查和 `pnpm test:fuwu`，再进行 web-antd 类型检查和构建。真实部署与正式发布、生产升级分别验收。

## 0.1.6 AWS 账号管理（2026-12-15）

- 新增多账号管理、STS 身份验证和 Lightsail 区域实例查询。详见[版本说明](releases/0.1.6.md)和[配置指南](AWS_ACCOUNTS.md)。

## 0.1.5 手动部署发行到 SSH 服务器（2026-12-15）

- 基于 `v0.1.4` 的定时发行同步流程，新增独立的服务器部署权限、项目和渠道绑定、制品验证、目标互斥及部署历史。关闭共享发行仓库连接的 SQLite 语句缓存，避免跨线程取行异常。
- 升级前备份数据库。服务端启动时自动建表，无需手动迁移。详见[版本说明](releases/0.1.5.md)和[目标机安装指南](SSH_DEPLOYMENT.md)。
- 验证命令包括 `uv run --frozen --all-extras pytest -q`、Django 系统检查、`pnpm test:fuwu`、`pnpm --filter @vben/web-antd typecheck` 和 `pnpm --filter @vben/web-antd build`。正式制品由版本标签工作流构建，真实主机和生产升级需独立验收。

## 0.1.3 SMTP 工具与依赖安全更新（2026-11-27）

- 新增 `scripts/detect_smtp_config.py` 自动检测工具，支持 30+ 邮箱服务商（QQ、163、Gmail、Outlook、企业邮箱等），自动生成 `.env` 配置格式。
- 完善 `docs/SMTP_GUIDE.md`，增加配置示例、测试工具和故障排除指南。
- 新增 `/api/downloads/{project}/versions.json` 端点，列出已发布稳定版本供受控降级选择。
- 使用 pnpm overrides 强制更新深层依赖：node-forge (1.4.0 → 1.4.4), vue-i18n (11.4.4 → 11.4.24), minimatch (→ 11.0.9), glob (→ 14.0.6), qs (→ 6.17.1), follow-redirects (→ 1.16.3)，happy-dom (20.9.0 → 21.0.4)。
- Python 依赖更新：Django (6.0.9 → 6.0.10), asgiref (3.12.1 → 3.13.0), pytest (9.1.1 → 9.2.0) 等。
- 无数据库 schema 迁移；API 与 0.1.2 保持兼容。
- 本地验证：后端 193 passed/158 subtests（SMTP 配置测试、公开版本端点测试）、前端 391 passed（42 个测试文件）均通过。

## 0.1.2 配置路径兼容修正正式发行（2026-11-23）

- 配置 `FUWU_INSTALL_ROOT` 的直接运行部署将默认 `fuwu.config.json` 和相对 GitHub 凭据路径解析到稳定安装根，避免 `current` 切换后误读新版本目录。
- 显式 `FUWU_CONFIG_FILE`、`FUWU_GITHUB_CREDENTIALS_FILE` 继续优先；未配置安装根时保持本地源码根路径行为。
- 无数据库 schema 迁移；API 与 0.1.1 更新包格式保持兼容。
- 正式标签固定 `bcec84936ba147d0ac4ded6ccc1f5d0e98d561b6`；[CI 45173550490](https://github.com/shiyi-log/fuwu/actions/runs/45173550490)、[CD 45174683717](https://github.com/shiyi-log/fuwu/actions/runs/45174683717) 均成功，[v0.1.2](https://github.com/shiyi-log/fuwu/releases/tag/v0.1.2) 已为最新正式 Release。源码包和完整更新包按正式 `SHA256SUMS` 在本地独立校验通过。
- 本地后端 `193 passed`、158 subtests，前端 `82 passed`、typecheck/build，Django、迁移、版本、锁文件及编译检查通过。
- Chrome 既有 Fuwu 标签页使用原账号登录，从“系统更新”页面确认开始 `0.1.1 → 0.1.2` 更新。任务 `9861f46ceac387b5a811072562937c51` 于 `2026-11-23T12:51:53.283664Z` 开始，`12:52:23.036450Z` 完成；页面与独立 HTTPS API 均为 `status=succeeded`、`progress=100`、`errorCode=null`。
- SSH 当前链接、包清单和 `.cloud-revision` 均读回精确 `0.1.2 / bcec84936ba147d0ac4ded6ccc1f5d0e98d561b6`，systemd active/enabled，本机和公网健康检查均为目标版本；公网 HTML 与主 JS 和活动版本逐字节一致。更新后数据库及自动备份 `integrity_check=ok`，4 个项目、24 条发行、5 条 latest、1 个账号不变；`projects`、`releases`、`latest`、`account_users` 四表与自动备份逐行完全一致。备份目录 `0700`、文件 `0600`，现有配置和凭据内容保持，staging/logs/secrets 与 Nginx 配置保持。
- 刷新并使用原凭据重新登录后，任务恢复显示更新成功、当前/最新均 `0.1.2` 和“已是最新版本”；旧静态资源导致的登录跳转失败已通过页面刷新恢复，未重置密码。本地视觉证据见项目台账。未在生产注入失败验证 updater 自动回滚。

## 0.1.0 正式发行（2026-11-16）

- 合并核心模块拆分与邮箱账号/验证码找回、主机密码恢复工具，保留旧 `core` 导入和发行 API 契约。
- 修复代理请求误用本机初始化例外、密码恢复页异步竞态、容器密钥注入及 `/releases/` 下载代理；新增前端业务测试与产品版本 CI 检查。
- 数据库只幂等增加找回验证码、限速、安全事件表；旧账号、密码哈希、发行与渠道指针保持兼容。应用回退不删除新增表。
- 本轮后端 `167 tests / OK`、前端 `73 passed`、指定 Node 22.18.0 构建、Django/锁文件/打包通过；真实 S3 独立前缀发布、HEAD/GET、幂等、冲突、回退通过，生产渠道指针不变。SMTP 未配置、真实投递未验收；精确提交 CI `43745268674`、CD `43745536296` 和生产升级通过，公网登录/恢复入口及 Heyue 1.0.24 完整资产摘要读回通过。

## 0.1.1 在线更新正式发行（2026-11-23）

- 管理台新增受 `fuwu.update.manage` 权限保护的“系统更新”页面；支持查看稳定版、确认并提交更新、轮询持久任务状态，以及页面刷新后恢复任务查询。
- GitHub Release 工作流从与 tag 一致的精确提交构建完整更新包，包含后端、依赖锁文件和前端静态构建产物；`SHA256SUMS` 同时覆盖源码包和更新包。
- 后端 updater 固定 GitHub 仓库与正式 Release 契约，校验资产大小、SHA256、归档路径与更新清单；使用独立 systemd transient worker、SQLite 一致性备份、不可变版本目录及原子 `current` 链接切换。
- 服务重启后要求 `/healthz` 返回目标版本；切换后启动或健康检查失败时恢复旧版本并验证旧版健康。更新器不覆盖 `.env`、SQLite、staging、logs 或 secrets，也不隐式处理非兼容数据库迁移。
- 正式标签固定 `ab52d74fe79234944136b7d4ef7bdd7f12485c96`；[CI 45172745086](https://github.com/shiyi-log/fuwu/actions/runs/45172745086)、[CD 45173416540](https://github.com/shiyi-log/fuwu/actions/runs/45173416540) 均成功，[v0.1.1](https://github.com/shiyi-log/fuwu/releases/tag/v0.1.1) 已正式发布；源码包和完整更新包按正式 `SHA256SUMS` 在本地独立校验通过。
- 生产完成旧 root 直接运行部署的首次 SSH bootstrap 时，当前链接和包清单读回 `0.1.1 / ab52d74`，`fuwu-server.service` active/enabled；SQLite `integrity_check=ok`，4 个项目、24 条发行、5 条 latest、1 个账号，现有 `.env`、根配置和 GitHub 凭据内容一致。备份与操作证据见项目台账；随后从管理台实际升级至上文 `0.1.2`。
- 首次引导的公网检查因 Cloudflare 拒绝 Python 默认 User-Agent 进入引导脚本回退分支；使用明确验收 User-Agent 重试后成功，Nginx 配置未修改。关键管理 API 的登录、用户、权限和项目读取均 HTTP 200；浏览器旧脚本动态 import 失败经当前资源重新加载恢复。bootstrap、管理台成功更新与未执行的生产 updater 失败回滚验收分别记录。

## 0.0.2 变更

- 增加登录会话、角色与直接权限、项目范围控制。
- 增加项目登记和按项目隔离的发行管理。
- 增加操作日志、服务设置、项目说明及构建方式字段。
- 增加发布和回滚幂等约束、不可变对象条件写入、逐对象 HEAD 校验与指针补偿。
- 保持 v1 manifest 及匿名 HTTPS 制品读取方式。
- 提供 Docker Compose 部署和 Python、Django、Vben 前端 CI 检查。

## 0.0.3 变更

- 完善系统设置中的 S3 兼容存储目标与服务端凭据管理。
- 存储凭据使用服务端 root 专属 `0600` 文件；数据库仅保存非敏感存储目标，API 不回显 secret/token。
- 项目说明页可登记通用 API 说明与构建方式。
- Docker 镜像及 Compose 默认版本标记为 `0.0.3`。
- 补充中文 API、部署、项目台账和版本文档。

## 0.0.4 变更

- 增加 GitHub Personal Access Token 授权基础能力。令牌只保存在服务端受保护的 `0600` 凭据文件中；账号身份元数据可查询，令牌不进入数据库、日志或 API 响应。
- 增加从绑定项目的 GitHub Release 下载资产到受保护 staging job 的流程。支持私有 Release，校验 draft/prerelease、资产路径、远端 `SHA256SUMS`、manifest 摘要和文件大小；下载后仍须通过普通 publish 流程更新 `latest.json`。
- 增加根目录 `fuwu.config.json`，内置超级管理员用户名、显示名称、密码环境变量名和 GitHub 凭据文件相对路径，不保存明文密码；增加 `bootstrap-config` 初始化命令。
- 增加超级管理员成员管理界面和 API：成员注册、角色/权限/项目范围维护、账号停用、管理员密码重置；成员可通过 `/api/auth/password` 自行修改密码，相关变更会撤销现有会话。

## 0.0.6 变更

- 将 GitHub 授权统一到系统设置的全局 `GET/POST/DELETE /api/settings/github-authorization`；不再提供项目级 GitHub 授权路由。
- 远端 Release staging 对带 `project` 的请求使用全局 PAT，并强制 GitHub 仓库与项目登记值一致；不带 `project` 的公开 Release 请求仍使用匿名访问。
- 全局凭据文件只接受 `{"version":1,"account":...}` 结构；旧项目级或未知顶层结构会 fail closed，不会被误当作空授权。
- 本版候选不包含真实生产 PAT、对象存储写入、云端部署或 Heyue 客户端验收；这些证据需要单独记录。
- 修复远端 Release staging 的长耗时交互：前端默认等待 15 分钟并支持 `VITE_FUWU_STAGE_REMOTE_TIMEOUT_MS`，代理模板等待 20 分钟；仅浏览器 408/504 或无 HTTP 状态的网络中断可沿用原 staging 引用提交 publish，其他业务失败必须重新 staging，项目/频道切换会清理旧上下文，避免重复下载和跨项目提交。
- 增加 `GET /api/release-storage/latest?project={id}`，服务端按项目登记的 repository 和全局 GitHub 授权选择最新 `draft=false`、`prerelease=false` Release，并校验远端 manifest 与资产清单。
- 增加 `POST /api/release-storage/stage-remote` 的 `latest: true` 模式；服务端自动发现、下载和校验正式 Release 到受保护 staging，响应只返回脱敏发行摘要，不自动发布或更新 `latest.json`。
- 发行管理页面增加“自动下载并 staging 最新正式 Release”操作，成功后预填普通 publish 表单；保留按 Tag 获取和手工确认路径。
- 增加 Heyue 匿名 Bootstrap `/api/downloads/heyue/bootstrap.py` 及兼容的 `/api/downloads/heyue/bootstrap/install.sh`；引导固定使用 Fuwu stable 发行链，校验响应摘要、manifest、`SHA256SUMS`、Python 归档和归档元数据后才运行安装器，不依赖 GitHub、PAT、管理会话或 AWS 凭据。
- 项目说明页读取绑定原项目的根目录 README，并显示来源仓库和文件信息；安装与构建说明随原项目更新，Fuwu 不再复制维护 Heyue 文案。原有 `public_api`、`build_instructions` 字段和设置接口继续保留以兼容既有数据；本轮后端全量 `132 passed`、`94` 项子测试、Django check、前端 typecheck 和生产构建通过，真实私有仓库读取与线上部署仍需单独验收。
- 本次候选的本地验证为后端 `120 passed`、88 项子测试，前端 latest focused Vitest、typecheck、生产构建和编译检查通过；真实 GitHub 授权、远端部署和 Bark 线上 staging 仍单独记录。

## 0.0.6 远端验收补充

- 远端 Release staging 在存在 asset ID 时优先使用 GitHub asset API，并继续校验 `SHA256SUMS`、manifest、大小和摘要；没有 asset ID 的旧元数据仍兼容经过主机校验的浏览器下载地址。
- 增加匿名 Fuwu 下载入口 `/api/downloads/{project}/{version}/{filename}`。它只解析已发布 stable 发行中的 manifest、`SHA256SUMS` 和资产，并以服务端受保护凭据流式读取对象；客户端无需 GitHub 或 AWS 授权。
- 2026-10-23 在远端发布 Heyue `1.0.2`，外部 HTTPS 下载代理对 Docker、前端、安装器、Python 和源码归档的 HTTP 200、文件大小和 SHA256 均已实测通过。S3 原生匿名策略仍是独立限制，不能用设置页连通性替代。

## 升级与发布说明

- SQLite 初始化会幂等创建当前领域表，现有发行和渠道指针由 SQLite repository 保存。
- Django migration 管理 Django 自有表，不自动将发行、账号或审计数据迁移至 MySQL 或 Redis。
- 本地源码测试、GitHub Actions、Docker 构建/健康检查、真实对象存储读写和独立客户端验收是不同证据类型，分别记录。
- 正式发布候选前，版本字段必须与 `pyproject.toml` 一致，标签格式为 `vX.Y.Z`。2026-11-27 重建 CI/CD 后，标签发布会复用同一次精确提交检查和前端构建，再生成源码包、在线更新包及校验清单。
- 发布说明只包含通用项目能力、公开接口和构建方式，不包含具体部署目标或项目专属验收资料。
