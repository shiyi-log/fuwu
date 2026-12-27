# 项目台账

更新时间为 2026-12-27（UTC）。

## 2026-12-27（UTC）Fuwu 0.3.5 发行候选验证

- 从组织主线 `af5727a` 准备 [v0.3.5](docs/releases/0.3.5.md)。发行列表批量读取指针和制品，状态页共用一次审计查询。SQLite 启动时幂等创建 `releases_by_project_channel_published`、`audit_by_project_channel_id` 和 `audit_by_channel_id`。
- 用旧版代码在隔离库写入同一项目、同一渠道、同一发布时间的 1,001 条发行和 2,002 条制品。通过 SQLite 跟踪回调对比，关闭远程对象核验时，发行列表的 SQL 从 2,003 条减为 5 条，状态查询从 5 条减为 3 条。复核发行顺序、任务摘要、重复初始化、完整性和旧版读回，结果一致。
- 本地后端 427 项、522 个子测试和前端 331 项通过。Django 检查、迁移检查、隔离代理、前端类型检查、生产构建和临时账号网页登录与注销通过。交互式 SMTP 工具已从测试收集中移除，2 项真实 SMTP 测试按配置跳过。
- 本节仅记录候选阶段的验证。组织 PR、CI、正式发行和生产部署各自核验。本轮未执行生产升级、真实 AWS 操作或 Heyue 业务验收。

## Fuwu 0.3.4 生产升级与验收

以下时间均为 2026-12-26 UTC。生产从 `0.3.2` 直接升级到 `0.3.4`。新版登录、发行查询、下载和日志索引验收通过。原标签页自动跟踪更新成功，但首次请求旧按钮脚本失败，后续刷新了页面。下文单列修复后的补测。

### 发行与恢复点

- [组织 PR #23](https://github.com/shiyi-work/fuwu/pull/23) 合并后，[正式版 v0.3.4](https://github.com/shiyi-work/fuwu/releases/tag/v0.3.4) 固定在 `a62b399d2b876aa26efcfecf43cc115f779d0238`。[组织 CI](https://github.com/shiyi-work/fuwu/actions/runs/51927211619) 四项、[正式 CD](https://github.com/shiyi-work/fuwu/actions/runs/51927581357) 七项通过。已下载源码包、更新包和校验清单。更新包为 1,898,278 字节，SHA-256 为 `0945f58f1fb3be5a6c6efe586448a2a172086d3fef8770331f93a6701edd4b80`。
- 发行后经[个人同步 PR #19](https://github.com/shiyi-log/fuwu/pull/19) 快进，个人、组织和本地主线当时均为 `a62b399`。个人仓库 11 条目标 Dependabot 告警均转为 `fixed`。组织仓库未启用该告警接口，未单独计数。
- 升级前，旧版 286 个安装文件与正式包一致。首次手工备份约 832 MB。随后其他项目登记和发布改变了数据，待写入结束后于 09:41 补做约 844 MB 的最终备份。包含原版本和虚拟环境、配置及凭据、暂存区、任务状态、服务单元、两站 Nginx 配置和 SQLite 一致性快照。提交更新前再次核实无活动任务、业务表与最终备份一致。
- 两份手工备份和更新器切换前的自动数据库备份均已做隔离恢复检查。最终手工快照与自动备份均通过 SQLite 完整性、外键和关键表摘要检查。备份目录权限为 `0700`，数据库快照为 `0600`。保留旧版恢复目录，未执行生产回滚或整桶复制。

### 管理台升级与服务恢复

1. 管理台核对版本及资产摘要后，于 09:52:34 仅提交一次更新，HTTP 202。原任务于 09:52:50 完成，耗时 15.71 秒，终态为 `succeeded`、100%。
2. 原页面在 45% 进度时于 09:52:48.181、09:52:49.348 连续收到两次 502，09:52:51.540 自动读回同一任务成功。首次中断到恢复约 3.36 秒。任务跟踪期间只加载一次文档，没有手动查询、刷新或重提。
3. 两个 HTTPS 入口和本机健康检查均返回 `0.3.4`，公网首页与正式包摘要一致。活动链接、更新清单和运行版本相符，305 个文件全部匹配，其中 247 个静态文件无缺失或额外文件。服务为 active、enabled，异常重启计数为 0，再次升级预检通过。

### Nginx 历史资源修复

- 旧标签页检测到新版本后，按需加载 `js/button-DgUeC9x9.js` 返回 404。旧站点在当前目录未命中时直接返回 404，后端已能从历史清单按摘要读回文件。原页面刷新后进入新版登录，未在原现场完成无刷新退出和重新登录。
- 再次备份两个站点配置，按[历史静态资源规则](scripts/examples/fuwu-static-compat.conf)保留活动目录优先和 HTTPS 限制。仅未命中的脚本、样式交给本机服务按原指纹和摘要查找。Nginx 配置检查通过，随后平滑重载。未调整 DNS 或 CDN 配置，未将旧文件复制到活动目录。
- 两个源站分别验证 98 个旧版独有资源，摘要均匹配，响应带 `X-Fuwu-Asset: historical` 和 `Cache-Control: no-store`。未知指纹仍返回 404。备用域名一份旧样式表曾命中缓存的 404，随后两个公网域名原始按钮和样式地址均复测为 200。

### 升级后业务验收

以下数据对比截至 10:08。新增登录会话和运营日志按请求核对，不要求两者总行数保持不变。

| 范围 | 实测结果 |
| --- | --- |
| 数据与配置 | 对照最终备份，6 个项目、30 条发行、65 条制品记录、6 个渠道指针、104 条发行审计内容摘要一致。部署和安装记录、服务设置与账号授权字段一致。应用配置、凭据和服务单元未变。 |
| 运营日志 | 保留原索引，新增 `operation_logs_created_at` 指向 `created_at`。对过期清理语句执行 `EXPLAIN QUERY PLAN`，由全表扫描变为时间索引查找。沿用 90 天保留期。6 个项目各发起一次带独立请求编号的发行查询，日志接口及数据库均匹配 6 条 HTTP 200 记录。未手工删除日志。 |
| 登录 | 新版 Chrome 真实登录后显示 6 个授权项目，刷新后身份和项目范围一致。独立临时 API 会话注销返回 200，原会话再次访问返回 401。 |
| 发行管理 | Heyue 发行页进入及普通刷新后，GitHub 与 stable 均为 `1.2.15`，可见 2 条已发布版本、4 条审计和运营日志。应用、数据库和对象存储均健康，30 条发行及关联制品通过对象元数据校验。 |
| 公开下载 | 两域名均核对 6 组稳定版指针、版本列表、清单、校验文件和 8 个安装包的 HEAD。5 个较小包经两域名完整下载，3 个较大包经主站 HTTPS 源站流式校验。8 个当前安装包共 680,159,245 字节，大小及 SHA-256 全部匹配。未执行安装包或逐个下载全部历史制品。 |
| 后台轮询 | 服务端于 09:57:55、10:02:54、10:07:54 完成三轮检查，每轮 6 个项目，失败 0。验收未主动发布、同步、回滚或部署托管项目。 |

### 旧标签页无刷新退出与重新登录补测

原升级标签页已刷新。补测使用两个独立的 Chrome 159 会话（1440 × 900），在生产域名下只为各自首次文档请求提供已核验的 `v0.3.2` 正式包首页。脚本、样式、登录、注销和项目查询均走线上 `0.3.4`。未修改页面代码、预载按钮脚本、切换生产版本或重启服务。

| 时间 | 场景 | 首次加载旧按钮脚本的时机 | 结果 |
| --- | --- | --- | --- |
| 10:21 | 进入项目列表后，从用户菜单选择退出登录 | 打开退出确认框 | 确认退出后显示空密码框，重新登录并返回项目列表，全程 1 次文档加载 |
| 10:22–10:25 | 首次 `HEAD /` 在浏览器内提供旧版本标记，下一轮定时检查读取生产真实响应 | 显示「新版本可用」提示 | 点击「取消」后正常退出并重新登录，全程 1 次文档加载 |

- 两组各校验 83 次指纹资源响应，各只请求一次旧按钮脚本。Nginx 访问记录与浏览器均为 HTTP 200，历史资源响应标记及缓存策略正确。脚本 SHA-256 为 `c53ab75dfaf2651c69b8d59ab3b2e9848b2c1f45f7232ee015e6d921b4222855`，与 `0.3.2` 正式包相符。
- 两组均按「登录 → 注销 → 重新登录」各提交一次，均返回 200。退出后回到登录页，密码为空。重登后账号、角色、权限、授权范围和 6 个项目与退出前一致。未出现页面异常或资源加载失败。验收后再注销重登会话，数据库确认 4 个临时会话全部撤销。
- 10:26 回读时，独立的手工部署登记及相应审计已增加。补测浏览器仅允许登录和注销写请求。项目、发行、制品及指针与升级前最终备份仍一致。两组重建页补测通过，原升级页的首次失败保留为现场记录。

## 2026-12-26（UTC）Fuwu 0.3.4 发行候选

- 基于组织主线 `9fd9773` 补建运营日志时间索引。已有库首次打开时创建索引，保留原数据。测试覆盖重复初始化、过期清理的查询计划及保留期边界。
- [项目接入指南](docs/PROJECT_INTEGRATION.md)演示稳定版发布、按任务 ID 恢复查询、指定标签暂存与发布，以及匿名下载校验。四个 Bash 示例经过语法检查。隔离 SQLite、内存对象存储和模拟 GitHub 制品下，Fuwu 服务完成两种发布流程，示例下载脚本通过最新及历史版本校验。
- 个人仓库旧依赖 PR #2 已关闭。针对 `frontend/pnpm-lock.yaml` 的 Dependabot #212–214、#218–225，锁定 `css-what 8.1.0`、`domutils 4.1.2`、`es-toolkit 1.54.0` 和 `parse5 8.1.1`。核对 21 条直接或间接依赖关系，更新后无版本命中上述 11 条范围。保留 Vitest 4 测试链。
- 首次仅升级依赖时，Cheerio 选择器触发 `adapter.isTag is not a function`。采用限定版本的 pnpm 补丁从 `domhandler` 重新导出 `isTag`，ESM、CommonJS 和相关 HTML、SVG 处理检查通过。
- Node 22.18.0 和 pnpm 10.33.0 下通过锁文件校验、331 项管理台测试、类型检查及生产构建。构建仍提示 Ant Design Vue 按钮同时使用静态和动态导入。
- 隔离环境下版本一致性、锁文件、编译、Django、迁移和代理检查通过。后端 426 项及 522 个子测试通过，跳过两项需真实 SMTP 的测试。保留 SMTP 脚本返回值和 macOS 伪终端两项警告。
- [发行说明](docs/releases/0.3.4.md)列出升级和回退条件。此处记录候选阶段的本地验证。后续发行、生产升级和业务验收见[上线记录](#fuwu-034-生产升级与验收)。

## 2026-12-26（UTC）Fuwu 0.3.3 管理台发行候选

- [管理台信息架构](docs/FRONTEND_INFORMATION_ARCHITECTURE.md)涵盖可折叠项目导航、同名项目区分、发行到部署的预选参数、账号权限和系统设置。注册入口要求管理许可、超级管理员角色和全项目范围。服务端接口、数据库与发布权限保持不变。
- 在隔离目录使用 Python 3.14.8 验证版本、锁文件、编译、Django 检查和迁移计划。更新器和打包专项 50 项通过。全量 pytest 通过 424 项和 522 个子测试，跳过 2 项需真实 SMTP 的测试。保留 SMTP 脚本返回值和 macOS 伪终端两项警告。
- 使用 Node.js 22.18.0、pnpm 10.33.0 和锁定依赖执行 `pnpm test:fuwu`，首轮 325 项通过。项目范围回归覆盖指定项目、空范围和缺失范围。
- [PR #22](https://github.com/shiyi-work/fuwu/pull/22) 首轮审查后，复现安装请求返回前切换项目再返回时面板已读到空列表的情况。现在原请求完成后仅在账号、项目和权限仍匹配时刷新重建的面板，不重复安装。补测任务恢复、范围变化和设置草稿隔离，`vitest run --dom src --maxWorkers=3` 通过 28 个文件的 331 项测试。
- 类型检查和生产构建通过，保留 Ant Design Vue 按钮的拆包警告。隔离代理检查通过，涵盖可信 TLS、伪造头拒绝、下载摘要和缓存。临时 Django 服务与 Chrome 验证了登录、授权项目范围、刷新和退出，唯一会话已注销。
- 使用同一构建和模拟响应完成浏览器回归，覆盖项目菜单、同名项目、主题、全局页面及 390px 窄屏，抽样文字的最低对比度为 4.83∶1。
- [发行说明](docs/releases/0.3.3.md)对应标签 `v0.3.3`。组织 CI、PR 审查和正式 CD 以实际提交的运行记录为准。本轮未执行生产升级、真实云资源操作或 Heyue 业务验收。

## 2026-12-22（UTC）Fuwu 0.3.2 生产升级与 Heyue v1.2.14 发行链路打通

- [Fuwu v0.3.2](https://github.com/shiyi-work/fuwu/releases/tag/v0.3.2) 已由正式 CD run `50928187854` 发布，Release 目标为组织合并提交 `8d61cc16db20efc361dec0505d700326bb2cad66`。生产升级前在 `/www/wwwroot/fuwu/backups/pre-v032-20261222T000034Z` 创建了受保护备份，保存当前版本目录、SQLite 一致性快照、配置、凭据目录、更新状态和两个 Fuwu Nginx vhost。SQLite 备份摘要为 `7cd7a2d55e0e3d7ebce4e4b92f3c3bb328ed0ce9250220c4a731f1c7bcb777be`。
- 通过受保护系统更新接口提交任务 `384e451294af717e67d608d121d00401`，`0.3.1 → 0.3.2` 返回 `succeeded`、100%。读回 `/www/wwwroot/fuwu/current -> /www/wwwroot/fuwu/releases/v0.3.2`、`fuwu-server.service active/enabled`、本机 `/healthz` 版本 `0.3.2`、`fuwu-update.json` revision `8d61cc16...`、`_preflight_install` 通过、SQLite `PRAGMA integrity_check=ok`。自动更新备份保持 `0600`。
- 生产项目 `heyue` 已通过 `POST /api/projects/heyue/repository-migration` 从 `shiyi-log/heyue` 迁移到 `shiyi-work/heyue`。原项目没有发行记录或 stable 指针，因此迁移未覆盖历史对象。生产 GitHub 授权已重新写入并核验 `shiyi-work/heyue` 的读取权限，令牌未进入数据库、日志或台账。
- 仅定向暂存并发布 GitHub Release `v1.2.14`，Release ID `491166698`、revision `fee80950345fd1d0a145b7ab0c54f34657c5c41b`。发布任务 `c1e6c8f57c9b4e78a6d23f0b4b8a9e17` 为 `published`，对象 digest `b71aa72de79cb52f7ce3aec8bb89f5c510b516d12d328e3cf122d4ce8286afb5`，manifest 摘要 `69a4a5e3ac187c1cdf12b1ecd015647fc92799db54d03dab015fa00e741e93c9`。Docker 包 `541895619` 字节、SHA-256 `242ef5d5d8f44c7d4f367cbc1b5648134d0e016bfa2fc5592dbea7fb907d6854`；Python 包 `2648199` 字节、SHA-256 `238d7b70fe2b5524a31f4902b5a6a71e8bfec37df4ab9d497eadc29fcc259f8c`。对象 HEAD、stable 指针和审计 `validation`/`publish` 事件均已读回。
- `/www/server/panel/vhost/nginx/fuwu.1213.cc.conf` 中 `/api/downloads/` 与 `/releases/` 的代理已从旧节点 `3.0.199.9` 切到本机 `127.0.0.1:8088`。实际 Nginx 配置测试成功并完成平滑重载，旧主机未修改。
- `https://fuwu.ylwg.me` 和 `https://fuwu.1213.cc` 的 `/healthz`、`versions.json`、`stable/latest.json`、版本化 `manifest.json`、`SHA256SUMS`、Docker/Python 制品、兼容 `/releases/` manifest 及 Shell/Python Bootstrap 均返回 HTTP `200`。两个域名的制品大小、SHA-256、`X-Fuwu-SHA256`、manifest revision 和 stable 指针均一致。Heyue 测试机及生产 Heyue 业务状态仍按独立范围记录，未因发行链路打通而启动主网业务或执行资金操作。

## 2026-12-21（UTC）Fuwu 0.3.1 跨版本旧标签页和手工补登记候选

- 活动目录未命中时，托管服务按原始指纹和摘要只读访问保留的历史版本，需在托管站点配置 Nginx 静态目录规则。更新包沿用本版与上一版兼容资源的并集。
- 增加手工部署登记表、受权限保护的写入和查询、渠道筛选及来源标签。隔离 Chrome 已完成真实保存和回查，未创建部署任务。
- 发布、线上原页面验证、跨版本等效测试与静态目录核对结果待记录。生产不写入虚构登记。

## 2026-12-21（UTC）Fuwu 0.3.0 连续升级与静态资源淘汰验收

- [发行 PR #17](https://github.com/shiyi-work/fuwu/pull/17) 合并至 `3124c7296083afdcd3de9393e086ae27af95339c`。[组织 CI](https://github.com/shiyi-work/fuwu/actions/runs/50724698328) 四项和[正式 CD](https://github.com/shiyi-work/fuwu/actions/runs/50724994312) 七项通过。[正式版 v0.3.0](https://github.com/shiyi-work/fuwu/releases/tag/v0.3.0) 于 04:02:39 UTC 发布。沿用 0.2.9 的更新逻辑，认证接口和数据库结构保持不变。
- 本地后端 392 项通过，2 项跳过，506 个子测试通过。打包与更新器专项 50 项、前端 268 项、类型检查、生产构建及隔离代理检查通过。新增连续两次打包的回归测试，核对每次生成的文件及本代索引。
- 源码包 SHA-256 为 `1c55f66d5e9270eeb6804e8cab0f0b5a61955d826bbed181ab1183c8fe96daac`，更新包为 `9e35be386df3a3de78475842898e8a6bcf2c172823e586e1cb6c02b09542cdf8`。生产通过管理台提交一次，自动下载、校验、备份、切换和重启，服务端任务历时 9.370 秒。
- Chrome 直接加载线上 0.2.9 管理台，87 个资源摘要匹配，未预载新版、拦截请求或提前打开退出框。浏览器和 Nginx 对同一任务的查询均为 `200 → 200 → 200 → 502 → 502 → 200`。04:04:04.358 及 04:04:05.539 收到 502，页面保留 45% 进度，04:04:07.753 自动读回成功和 100%。自首次中断到恢复为 3.395 秒。
- 升级成功后首次加载 0.2.9 的 `button-CQhgJOzw.js` 返回 200，内容与原包一致。原标签页退出后显示空登录表单，重新登录后身份与项目范围一致。全程只有一次文档加载，没有刷新、手动查询或重复提交。另开全新 Chrome 会话核实新版登录、0.3.0 版本信息、按钮脚本和退出。两次浏览器验收均无静态资源加载错误。
- 逐项对照三个正式包、各自的 CI 前端构建与生产目录。新版 132 个文件加上 96 个仅上一版需要的文件，共 228 个静态文件，与升级前数量相同。32 个共用指纹文件只保存一份。此前为 0.2.8 额外保留的 96 个文件全部从活动目录淘汰。独立请求 0.2.8 的 `button-CCt6yGUk.js`，升级前为 200，浏览器验收结束后为预期的 404。
- 生产安装的 285 个文件与正式包一致，活动静态目录无缺失、无额外文件。独立快照和自动备份的完整性与隔离恢复检查通过，配置、主要记录数量和渠道指针核对通过。保留用于恢复的历史目录，下一次升级预检通过。未执行生产回滚演练。

## 2026-12-21（UTC）Fuwu 0.2.9 原标签页退出与重新登录验收

- [发行 PR #15](https://github.com/shiyi-work/fuwu/pull/15) 合并至 `57b5aa9b12de0fdd9c5b24a5754c34f5ed0adffe`。根据复审意见按单代计算资源大小，避免把待淘汰的资源重复计入限额。[组织 CI](https://github.com/shiyi-work/fuwu/actions/runs/50707430569) 四项和[正式 CD](https://github.com/shiyi-work/fuwu/actions/runs/50707759544) 七项通过。[正式版](https://github.com/shiyi-work/fuwu/releases/tag/v0.2.9) 于 01:31:30 UTC 发布，无数据库迁移和认证 API 变更。
- 本地后端 391 项通过、2 项跳过、506 个子测试通过。前端 268 项、类型检查、生产构建、工作流语法和隔离代理检查通过。隔离 Chrome 加载上一正式版后切换目录，验证旧脚本和同页重新登录。
- 源码包 SHA-256 为 `b1ffbfdefa80aed027cf22cea0a05226d878458b40ab285b067099f05f172653`，更新包为 `9f7685e255783d92f63f66b3a48ae17af81ac3ea80a7f11661bde782a0790f43`。旧版 128 个指纹资源均可用，其中 32 个文件与新版共用，额外保留 96 个文件。首页和固定配置保持新版内容。
- 全新 Chrome 直接加载线上 0.2.8，核对 87 个响应摘要。未预载新版、拦截请求或提前打开退出确认框。单次提交后自动下载、校验、备份、切换并重启，服务端任务耗时 9.180 秒。浏览器和 Nginx 对原任务的查询记录均为 `200 → 200 → 200 → 200 → 502 → 200`。01:32:36.144 收到 502，页面保留 45% 进度，1.172 秒后自动读回成功和 100%。
- 升级成功后，原标签页首次请求旧脚本 `button-CCt6yGUk.js`，HTTP 200，摘要与 0.2.8 正式包一致。退出返回 200，显示空登录表单，再次提交登录返回 200，原账号回到项目列表，项目范围一致。全程仅加载一份页面文档，未手动刷新或查询，未出现静态资源 404。
- 另开全新 Chrome 窗口核对 0.2.9 的首页、登录和系统更新页面。当前与最新版本均为 0.2.9，新版按钮脚本及退出请求返回 200。生产安装的 285 个文件（含 228 个静态文件）与正式包一致。独立快照和自动备份均通过完整性和隔离恢复检查，配置及核心记录数量保持一致，下一次升级预检通过。未执行生产回滚演练。
- 兼容范围是从上一正式版升级后仍打开的页面，跨多个版本的标签页及回滚场景不在本次验证范围内。

## 2026-12-21（UTC）Fuwu 0.2.8 指定公开仓库匿名读取

- 仅对服务端明确列出的公开仓库使用匿名请求，项目说明、最新版本、暂存、后台同步与定时同步共用选择逻辑。授权检查和其他项目保留原有行为。
- 重点回归包括精确匹配、混合项目轮询、凭据读取失败隔离、请求头校验和 403 不切换身份。本机后端 377 项通过、2 项跳过，506 个子测试通过。管理台 268 项测试、类型检查和生产构建通过。隔离代理、Django 系统及迁移、版本和依赖锁检查通过。[发行 PR #12](https://github.com/shiyi-work/fuwu/pull/12) 合入组织主线后，[正式版 v0.2.8](https://github.com/shiyi-work/fuwu/releases/tag/v0.2.8) 对应提交 `680ae78`。[组织 CI](https://github.com/shiyi-work/fuwu/actions/runs/50701275423) 四项、[正式 CD](https://github.com/shiyi-work/fuwu/actions/runs/50701703431) 七项通过。
- 正式更新包 SHA-256 为 `8ab9f5349ec318512d446186439281239c5afa2d954de6a5c4f28c552c4200e4`。核对版本、标签、源码及更新包摘要后，通过系统更新接口将线上 0.2.7 升至 0.2.8。00:37:13 UTC 任务成功，进度 100%。自动备份隔离恢复及数据库完整性检查通过，升级前后项目、发行、渠道和账号记录一致。服务、健康接口、管理台首页与入口脚本、用户身份及项目读取均已复核。
- Bot 切换前先校验目标仓库的正式版和制品，再在发行写锁内备份并迁移单个项目，同时更新绑定与 stable 指针。00:41:43 UTC 生效。匿名读取组织 README 和 [Bot v2.6.7](https://github.com/shiyi-work/bot/releases/tag/v2.6.7) 成功。手动同步返回 `already_published`，指针未变。定时轮询完成，未出现该项目的同步警告。其他四个项目的绑定、发行和指针与迁移前一致。
- 七个历史版本的原始清单和制品仍可供 Bot 实例按固定摘要读取。Fuwu 渠道回滚仍校验当前绑定仓库，不能直接把渠道切回原个人仓库的版本。线上 Bot 应用保持 2.6.6，托管更新器已发现 2.6.7。未执行应用升级或生产故障回滚。
- 配置默认关闭，无需数据库迁移或重置现有授权。详见[部署说明](docs/DEPLOYMENT.md#指定公开仓库匿名读取)。

## 2026-12-21（UTC）Fuwu 0.2.7 线上管理台连续升级验收

- [发行 PR #11](https://github.com/shiyi-work/fuwu/pull/11) 合并至 `3fe0bebc9ea2ec9e5108bcae1d2d9d33442ba01b`。[组织 CI](https://github.com/shiyi-work/fuwu/actions/runs/50700507461) 四项和[正式 CD](https://github.com/shiyi-work/fuwu/actions/runs/50700807688) 七项通过。[v0.2.7](https://github.com/shiyi-work/fuwu/releases/tag/v0.2.7) 于 00:28:24 UTC 发布，保持原有更新逻辑、接口和数据库结构。
- 本地前端 268 项、类型检查、生产构建和隔离代理检查通过。后端 371 项通过，2 项跳过，506 个子测试通过。源码包 SHA-256 为 `72612a7497fb5c2890bd2a389200b7107830b7d97bc479577cea9c70ee597fd1`，更新包为 `c0e06c8cd5e6b4022207acc9fb23edbc760155776f330e82c4e64785916beffd`。
- 全新 Chrome 会话直接加载生产 0.2.6 管理台，首页、系统更新脚本等 87 个资源的响应摘要与旧版正式包一致。没有预载新版前端、拦截请求或模拟响应。单次确认更新返回 202，更新器自动下载、校验、备份、切换和重启，服务端任务历时 8.448 秒。
- 浏览器与 Nginx 对同一任务记录的查询响应均为 `200 → 200 → 200 → 502 → 200`。00:29:37.369 收到 502 后，页面保留 45% 进度并提示自动重试。00:29:38.541 自动读回成功和 100%，间隔 1.172 秒。管理台随后自动显示当前版本和最新版本均为 0.2.7。期间同一页面未刷新、未手动查询、未重复提交。
- 核对安装文件 189 个，其中静态文件 132 个。配置未变化，升级前独立快照和任务自动备份均通过完整性检查及隔离恢复，核心记录数量相符，下一次升级预检通过。未执行生产回滚演练。
- 另开全新会话从未登录进入登录页，提交一次后显示项目列表。升级结束后在该新会话刷新，身份和项目范围一致，页面资源与 0.2.7 正式包匹配。
- 升级成功后，留在旧页面尝试退出时，延迟加载的旧按钮脚本返回 404，未确认该会话退出。独立的 0.2.7 会话中按钮脚本与退出请求均返回 200，页面回到登录表单。旧页面后续操作仍有兼容性问题。

## 2026-12-21（UTC）Fuwu 0.2.6 在线升级与自动恢复验收

- [发行 PR #9](https://github.com/shiyi-work/fuwu/pull/9) 合并至 `cc78ecc0ad2c56ded96d91df34d4efb242f4e421`。[发行 CI](https://github.com/shiyi-work/fuwu/actions/runs/50697432063) 四项通过，[正式 CD](https://github.com/shiyi-work/fuwu/actions/runs/50697725200) 七项通过。[v0.2.6](https://github.com/shiyi-work/fuwu/releases/tag/v0.2.6) 于 2026-12-20 23:59:52 UTC 发布，生产升级在次日完成。
- 前端 268 项、类型检查、生产构建和隔离代理检查通过。后端 371 项通过、2 项跳过、506 个子测试通过。隔离 Chrome 通过连续两次 502 和一次版本查询 503 的自动恢复测试。
- 源码包 SHA-256 为 `e4b359ba94ee3c6eaf5aea4c233eb1e2e844d482f3525909d8e9cf3543145b13`，更新包 SHA-256 为 `83fa97718aba6c5e2dedf1f6fef6417c76369d061af385abea66200d488f293b`。
- 旧页面不含新重试逻辑。本次仅在验收浏览器内预载正式包中逐项校验过的 0.2.6 静态文件，所有 API 请求直连生产。管理台只提交一次，线上 0.2.5 更新器于 2026-12-21 00:01:14 至 00:01:21 UTC 完成下载、校验、备份、切换和重启。
- 重启时生产代理记录了 502。页面保留 45% 进度，约 1.2 秒后自动读回同一任务的 75% 进度，随后显示成功和 100%。恢复期间没有手动查询、刷新或重新提交。核对了安装的 189 个文件及配置，自动 SQLite 备份隔离恢复通过，下一次升级预检通过。未执行生产回滚演练。
- 任务成功后取消预载，核对公网首页与正式包一致。全新 Chrome 会话完成真实网页登录、刷新、身份和项目范围核对，管理台当前及最新版本均为 0.2.6。

## 2026-12-20（UTC）Fuwu 0.2.5 正式发布与管理台在线升级

- [发行 PR #7](https://github.com/shiyi-work/fuwu/pull/7) 合并后，[正式标签 v0.2.5](https://github.com/shiyi-work/fuwu/releases/tag/v0.2.5) 固定提交 `6fc33b0b947776838234b3f2a4b119cc550609bb`。[发行 CI](https://github.com/shiyi-work/fuwu/actions/runs/50694251734) 四项通过，[CD](https://github.com/shiyi-work/fuwu/actions/runs/50694557507) 七项通过，正式版发布于 2026-12-20 23:27:58 UTC。
- 后端 371 项通过、2 项跳过，506 个子测试通过。前端 253 项、类型检查、生产构建、隔离代理和临时账号 Chrome 验收通过。无数据库迁移和 API 变更。
- 源码包 SHA-256 为 `5c50fda82e0ca88a0d8f97de9e8f2c76894004282d6b7ff9a8577b51054a47ed`，更新包 SHA-256 为 `c0702fe445e1cac1664c7a302ce0b98e4a92935cb52763e4a942d2bbd5887234`。已核对正式附件、GitHub 摘要、校验清单、更新包清单与实际安装内容。
- 2026-12-20 23:29:38 至 23:29:46 UTC，线上管理台单次提交 0.2.4 → 0.2.5。观察到更新器自动下载更新包和校验清单、校验、备份、安装、切换及重启。重启时一次查询返回 502，管理台重新查询原任务后确认 `succeeded`、100%。未重复提交。
- 该任务自动生成的 SQLite 备份已隔离恢复并核对完整性。配置和关键业务记录数保持一致，托管环境锁文件从 0666 自动收紧为 0600，下一次升级预检通过。保留原版本，未进行生产故障回滚演练。
- 升级后以全新 Chrome 会话验证未登录拦截、表单登录、刷新后的身份与项目范围，系统更新页面确认当前和最新版本均为 0.2.5。

## 2026-12-20（UTC）Fuwu 0.2.4 正式发布与生产验收

- [认证改动 #4](https://github.com/shiyi-work/fuwu/pull/4) 和[发行 PR #5](https://github.com/shiyi-work/fuwu/pull/5) 已合并。[正式标签 v0.2.4](https://github.com/shiyi-work/fuwu/releases/tag/v0.2.4) 指向 `a62e6f33d447486f6d763e777a234565d2fa5696`，由[组织 CD](https://github.com/shiyi-work/fuwu/actions/runs/50690791155) 于 2026-12-20 22:51:55 UTC 发布。
- [发行 CI](https://github.com/shiyi-work/fuwu/actions/runs/50690474858) 四项通过。后端 366 项通过、2 项跳过、506 个子测试通过，前端 253 项、类型检查和生产构建通过。版本、锁文件、Django 检查、隔离代理和临时账号 Chrome 登录与注销验收均通过。
- 下载正式附件并核对 GitHub 摘要及 `SHA256SUMS`。源码包 SHA-256 为 `7b1113395d2902249a761583fc2a6c03fc9faf4825e35766bb2561d4834a1cdc`，更新包 SHA-256 为 `9e7718a384db331fb0ab99468d7a5118e8cc390263e91eb19083512a56d51387`。更新包清单、版本号和源码提交一致。
- 从 0.2.3 迁移至组织发行源，按[部署说明](docs/DEPLOYMENT.md#fuwu-在线更新包)在独立目录安装、备份并原子切换。无需数据库迁移，已验证 SQLite 快照的隔离恢复，原版本保留。2026-12-20 22:55:55 UTC 完成切换核验，服务、配置、业务记录数及静态资源摘要符合预期。此次未执行生产故障回滚演练。
- 线上 Chrome 全新会话从登录表单进入项目列表，刷新后身份与项目范围一致。系统更新页面显示当前和最新版本均为 0.2.4，链接指向组织仓库。

## 2026-12-19 Fuwu 0.2.3 正式发布

- PR [#15](https://github.com/shiyi-log/fuwu/pull/15) 已合入，代码合并提交为 `181c0fc5b1013f61e0ac7b1e5adf43ff08713a63`。版本元数据 PR [#16](https://github.com/shiyi-log/fuwu/pull/16) 合并提交为 `20936ed4344037351f87436f1dd8a1e4150610ff`。
- `v0.2.3` 已正式发布，[CD run 50487282668](https://github.com/shiyi-log/fuwu/actions/runs/50487282668) 通过精确源码校验、全部 CI、前端构建、源码/更新包打包和 GitHub Release 发布；正式 [Release](https://github.com/shiyi-log/fuwu/releases/tag/v0.2.3) 指向合并提交。
- 源码包 `fuwu-20936ed4344037351f87436f1dd8a1e4150610ff.tar.gz` 摘要为 `930104201c7a1f7c319f5cd30c87b30e24ab182a16dc2f6ced62ed0c16f87c27`；更新包 `fuwu-update-0.2.3.tar.gz` 摘要为 `f6b35fb90044d409f221e0891b3b786eb868300624f0d7960ea656d66bc4fa48`。从 Release 下载两个附件并按 `SHA256SUMS` 验证通过。
- 新增的 `deployment_records` 表由 SQLite repository 启动时幂等创建和回填；没有 Django model migration。升级前仍应备份 SQLite、配置和部署凭据。
- 本地后端 365 passed、2 skipped、504 subtests，Django 检查、migration check/plan、`uv lock --check` 和 `uv build` 通过；前端 223 项业务测试、类型检查和生产构建通过。
- 正式 CD 不会部署生产服务。本次没有执行 AWS 计费实例创建、Fuwu 生产部署或生产数据写入；生产升级和上线后部署表读回仍需单独执行。

## 2026-12-18 Fuwu 0.2.2 对象存储区域与端点校验

- 修复 `v0.2.1` 中区域输入被禁用而无法纠正的问题。未锁定的存储目标可直接改回受支持的区域和 Endpoint。
- S3 驱动在发送请求前检查中国区区域和显式端点，覆盖大小写、首尾空白、托管配置和环境变量，允许列表不豁免。保留已发布的 `v0.2.1` 标签及 Lightsail 现有行为。
- 验证范围包括 `python3 scripts/check_release_version.py`、`uv run --frozen pytest -q tests/test_storage_settings.py` 和前端 `pnpm --filter @vben/web-antd exec vitest run --dom src/views/settings/storage.test.ts`。升级注意事项见[发行说明](docs/releases/0.2.2.md)。

## 2026-12-18 Fuwu 0.2.1 禁用 AWS 中国区对象存储

- 对象存储设置、S3 驱动和环境配置统一拒绝所有 `cn-` 开头的 AWS 区域，避免生成或发送中国区 S3 请求。Lightsail 区域列表和服务器部署逻辑保持不变。
- 设置页对中国区显示固定提示并禁用保存，API 文档同步记录限制。回归覆盖中国区设置拒绝、驱动层拒绝和普通 AWS 区域正常生成 Endpoint。
- 本版无数据库迁移和生产存储切换。升级后应核对设置页、运行状态和现有发行下载。

## 2026-12-18 Fuwu 0.2.0 对象存储设置

- 修复对象存储配置校验失败时误报内部服务器错误的问题。使用 AWS S3 时提示将 Endpoint 留空，保存期间阻止重复提交，请求结束后清空凭据输入框。
- 管理员读取设置时可获取 `storage.destinationLocked`。服务端在写锁内复查发行记录和版本指针，锁定后允许轮换原 S3 目标的凭据。回归用例覆盖打开表单后出现首个发行、内存存储锁定、凭据轮换和错误脱敏。
- 本版无新增数据库迁移。内存存储中的发行对象需在旧进程退出前备份、迁移并校验，更新包不会自动迁移。见[发行说明](docs/releases/0.2.0.md)和[设置接口](docs/API.md)。生产迁移及升级结果单独记录。
- 本地后端全量重跑通过 361 项与 494 个子测试，跳过 2 项；首轮邮件找回密码的 HTTP 子测试曾失败，单独复测和全量重跑均通过。前端 214 项测试、类型检查与生产构建通过，覆盖 GitHub 授权状态读取失败时仍能轮换 S3 凭据。Django 系统检查、迁移漂移、迁移计划、锁文件和版本一致性检查通过。

## 2026-12-18 Fuwu 0.1.9 发布准备

- 本候选把 2026-12-17 已验收的一键安装与主机复用功能整理为 Fuwu `0.1.9`，产品版本、前端版本、Compose 默认镜像、锁文件和发布说明已统一，新增安装 API 与 `FUWU_INSTALL_PROFILES` 配置记录在文档中。
- 本地 `uv run --frozen --all-extras pytest -q` 通过 360 项和 494 个子测试，跳过 2 项真实 SMTP 测试。Django 系统检查、迁移漂移、迁移计划、`uv lock --check`、`uv build`、Python 编译、版本一致性和 `git diff --check` 通过。
- Node.js 22.18.0 和 pnpm 10.33.0 下 `pnpm test:fuwu` 通过 203 项，web-antd 类型检查和生产构建通过；隔离代理检查因本机 Docker 默认地址池耗尽改用一次性显式子网重跑并通过，未清理其他项目网络。
- 安装预览按执行锁核对未完成的手动部署。任务中断后保留该项目在目标机上的占用，允许其他项目复用；同项目需人工核实并改选新机。专项回归 11 passed、5 subtests passed，覆盖持锁拒绝、跨项目恢复、同项目不复用和不重发。隔离数据库通过从 0.1.8 升级、重复初始化和旧版读回检查。
- 精确提交的 CI、CD 和正式资产见 [GitHub Actions](https://github.com/shiyi-log/fuwu/actions) 与 [v0.1.9 发行页](https://github.com/shiyi-log/fuwu/releases/tag/v0.1.9)。生产升级和真实计费验收单独记录。

## 2026-12-17 真实计费实例验收与默认套餐

- 手动创建、自动安装默认选择实时返回的通用双栈 2 核 4 GB 套餐。新加坡实测为 medium_3_0、80 GB 磁盘、每月 24 美元。前端 203 项、后端 359 项与 494 个子测试通过，跳过 2 项。前端类型检查、构建通过。
- 使用本地安装服务与隔离发行库，核对官方 stable 制品、Git 标签及摘要。新建 A 安装 Heyue 1.2.6，TRON 0.1.4 复用 A 后两项目首页及 Heyue 健康接口均为 200。再安装 Heyue 新建 B，验证健康检查通过，TRON 再次预览选择 B。三次真实安装、一次只读预览。两机均首次引导成功，无人工补装。代理中断后仅重试只读查询。
- 验收后删除两台测试机，AWS 操作均为 Succeeded，分别回查 NotFoundException。测试前已有的 4 台实例保持不变。未验证公网开放、真实业务、链上交易或生产升级，未推送发版。

## 2026-12-17 一键安装与跨项目复用（本地开发）

- 以已发布的 `v0.1.8` 为基线，在「服务器部署」增加安装计划、明确计费确认、后台安装和健康结果。仅在选定 AWS 账号、区域和授权范围内调度可用的受管 Lightsail 主机。机器与项目组合唯一，跨渠道和版本生效。原手工流程和初装共用机器锁。
- SQLite 启动自动增加 `installation_jobs` 及唯一索引，无 Django 模型变更。备份数据库、受管实例凭据和配置，旧机接入及版本审批见[安装指南](docs/INSTALL_ADAPTERS.md)。初装成功要求接收器回执和目标机本地 HTTP 200。公网可用性、业务初始化与初装分开验收。
- 模拟真实发布、SQLite 与后台调度，替换云端及 SSH 边界。依次验证 Heyue 新建 A、TRON 复用 A、Heyue 新建 B、TRON 选择 B，另验证机器锁、冲突、重试及中断。隔离的接收器及回环 HTTP 用例验证安装校验、失败与可选回退。无真实计费请求。
- 本地 `uv run --frozen pytest -q` 通过 358 项和 494 个子测试，跳过 2 项。Django 系统、迁移漂移及迁移计划检查通过。Node 22.18.0 与 pnpm 10.33.0 下 `pnpm test:fuwu` 通过 200 项，web-antd 类型检查和构建通过。Compose 配置及 Python wheel 文件清单已核验。
- 初期模拟测试后已完成真实新机安装验收，见上。Heyue 示例限 Nile 专用测试，需单独完成网页初始化。本轮未推送、发布、执行生产迁移或升级。

## 2026-12-16 运行状态、异步发行与在线更新

- 基于 `v0.1.7` 整合发行同步、运行状态、登录表单及依赖调整，保留 AWS 账号和 Lightsail 部署。新登录会话有效期为 48 小时。同步接口改为返回任务，详见[升级说明](docs/releases/0.1.8.md)。
- 本地 Python 3.14 后端通过 319 项和 430 个子测试，跳过 2 项。Django 系统检查、迁移漂移检查及迁移计划通过。Node.js 22.18.0 和 pnpm 10.33.0 下，管理台 185 项及共享表单 7 项测试、类型检查和生产构建通过。
- Compose 配置及隔离代理校验通过。Docker 默认地址池不足，临时指定空闲子网完成检查，未改动已有网络。远端 CI、正式发布资产另行核验。本轮未执行生产升级、真实 AWS 或独立 Heyue 验收。

## 2026-12-15 Lightsail 服务器创建、导入与实例部署

- 基线为已发布并升级生产后台的 `v0.1.6`，本次候选 `v0.1.7`。增加 Ubuntu 计费创建确认、服务端专用凭据、SSH 可登录筛选、实例导入、失效目标移除和发行选择。升级自动添加 `lightsail_targets`。详见[版本说明](docs/releases/0.1.7.md)。
- 本地后端 279 项和 383 个子测试通过，跳过两项未配置的真实 SMTP 测试。前端 142 项测试、类型检查、生产构建、Django 系统及迁移检查、Compose 配置校验通过。Chromium 使用隔离的 Django 客户端模拟两条导入流程及部署、失联移除和历史保留。
- 本地 Fuwu 在实际 Lightsail 上创建一台新加坡 Ubuntu 24.04 测试机。首次开机发现云端引导脚本使用 `/bin/sh`，已将启动脚本改为兼容语法，补充回归测试，并在同一台机器上重放修正后的初始化段。未再次新建实例测试整机首次启动。已按实测跨区登录耗时延长等待窗口。
- 真实 SSH 验收使用公开 stable 的 Heyue `v1.2.6` Python 制品，核对清单与摘要后登记到隔离的本地发行仓库。从云端导入已通过登录验证的目标，提交任务至成功，目标机校验通过，`current` 指向 1.2.6。通过独立管理通道运行官方安装器，Nile 测试网络、回环地址下 API、Web 和 updater 服务均正常，初始化页与健康接口返回 200。未配置业务数据库、钱包或启动链上业务。正式 CI、发布资产和 Fuwu 生产升级单独验证。

## 2026-12-15 AWS 账号管理和 Lightsail 实例查询

- 基于已发布的 `v0.1.5` 准备 `v0.1.6`，新增「AWS 账号」菜单、系统设置和服务器部署快捷入口。凭据保存在独立受保护文件，使用 `aws.accounts.manage` 全局权限。
- 新增 STS 身份核验和按区域查询 Lightsail 实例。采用本地模拟 AWS 验证，不自动关联 SSH 目标或改动 S3 配置。详见[配置指南](docs/AWS_ACCOUNTS.md)。

## 2026-12-15 Lightsail 与普通 Linux 服务器手动部署

- 后续结果为 `v0.1.5` 已发布并完成生产在线升级。管理台显示 0.1.5，部署目标和历史接口均返回 200，未对真实主机执行 SSH 部署。

- 新增「服务器部署」和发行版本行内入口。操作员选择单个已发布制品、渠道和已登记的 SSH 目标，二次确认后可查看进度、结果及历史。需要 `release.storage.read`、`release.storage.deploy` 和项目授权。部署独立于发布、同步及回滚，不改 `latest`。
- 目标清单、私钥和主机公钥文件留在服务端。Fuwu 校验发行清单和制品后通过 SSH 传输，目标机重新校验大小和 SHA-256，调用预置项目脚本。SQLite 启动时创建 `deployment_jobs` 及索引，记录请求幂等状态和执行结果。中断任务不会自动重发。详见[服务器部署指南](docs/SSH_DEPLOYMENT.md)。
- 浏览器切换账号时发现发行状态查询偶发 HTTP 500。并发模拟在未使用部署功能时也复现了 SQLite 共享连接的取行异常。关闭发行仓库的预编译语句缓存并加入并发回归测试后，含部署查询和不含部署查询的两组本地模拟各 2400 次均返回 200。
- 初始开发工作树后端 268 项和 336 个子测试通过，跳过两项真实 SMTP 测试。前端 125 项测试、类型检查、生产构建、Django 检查、迁移漂移检查和 Compose 配置检查通过。Chromium 使用临时账号和模拟 SSH 验证提交、取消、刷新恢复、成功、失败及只读限制。另用本地子进程验证实际接收器和静态页示例脚本。未连接真实 AWS 主机、发布新版本或改动生产环境。
- 正式候选 `v0.1.5` 以远端 `v0.1.4` 为基线，仅引入本次部署功能和必要适配。上线前备份 SQLite，目标机接收器和业务脚本由操作员独立安装。详见[发行说明](docs/releases/0.1.5.md)。

## 2026-12-10 Fuwu 服务端发行轮询

- 生产入口 `fuwu-server` 每 5 分钟检查全部启用项目；针对每个仓库按数值版本升序处理比已发布记录更新的正式版本。
- 每版经现有 staging、SHA256 和存储验证后发布到 stable。单项目遇到失败时保留已完成的版本，后续版本待下一轮，其他项目继续检查。
- 发行管理页进入、切换项目和普通刷新只读取。显式手动同步仍可用。测试使用独立项目 `fuwu-release-poll-test` 和同名仓库。

## 2026-11-27 CI/CD 工作流重新设计

- CI 保留 push、pull request 和 reusable workflow 三种入口。后端、前端、代理和文档检查并行运行；CD 调用同一份 CI，只对精确源提交执行一次检查。
- CD 只响应三段版本标签和手动运行。发布前验证标签提交、版本字段、提交已进入 `main` 和所有制品 SHA256；手动运行默认只校验并打包，不创建 Release。
- CI 在 CD 调用时归档前端 dist，CD 直接复用该归档构建在线更新包，避免再次安装前端依赖和重复生产构建。
- 源码包、在线更新包和 `SHA256SUMS` 文件名保持现有下载契约。工作流发布权限只授予最终 Release 作业。

## 2026-11-27 移除 GitHub Actions 工作流

- 这是重新设计前的短暂中间状态，随后已恢复为新的 CI/CD 工作流；当前设计见上方记录。

## 2026-11-23 配置路径兼容修正与正式发布 0.1.2

- `v0.1.2` 固定提交 `bcec84936ba147d0ac4ded6ccc1f5d0e98d561b6`；[CI 45173550490](https://github.com/shiyi-log/fuwu/actions/runs/45173550490) 与 [CD 45174683717](https://github.com/shiyi-log/fuwu/actions/runs/45174683717) 均成功，[v0.1.2 正式 Release](https://github.com/shiyi-log/fuwu/releases/tag/v0.1.2) 已发布并为最新正式版。源码包与完整更新包按正式 `SHA256SUMS` 在本地独立核验通过。
- 配置 `FUWU_INSTALL_ROOT` 时，默认根配置文件和相对 GitHub 凭据路径以稳定安装根解析，确保切换活动版本后保留主机既有配置与全局 GitHub 授权。
- 显式配置文件和凭据环境覆盖继续优先；不设置安装根的本地运行行为不变。无 schema 迁移，现有更新 API 与包格式保持兼容。
- 本地验证：路径和 GitHub 授权定向测试 `29 passed`、`10 subtests passed`；完整后端 `193 passed`、`158 subtests passed`；前端 `82 passed`、Vben typecheck 与生产 build、Django check、迁移漂移检查、版本一致性、`uv lock --check`、Python 编译和 `git diff --check` 通过。生产已完成下述首次 bootstrap 与浏览器实际 `0.1.1 → 0.1.2` 在线更新，分别保留证据。

## 2026-11-23 管理台实际在线更新 0.1.1 → 0.1.2

- Chrome 既有 Fuwu 标签页使用原账号登录后，在“系统更新”页面点击“在线更新”并确认“开始更新”，创建任务 `9861f46ceac387b5a811072562937c51`。任务从 `0.1.1` 更新到 `0.1.2`，`startedAt=2026-11-23T12:51:53.283664Z`、`updatedAt=2026-11-23T12:52:23.036450Z`；页面与独立 HTTPS API 均读回 `status=succeeded`、`progress=100`、`errorCode=null`。
- SSH 独立读回 `current=/www/wwwroot/fuwu/releases/v0.1.2`，包清单 revision 为 `bcec84936ba147d0ac4ded6ccc1f5d0e98d561b6`，systemd active/enabled，本机与公网 `/healthz` 均返回 `0.1.2`。公网 HTML 及主脚本 `/jse/index-index-DV69LwBc.js` 与活动版本文件逐字节一致，脚本 MIME 为 `application/javascript`；根 `.cloud-revision` 运维标记同步为该精确提交。
- 更新后 SQLite `integrity_check=ok`，4 个项目、24 条发行、5 条 latest、1 个账号的业务计数保持不变。自动一致性备份 `/www/wwwroot/fuwu/data/backups/fuwu-9861f46ceac387b5a811072562937c51.sqlite3` 的父目录权限为 `0700`、文件为 `0600`，备份完整性为 `ok` 且业务计数相同。进一步对比自动备份与当前数据库的 `projects`、`releases`、`latest`、`account_users` 四表，业务记录逐行完全一致；检查只输出比较结果，不输出记录内容。
- `.env`、根配置及 GitHub 凭据内容与 bootstrap 备份一致，staging、logs 和 secrets 均在位，Nginx 配置一致。页面旧资源曾导致登录跳转失败，刷新当前资源后恢复；使用原凭据再次登录成功，没有执行密码变更或重置。
- 更新后刷新页面并重新登录，任务恢复显示“更新成功”、`0.1.1 → 0.1.2`，当前版本与最新版本均为 `0.1.2`，页面显示“已是最新版本”。视觉核验截图保存在 Git 忽略的本地证据 `data/run/online-acceptance-20261123/system-update-0.1.2.jpg`；未将账号或凭据写入文档。
- 本轮完成真实生产在线升级与成功状态恢复；未在生产注入故障验证 updater 自动回滚。SMTP 投递、独立 Heyue 全新安装及历史清理仍保留各自验收边界。

## 2026-11-23 首次生产 bootstrap 0.1.0 → 0.1.1

- 生产从旧 root 直接运行进程迁移为 `releases/current` 与 `fuwu-server.service`；已读回 systemd active/enabled、`current` 指向 `v0.1.1`、包清单 revision 为 `ab52d74fe79234944136b7d4ef7bdd7f12485c96`。这是首次 SSH 引导安装，不等同从管理台触发在线升级。
- 迁移前备份保存在 `/www/wwwroot/fuwu/.codex-deploy-bootstrap-20261123T122732Z`；SQLite `integrity_check=ok`，业务计数为 4 个项目、24 条发行、5 条 latest、1 个账号。`.env`、根配置与 GitHub 凭据文件内容核对一致；文档不记录秘密值。Nginx 配置未修改。
- 首次切换的公网验收因 Cloudflare 拒绝 Python 默认 User-Agent 进入引导脚本的自动回退分支；改用明确验收 User-Agent 后重试成功。该记录是 bootstrap 恢复证据，不作为在线更新器的生产失败回滚验收。
- 公网 API 的登录、用户信息、权限与项目读取均 HTTP 200。浏览器旧脚本动态 import 失败经重新加载当前静态资源恢复，随后使用原账号完成上文记录的真实在线更新；没有执行密码重置。

## 2026-11-23 发行页加载故障诊断

- 生产 `Heyue / stable` 管理读取使用既有管理员会话验证：状态与审计接口均 HTTP 200，约 1.0/1.2 秒；16 条发行的清单接口 HTTP 200，约 7.3 秒，48 个对象 HEAD 串行检查；匿名 stable `latest.json` HTTP 200。生产页面截图中的通用失败提示不能单独证明项目数据为空或权限错误。
- 本地修复候选将版本、状态、审计加载改为独立落地，失败提示指出对应模块、超时、401/403 或 HTTP 状态；保留请求代次保护以丢弃旧项目/频道响应。
- 发行列表的 S3 HEAD 改为并发检查（每次最多 16 条发行任务），单个 HEAD 超时上限为 2 秒；外部可替换对象存储接口仍沿用原调用签名。
- 新增前端部分请求失败回归测试、后端并发 HEAD 与 S3 超时传递测试。诊断时仅验证本地候选、未改生产；相关修复随后纳入本轮正式版本。生产真实响应仅作只读诊断，不含认证材料。

## 2026-11-23 Fuwu 自身版本检查入口（历史候选）

- 管理台新增按 `fuwu.update.manage` 权限控制的“系统更新”页面；`GET /api/system-update` 固定读取 `shiyi-log/fuwu` 最新正式 Release，并筛选版本、清理说明文本、限制响应和资产字段，不接受调用方 URL 或命令。
- 入口只检查并展示当前/最新版本、Release 说明及资产元数据；线上采用直接运行 `fuwu-server`，本次没有宿主更新器、可靠重启和回滚契约，因此不在 Web 进程内覆盖代码，也不执行生产安装或重启。
- 初始入口只检查版本；随后扩展为下方 0.1.1 正式在线更新器。初始版本检查实现及生产未部署的结论保留作历史，不代表当前线上能力。

## 2026-11-23 Fuwu 在线更新正式发布 0.1.1

- `v0.1.1` 固定提交 `ab52d74fe79234944136b7d4ef7bdd7f12485c96`；[CI 45172745086](https://github.com/shiyi-log/fuwu/actions/runs/45172745086) 与 [CD 45173416540](https://github.com/shiyi-log/fuwu/actions/runs/45173416540) 均成功，[v0.1.1 正式 Release](https://github.com/shiyi-log/fuwu/releases/tag/v0.1.1) 已发布；源码包与完整更新包按正式 `SHA256SUMS` 在本地独立核验通过。
- 管理台按 `fuwu.update.manage` 提供版本检查、确认后提交安装、任务进度与刷新恢复；后端通过 HTTPS POST 校验最新稳定 tag，并将安装交给独立 systemd transient worker。
- Release 包由精确 tag 对应提交构建，携带后端、前端 dist、更新清单及 `SHA256SUMS`；worker 校验元数据、下载大小、摘要、归档路径和包内版本后才安装。
- worker 依次准备新版本目录、创建 SQLite backup API 一致性快照、原子切换 `current`、重启 `fuwu-server.service`，并要求 `/healthz` 返回目标版本；切换后的启动/健康失败时回滚旧链接并验证旧版健康。更新器不替换 `.env`、数据库、staging、logs 或 secrets；无非兼容 schema 迁移。
- 旧 root 直接运行部署已完成上文记录的受保护宿主 bootstrap，建立版本目录和经 `current` 转发的 Nginx dist 链接、安装启用 systemd 单元并备份 SQLite。管理台实际触发更高正式版本 `0.1.2` 的在线更新已按上文任务记录独立验收，不由 bootstrap 或 Release 创建推断。
- 2026-11-23 本地候选验证：后端 `188 passed`、`158 subtests passed`；前端 `82 passed`，Vben typecheck 与生产 build 通过；Django check、迁移漂移检查、版本一致性、`uv lock --check`、Python 编译和 `git diff --check` 通过。活动版本权限检查允许受保护的 Python runtime 符号链接，仍拒绝 group/world writable 目标；SQLite 备份目录和文件分别强制 `0700`、`0600`。这些结果不替代精确提交 CI/CD 与生产验收。

## 项目目标

建设可供多个软件项目使用的通用发行管理服务，提供项目登记、发行、制品完整性校验、stable/beta 渠道指针、回滚、账号权限和操作审计。项目说明页面读取绑定原项目的 README，避免在 Fuwu 中重复维护安装和构建文案。

## 2026-11-06 本地恢复与启动

- 源码从 GitHub `main` 恢复，基线提交为 `019579ed594d8f89728421a5c2fa8ceeaa1ab6af`，版本为 `0.0.8`。
- 使用 Python `3.14.8`、uv `0.13.1`、Node.js `22.23.3` 和 pnpm `10.33.0`，已按锁文件安装前后端依赖；锁文件未修改。
- 修复 Vben 开发配置中写死的 `1122/1123` 端口：前端默认仅监听 `127.0.0.1:5666`，`/api` 保留路径代理到 `127.0.0.1:8088`；支持 `VITE_PORT`、`VITE_FUWU_API_PROXY`，端口冲突时明确失败。
- 从本机 2026-11-02 的 Fuwu 数据备份中复制 SQLite 到本地 `data/fuwu.sqlite3`，源备份保持不变。完整性检查为 `ok`；备份内账号、项目、发行记录均为零，因此初始化了新的本地 `admin`。随机密码仅保存在被 Git 忽略、权限为 `0600` 的本地私有文件中，未写入文档或提交。
- 2026-11-06 00:44（Asia/Shanghai）读回：前端首页 HTTP `200`；后端 `/healthz` HTTP `200`；经前端代理登录、查询个人资料、项目、系统设置、账号以及登出均为 HTTP `200`。数据库有 1 个本地账号、0 个项目、0 条发行记录；对象存储为 `MemoryObjectStore`。
- 本地检查：Django `check`、`makemigrations --check --dry-run`、Vben `typecheck`、生产 `build` 和 `git diff --check` 通过。
- 服务在本机后台运行；该记录仅证明本地启动与 API 联通，不代表生产部署、真实 S3 读写或发行下载验收，也不配置开机自启。

## 2026-11-10 自动读取与自动发布实测

- 本地使用既有 `5666/8088` 前后端端口；已核对监听进程目录并补登记到本机端口管理器。启动新代码前备份原 SQLite；原数据库无项目、发行或存储配置，本次仍使用 `MemoryObjectStore`。
- 通过前端 `/api` 代理完成真实 HTTP 登录、GitHub 账号及仓库访问校验，登记本地 `heyue` 项目并绑定 `shiyi-log/heyue`。GitHub 读取返回正式版 `v1.0.14`、revision `85cc0de44b1d007f7f9c5e665863578439a7d44b`，GitHub 发布时间为 `2026-11-08T08:03:08Z`。
- 首次 `POST /api/release-storage/sync-latest` 于 18:30:56（Asia/Shanghai）完成，HTTP `201`，耗时 `132.067s`；自动下载、protected staging、SHA256/大小校验、不可变对象写入及 HEAD 校验后更新 stable 指针。重复调用为 HTTP `200 already_published`，发行记录保持 1 条，未重复 staging。
- 匿名 HTTP `200` 读回 `latest.json`、版本化 manifest、`SHA256SUMS` 及两个完整资产。Docker 包 `534877370` 字节，SHA256 `6d126cd4c17206fc0e06f8fd3d8469fb55a96b639b80b0013133c7c49271f551`；Python 包 `2436429` 字节，SHA256 `4c9f8fda9f381bb37c4d049acfced93220c81bc12d98f10e579c1dcb8de88233`；manifest 摘要与 latest 声明一致，校验清单摘要及资产集合与 manifest 一致。
- 浏览器实际登录并进入发行页，自动发起同步；页面展示 `v1.0.14`、“已同步”、`latest`、`verified` 和发布审计。点击“立即检查并同步”直接执行并返回已同步，没有发布确认弹窗。
- 保持页面打开且不再点击，18:35:15（Asia/Shanghai）观察到五分钟定时器自动发起的同步完成，HTTP `200`，耗时 `4.275s`；发行记录及 remote staging 审计仍各 1 条。真实只读账号 GET latest 为 HTTP `200`；POST sync-latest 和越项目读取为 `403`；匿名 POST 为 `401`。临时只读账号已停用并撤销会话。
- 实测中补齐 Django `sync-latest` URL 注册；修复超时后下一次 `already_published` 不刷新清单的问题；GET/POST latest 共用资产名称归一化。后端全量 `139 passed`、96 subtests；Django check、迁移漂移检查、前端 focused Vitest `28 passed`、typecheck、生产 build 通过。
- 本次证据为真实私有 GitHub 读取、真实制品下载及本地内存存储发布；未测试 S3 写入或生产部署。内存对象会随进程退出丢失，SQLite 发行记录会保留。自动检查由打开的发行页驱动，每 5 分钟运行；未添加服务端常驻调度器。本地原始结果存于被 Git 忽略的 `data/run/live-test-20261110.json`，不包含密码或令牌。

## 2026-11-10 Fuwu 0.0.9 正式发行与线上部署

- `main` 提交 `6271b0769b296aa820acf44961f1f885bbd4d119` 的 CI run `42838556744` 成功；精确提交标签 `v0.0.9` 已推送，CD run `42839566021` 成功并创建正式 GitHub Release，包含源码归档及 `SHA256SUMS`。
- 正式源码包 SHA256 校验通过。生产备份位于 `/www/wwwroot/fuwu/.codex-deploy-backup-20261110T152351Z`，目录权限为 `0700`；包含旧源码归档、SQLite 一致性快照、`.env`、Secrets 与 revision。快照 `integrity_check=ok`；部署前后 `projects=2`、`releases=7`、`latest=2`。5.1 GB staging 未更改。
- `admin@3.0.199.9:/www/wwwroot/fuwu` 已部署提交 `6271b0769b296aa820acf44961f1f885bbd4d119`；`uv sync --frozen --no-dev`、Django `check` 通过，迁移漂移检查显示无变化，运行包版本为 `0.0.9`。原有 root `fuwu-server` 进程已重启。
- 生产本机与公网 `/healthz` 均 HTTP `200`；首页已切换到 `index-index-5ZzUQ4Ae.js`；匿名 `POST /api/release-storage/sync-latest` 返回预期 `401`。生产自动同步功能尚未用已认证账号执行写入验收。
- 线上 Heyue stable `latest.json` 仍为 `1.0.7`、revision `a26ceb9e9b0501cac31b93de75323bfb0dff509f`；GitHub 最新正式版为 `1.0.14`。本次升级的是 Fuwu 服务，未推进 Heyue stable 指针。

## 2026-11-11 邮箱验证码找回密码候选

- 本地版本已推进到 `0.1.0`；只形成工作树候选，尚未创建 tag、GitHub Release 或生产部署。
- 登录支持邮箱或原用户名；新增公开的邮件验证码发送和密码重置端点。账号表保留原结构；SQLite 幂等增加验证码、限速和安全事件表。
- 验证码为 6 位数字，有效期 10 分钟；每个邮箱冷却 60 秒、每小时最多发送 3 次、5 次错误后作废。数据库只存 `DJANGO_SECRET_KEY` HMAC 摘要；成功重置会撤销全部会话。服务器本机 `set-superadmin-email` 命令可将现有超级管理员改用邮箱名登录。
- SMTP 通过部署环境配置，找回 API 除 loopback 外要求 HTTPS。可信 TLS 反向代理覆盖 `X-Forwarded-Proto` 后，可显式开启 `FUWU_TRUST_X_FORWARDED_PROTO`。
- 后端全量 `160 passed`（包含本机恢复脚本）；Django check、migration drift check、`uv lock --check`、`uv build`、compileall、Compose config、前端 typecheck/build 和 `git diff --check` 通过。API 邮件验证使用 Django locmem backend；真实 SMTP 投递尚未验证。
- 生产尚未部署 `0.1.0`；现有管理员邮箱与 SMTP 生产配置仍待设置。线上 Heyue stable 当前仍为 `1.0.7`，未执行生产自动同步。

## 2026-11-11 本机密码恢复脚本

- 在 `0.1.0` 工作树候选中新增 `scripts/reset_password.sh`，调用 `python -m fuwu_service.accounts reset-password`；支持邮箱或旧用户名，密码双次隐藏输入，不接收明文密码参数。
- 必须用 `--database` 或 `FUWU_DATABASE` 指定现有账号数据库，以 SQLite `mode=rw` 打开且先验证账号表；缺失/未初始化数据库、未知/停用账号或无法隐藏输入的终端会失败退出。
- 恢复事务只更新目标账号密码哈希、撤销该账号会话与找回验证码、清理账号级登录限流并记录 `host-cli` 审计；账号角色和启用状态不变。输入期间账号身份变化时拒绝提交。
- 专项 `12 passed`、6 subtests；全量 `160 passed`、106 subtests；Django check、migration drift check、Shell 语法与 `git diff --check` 通过。使用临时数据库和随机合成密码运行真实 PTY 流程，确认双次输入不回显、新密码可登录、旧密码/会话/验证码失效，审计写入且无关数据保持一致。未执行本地真实账号或生产账号的密码重置。

## 2026-11-11 本地数据库补齐与路径固定

- 核对根目录 `fuwu.sqlite3` 为空库，实际本地数据库为 `data/fuwu.sqlite3`。先通过 SQLite backup API 创建 `data/backups/before-local-init-20261111T142402Z.sqlite3` 一致性快照（备份目录 `0700`，文件 `0600`），再运行现有 repository、账号和管理存储的幂等初始化。
- 实际数据库增加 `account_password_reset_codes`、`account_password_reset_limits`、`account_security_events` 三张表。初始化前后所有既有表的行逐项一致，账号及密码哈希未修改；保留 2 个账号（1 个启用管理员、1 个停用测试账号）、1 个项目、1 条发行、1 条 latest，`integrity_check=ok`。
- 创建被 Git 忽略、权限 `0600` 的本地 `.env`，固定实际数据库和 staging 的绝对路径，并生成本地独立随机 Django 密钥；未配置 SMTP。密码恢复脚本读取根目录 `.env`，命令行 `--database` 仍优先。服务启动需使用 `uv run --env-file .env ...` 读取同一配置。
- 本轮未启动服务、未重置管理员密码、未修改生产环境。

## 2026-11-11 线上管理员密码恢复与登录验收

- 经当前可用 SSH 身份核对 `admin@3.0.199.9`：生产服务仍运行 `0.0.9 / 6271b0769b296aa820acf44961f1f885bbd4d119`，实际数据库为 `/www/wwwroot/fuwu/fuwu.sqlite3`。部署账号模块 SHA256 与发布提交一致；唯一启用的超级管理员为 `admin`。
- 23:01（Asia/Shanghai）通过 SQLite backup API 创建 `.codex-account-recovery-20261111T150119Z/fuwu.sqlite3` 一致性备份，目录 `0700`、文件 `0600`。新密码通过加密 SSH 标准输入传入，调用已部署版本的 PBKDF2 哈希方法；在同一事务内更新密码、撤销 32 个旧会话、清理目标账号登录限流，并向既有 `operation_logs` 写入 `host_password_reset / host-cli` 审计。没有升级服务源码或增加数据库表。
- 恢复后 `integrity_check=ok`；账号角色和启用状态保持一致，原有 2 个项目、7 条发行、2 条 latest、27 项制品逐行核对保持一致。恢复 request ID 为 `host-recovery-9dc1e1d63efeaedee8fa4277`，不含凭据。
- 通过公网 HTTPS 使用新密码登录、读取个人资料、项目、账号、系统设置及健康检查均 HTTP `200`；身份为 `admin`、角色含 `superadmin/super`，运行版本读回 `0.0.9`。API 测试会话已登出。
- 浏览器已实际登录 `https://fuwu.1213.cc` 并进入项目列表，显示超级管理员、Bark 和 Heyue 两个项目；浏览器会话为用户保留。新密码独立保存在本机 Git 忽略的私有文件，权限 `0600`，与本地开发账号分开。

## 2026-11-16 0.1.0 集成与发布验证

- 分支 `codex/release-0.1.0` 合并既有邮箱恢复成果与核心拆分，保留 `core` 兼容导出；前端产品版本、Compose 与示例配置统一为 `0.1.0`。
- 修复代理连接继承 loopback 安全例外、找回页重复提交及离页异步响应；Nginx 新增 `/releases/` 流式代理与显式可信来源配置，Compose 注入随机 Django 密钥并默认仅回环发布端口。
- 已接入 CI 的 Fuwu 组件/单元测试与产品版本检查；真实 SMTP 配置当前缺失，用户已确认暂不可用，邮件实际投递不计为通过。
- 本轮生产只读基线为 `0.0.9 / 6271b076`，4 个项目、22 条发行、67 个制品；S3 latest/manifest HEAD/GET 已读回。该快照与早期历史不同，升级前还须重新冻结数据库与渠道指针。
- 本轮后端全量 `167 tests / OK`；前端 `6 files / 73 passed`、typecheck 通过，指定 Node `22.18.0` / pnpm `10.33.0` 生产构建通过；Django check、迁移漂移、uv lock/build、Python/Shell 编译和产品版本检查通过。
- 真实 S3 隔离发布完成：两版发布、幂等重放、同版本冲突与不可变对象保护、HEAD/GET、回退指针 `0.1.0 → 0.1.1 → 0.1.0` 均通过。独立前缀 `fuwu-acceptance/20261116-e50412c2c354` 保留 7 个对象共 2386 字节；生产 5 条渠道指针的数据库内容和 S3 摘要前后相同。
- 隔离 Docker 真实 Nginx + API 验证通过：双层 TLS、HTTP/伪造协议头拒绝、两个下载入口的 GET/HEAD、cache、大小与 SHA256、未知路径 404；无宿主端口暴露，测试容器已清理。
- 旧版前端 dist 取消 Git 跟踪；源码归档仅含源码，部署使用本轮指定工具链构建的独立前端产物。
- 正式标签 `v0.1.0` 固定 `3172ed198d01c86771dc50aae382820950c13d94`；[CI 43745268674](https://github.com/shiyi-log/fuwu/actions/runs/43745268674) 四个任务通过，[CD 43745536296](https://github.com/shiyi-log/fuwu/actions/runs/43745536296) 复用精确提交 CI 并发布 [v0.1.0](https://github.com/shiyi-log/fuwu/releases/tag/v0.1.0)。源码包 SHA256 `93890445b48e4562f668501cfffa7f691874a386df249bb15d3a13fcbe60653b`，独立 `frontend.tar.gz` SHA256 `f702bba94b7b55f6fc882f74dfda8d7952b13a29d4394c43d788d8027e3afd28`；均从 Release 重新下载并核验。
- 生产已运行 `3172ed1 / 0.1.0`。升级前一致备份及回退说明位于 `.codex-deploy-010-20261115T181604Z/`（目录 0700、敏感文件 0600）；旧源码、dist、SQLite、配置与 Nginx 已保留。原有各表行摘要相同，仅增加三张恢复表；4 项目、22 发行、67 制品、5 latest 与 staging 112 文件（10,328,589,342 字节）保持不变。旧版本在迁移后数据库隔离副本上的回退兼容演练通过，未对生产做破坏性回退。
- 生产沿用既有单进程启动方式，并保存精确重启/回退操作说明；未配置开机自启。源站仅信任 Cloudflare 官方 22 段来源的单值协议头，API 仍仅监听回环；普通 HTTP 与伪造协议头返回 `400 secure_transport_required`。生产 Django 随机密钥与代理信任配置已设置，未输出或提交秘密值。
- 公网登录、个人资料、项目、账号、设置、发行和审计接口均 HTTP 200，运行信息读回 `0.1.0`，验收会话已登出。浏览器验证邮箱/旧用户名登录提示及忘记密码导航。HTTPS 找回端点对未登记测试邮箱返回预期统一 200，未发送邮件。
- 公网 Heyue stable 保持 `1.0.24`。外部完整下载 Docker 包 541,511,588 字节（SHA256 `7653a45fb5b675cd685fbb7a4c70dc545c233e77fe85a12b8e5af6527e6ba207`）及 Python 包 2,460,393 字节（SHA256 `ea54c693cfe289328d0a1fc9046e7ae24b8085022f330360823325f585d98d64`），匹配 manifest、SHA256SUMS 与下载响应。两种路由的 GET/HEAD、长度、不可变缓存及 Bootstrap 摘要均通过；这不代表本轮重新执行了 Heyue 全新安装。
- 真实邮件投递仍因用户暂未提供 SMTP 配置而未验收；除该外部条件外，本版开发、正式发布、生产升级与上述下载验收完成。

## 当前基线

| 项目 | 当前记录 |
| --- | --- |
| 源码版本 | 最新正式版与生产均为 `0.3.4 / a62b399d2b876aa26efcfecf43cc115f779d0238`。本次管理台从 `0.3.2` 直接升级，台账提交不改变发行标签。 |
| 版本格式 | 三段数字，每段一位；`0.0.9` 后进位为 `0.1.0` |
| 后端 | Python 3.14、uv、轻量 HTTP 服务、Django 适配器 |
| 前端 | Vben Admin 5.7.0、Vue 3、Ant Design Vue |
| 前端工具 | Node.js 22.18.0、pnpm 10.33.0 |
| 业务数据 | 当前使用 SQLite；MySQL/Redis repository adapter 尚未实现 |
| 对象存储 | 可替换接口；S3 兼容 provider 使用 AWS SigV4 |
| 发布基线 | [v0.3.4 版本记录](docs/VERSION_HISTORY.md#034-运营日志索引项目接入和前端依赖2026-12-26-utc)。组织 CI/CD、正式资产摘要、生产更新、双域名下载和旧页补测均已核验。真实 SMTP 未验收。 |
| 本机部署证据 | `0.0.4` 的 API、前端镜像已无缓存重建；Docker 配置校验通过；完整运行态仍需单独记录 |
| 云端部署证据 | [生产升级与验收](#fuwu-034-生产升级与验收)记录了单次更新、服务恢复、日志索引及旧标签页补测。保留旧版恢复目录，本轮未执行回滚。 |
| 远端引用 | [Fuwu v0.3.4](https://github.com/shiyi-work/fuwu/releases/tag/v0.3.4) 对应 `a62b399`。验收时 Heyue stable 为 `v1.2.15`，与上游正式版一致。 |

## 里程碑

| 编号 | 目标 | 状态 |
| --- | --- | --- |
| M0 | Vben 基础、项目/API 文档和 CI 建立 | 已完成 |
| M1 | Django 适配、SQLite repository、账号与项目权限 | 已完成；以当前测试结果复核 |
| M2 | SigV4 对象存储、受保护 staging 发布、回滚和审计 | 本地实现完成；真实云存储需单独验收 |
| M3 | 项目导航、发行管理、日志、系统设置与原项目说明读取 | 已验证生产登录、项目范围、发行查询与运营日志，详见[生产验收](#fuwu-034-生产升级与验收)。 |
| M4 | Docker Compose 构建及健康检查 | 本机 `0.0.3` 发布基线镜像无缓存重建；API、前端和 MySQL 健康检查通过，Redis 运行中但未配置健康检查；账号登录也已本地验证 |
| M5 | 清理公开仓库全部可达历史和发行元数据 | `main` 已对齐；`v0.0.3` 标签和 GitHub Release 已创建，云端部署仍需单独验收 |
| M6 | GitHub 授权、远端 Release staging、根目录配置和成员管理 | 远端 staging 与成员管理本地实现完成；当前候选改为系统设置全局 PAT，接口和文档正在复核；真实 PAT、对象存储、云端部署和客户端验收仍需单独记录 |
| M7 | 前端安全性改进：统一会话过期处理和重定向安全防护 | 开发中；`0.0.5` 版本 |

## API 文档登记

| 接口组 | 方法与路径 | 身份/权限 | 请求与响应 | 错误行为 | 实现或验证依据 |
| --- | --- | --- | --- | --- | --- |
| 健康检查 | `GET /healthz` | 公开 | 返回服务状态 | 固定健康响应 | `fuwu_service/api.py`、`release_api/urls.py` |
| 账号 | `/api/auth/*`、`/api/user/info`、`/api/roles`、`/api/users*` | 会话；账号管理需 `users.manage` | 登录、登出、账号、角色和密码操作 | 固定认证与权限错误 | `fuwu_service/accounts.py`、`fuwu_service/api.py` |
| 邮件验证码找回 | `POST /api/auth/password-reset/code`、`POST /api/auth/password-reset` | 公开；HTTPS 或 loopback | 向账号邮箱发送 10 分钟验证码，验证后重置密码并撤销会话 | 对未知邮箱返回相同响应；验证码只保存 HMAC 摘要并限时、限次、限发 | `fuwu_service/accounts.py`、`fuwu_service/auth.py`、`release_api/urls.py`、`tests/test_accounts.py`、`tests/test_auth.py` |
| 项目 | `/api/projects*`、`GET /api/projects/{id}/documentation` | 已登录查询；写操作需 `projects.manage` 和项目范围 | 通用仓库元数据；项目说明接口按绑定仓库读取原始 README | 非法项目输入、未授权 GitHub 或上游失败均使用固定错误；不回显令牌和上游正文 | `fuwu_service/projects.py`、`fuwu_service/github_auth.py`、`fuwu_service/api.py`、相关测试 |
| 发行 | `/api/releases` | `release.storage.read` 和项目范围 | 按项目/渠道返回版本、摘要、制品与 HEAD 状态 | 固定查询与授权错误 | `fuwu_service/release_service.py`、`tests/test_core.py` |
| 存储任务 | `/api/release-storage/status`、`/publish`、`/rollback`、`/audit` | 分别为 `read`、`publish`、`rollback` 权限；回滚需超级管理员确认 | staging 引用、不可变发行、latest 指针和审计 | 请求冲突、存储校验失败及恢复待核对均使用固定错误 | `fuwu_service/release_service.py`、`fuwu_service/staging.py`、`fuwu_service/object_store.py`、`tests/test_publish_consistency.py` |
| 操作日志 | `GET /api/logs` | `logs.read` 和项目范围 | 结构化操作记录 | 固定查询错误；不记录请求正文或令牌 | `fuwu_service/administration.py`、`tests/test_management_api.py` |
| 系统设置 | `GET/PATCH /api/settings`、`PATCH /api/settings/storage` | 登录查询；更改需 `settings.manage`；凭据配置还需超级管理员和安全连接 | 通用偏好、非敏感存储目标及服务端凭据配置 | 凭据未进入响应、数据库或日志 | `fuwu_service/storage_settings.py`、`release_api/urls.py`、`tests/test_storage_settings.py` |
| GitHub 全局授权 | `/api/settings/github-authorization` | `settings.manage`；写操作需安全连接 | 校验 GitHub 账号；只返回安全身份元数据；远端 staging 按项目登记仓库使用该授权 | PAT 不进入数据库、日志或 API 响应；撤销全局授权并清除受保护凭据记录 | `fuwu_service/github_auth.py`、`fuwu_service/api.py`、`tests/test_github_authorization_api.py` |
| Fuwu 在线更新 | `GET/POST /api/system-update`、`GET /api/system-update/jobs/{jobId}` | `fuwu.update.manage`；POST 还需 HTTPS | 查询最新正式版、提交已确认更新、读取持久任务状态；worker 校验 GitHub 包、备份 SQLite、切换版本、重启并检查版本健康，必要时恢复旧版本 | 固定上游、拒绝重定向、限制响应与归档、摘要校验；工作树不暴露下载 URL；需宿主 bootstrap | `fuwu_service/system_update.py`、`fuwu_service/api.py`、`frontend/apps/web-antd/src/views/system-update/index.vue`、`tests/test_system_update.py` |
| 远端发行发现与自动同步 | `GET /api/release-storage/latest`、`POST /api/release-storage/sync-latest`、`GET /api/release-storage/sync-jobs/{jobId}`、`POST /api/release-storage/stage-remote` | 读取 latest 需要 `release.storage.read`。同步、任务查询及暂存需要 `release.storage.publish`，均受项目范围限制。 | 发行页进入和普通刷新只读。手动同步返回 202 和任务编号，查询时携带项目 ID。服务端独立轮询已启用项目。 | 相同版本不同内容拒绝覆盖。仅允许 GitHub HTTPS 来源，不返回下载地址或凭据。 | [接口说明](docs/API.md)、`fuwu_service/release_jobs.py`、`fuwu_service/release_polling.py` |
| 更新器读取 | 对象存储 HTTPS `GET .../latest.json`；服务代理 `GET /api/downloads/{project}/{channel}/latest.json` | 匿名只读 | stable latest 指向不可变 v1 manifest；服务代理校验数据库、manifest 和指针摘要 | 客户端验证 SHA256 后暂存；latest 不缓存 | `fuwu_service/release_service.py`、`fuwu_service/server.py`、`release_api/views.py`、`tests/test_public_latest.py` |
| Fuwu 对外下载 | `GET /api/downloads/{project}/{version}/{filename}` | 公开；仅已发布 stable 制品 | 由数据库发行记录解析 manifest、`SHA256SUMS` 和资产，再用服务端凭据流式读取；兼容 `vX.Y.Z` 版本段并归一化为数字版本 | 未发布版本、未知资产和路径遍历固定返回 404；不暴露对象存储凭据 | `fuwu_service/release_service.py`、`fuwu_service/server.py`、`release_api/views.py`、`tests/test_public_latest.py`、`tests/test_public_download.py` |

| Heyue 匿名 Bootstrap | `GET`、`HEAD /api/downloads/heyue/bootstrap/install.sh` | 公开；固定 Fuwu 引导资源 | 返回带 `X-Fuwu-SHA256` 的固定 shell 引导；引导在本地校验 stable latest、manifest、SHA256SUMS 和 Python 归档后运行已校验安装器 | 只允许 GET/HEAD；资源不可用为 503；不接受 GitHub、对象键或凭据 | `fuwu_service/bootstrap.py`、`fuwu_service/heyue_bootstrap.sh`、`fuwu_service/server.py`、`release_api/views.py`、`tests/test_public_latest.py` |
| Heyue Python Bootstrap | `GET`、`HEAD /api/downloads/heyue/bootstrap.py` | 公开；固定 Python 包装引导 | 先校验 shell 引导响应摘要，再进入完整 stable 发行链 | 只允许 GET/HEAD；资源不可用为 503；不接受 GitHub、对象键或凭据 | `fuwu_service/heyue_bootstrap.py`、`fuwu_service/bootstrap.py`、`fuwu_service/server.py`、`release_api/views.py`、`tests/test_public_latest.py` |

详细字段、请求样例、权限、错误码与行为见 [API 接口文档](docs/API.md)。尚未生成独立 OpenAPI schema。

## 版本与发布记录

| 日期 | 变更 | 验证状态 |
| --- | --- | --- |
| 2026-12-26 | [v0.3.4](docs/releases/0.3.4.md) 日志索引、接入指南与前端依赖更新 | 组织正式发行后，生产由 `0.3.2` 直接升级至 `0.3.4`。详见[生产验收](#fuwu-034-生产升级与验收)。 |
| 2026-11-23 | 正式发布 `v0.1.1` 在线更新器与 `v0.1.2` 稳定配置路径修正；生产首次 bootstrap 后从管理台实际在线更新至 `0.1.2` | 两版精确提交 CI/CD、Release 和源码/完整更新包 SHA256 独立核验通过；`0.1.2` 后端193/158 subtests、前端82/typecheck/build通过；浏览器任务 succeeded/100%，HTTPS API、systemd、当前清单、健康版本、静态文件、数据库与自动备份、配置保持及刷新恢复读回通过；生产未故障注入验收回滚 |
| 2026-10-23 | 增加匿名 stable `latest.json` 服务代理，严格绑定已发布数据库记录与不可变 manifest；补充 Django 与轻量 HTTP 路由 | 本地 `tests/test_public_latest.py`、`tests/test_public_download.py`、`tests/test_api.py` 共 8 passed；线上部署待从 GitHub 拉取新 revision 后复核 |
| 2026-10-23 | 修复 GitHub Release 远端 staging 的长耗时请求：前端单独配置 15 分钟超时、代理模板 20 分钟超时；仅 408/504 或无 HTTP 状态的网络中断保留 staging 引用继续发布；项目或频道切换会丢弃旧上下文；轻量服务吞掉已断开的响应管道错误；待确认的 staging 禁止重复下载 | 后端 `115 passed, 88 subtests passed`；前端 Vitest `32 passed`、typecheck、生产构建、Django check、migration check、compileall、`git diff --check` 均通过；未将此本地候选直接当作线上部署证据 |
| 2026-10-24 | 增加按项目登记仓库自动发现最新正式 GitHub Release，并支持 `latest:true` 服务端下载到受保护 staging；前端提供一键发现、下载和预填发布表单，仍需显式 publish | 后端全量 `120 passed`、88 项子测试；前端 latest focused Vitest、typecheck、生产构建和 `git diff --check` 通过；远端部署与 Bark 线上 staging 待本轮单独验收 |
| 2026-11-10 | 发行页自动读取 GitHub 最新正式版；发布权限用户自动 staging、校验并发布；只读 latest 查询改用 `release.storage.read`；服务端阻止降级和同版本不同内容覆盖 | 后端 `139 passed`、96 subtests；Django check、迁移漂移检查、前端 focused Vitest `28 passed`、typecheck、生产构建通过；真实 Heyue `v1.0.14` 下载、内存存储自动发布、重复跳过、匿名下载摘要和浏览器验收通过；S3 与生产部署未验证 |
| 2026-10-24 | 兼容 Heyue 对象键映射到匿名 API 时的 `vX.Y.Z` 版本路径；只归一化单个前缀 `v`，仍由核心版本校验和已发布资产白名单决定 | 本地公开下载、Django、轻量 HTTP 路由 `9 passed`；远端 `4354f28` 重启后 `v1.0.4` manifest/SHA256SUMS HTTP 200；8000 未监听 |
| 2026-10-24 | 发布 Fuwu `v0.0.7` 并修复 Heyue Bootstrap 的 stable/manifest 身份绑定与固定安装 argv；远端运行文件同步到 `4844ae4` | 本地 `127 passed`、92 subtests、Django check、`uv lock --check`、`uv build`、Shell/Python Bootstrap 语法和真实远端 `--help` 演练通过；远端 `127.0.0.1:8088` 健康、8000 未监听；Heyue stable 保持 `v1.0.4` |
| 2026-10-24 | 修复 Heyue Shell Bootstrap 的 TTY 继承：不再用 `python3 - "$@" <<'PY'` 让 Python 源码占用标准输入，而是写入受保护临时文件后启动，保证交互安装器继承真实终端 | 本地 `133 passed`、94 subtests、Shell/Python 编译、`uv lock --check`、`uv build`、PTY 回归和 `git diff --check` 通过；待创建 `v0.0.8` 标签、GitHub Release、部署并做远端安装复验 |
| 2026-10-25 | `v0.0.8` 已完成 GitHub Release、生产部署和线上 Bootstrap 读回；Fuwu 生产 revision `468972d`，线上 `install.sh` SHA256 为 `3df052860ee2c98fe1fa8d3595d4bd124f15128154c4f3b81e76c97c580a2a5d` | 生产 `healthz` HTTP 200、8088 监听、8000 无监听，线上 Shell `bash -n` 通过；Heyue 测试服务器的修复后完整安装和初始化仍需独立复验 |
| 2026-10-24 | 将 Heyue 构建说明明确为固定 Bootstrap 安装连接；同一连接每次读取 stable/latest 并自动跟随最新稳定版，版本化地址保留用于锁定版本和审计 | 文档与现有 `/api/downloads/heyue/bootstrap.py`、`bootstrap/install.sh` 契约一致；本轮仅更新说明，未改变下载或发布逻辑 |
| 2026-10-24 | 项目说明页改为读取绑定原项目的 README；Fuwu 不再复制维护 Heyue 安装说明，保留原有项目字段以兼容既有记录 | 后端全量 `132 passed`、`94` 项子测试，Django check、前端 typecheck、生产构建和 `git diff --check` 通过；真实私有仓库读取、浏览器验收和线上部署仍未完成 |

当前包版本来自 `pyproject.toml`；版本摘要、兼容性、迁移和验证状态见[版本记录](docs/VERSION_HISTORY.md)。标签或镜像存在不等于 CI、真实对象存储或外部客户端验收通过。

## 设计决定

- 每个项目固定绑定一个代码仓库，项目范围、发行记录和渠道指针相互隔离。
- 发布只接受受保护 staging/job 引用；上传前校验 manifest、版本、revision、大小和 SHA256。
- 不可变对象上传后逐个 HEAD 核对；全部通过后才更新 `latest.json`。
- 同一项目和版本出现不同发行摘要时拒绝覆盖；回滚只移动指针，不删除历史对象。
- AWS 密钥仅从受保护服务端来源读取。系统设置保存的凭据使用 root 所有、`0600` 文件；前端只显示受限权限下的脱敏 Access Key 提示，不回显 secret/token。
- SQLite/S3 之间没有分布式事务；多实例部署前需实现共享事务仓库、跨实例锁和持久化恢复任务。
- 对象存储 provider 凭据只用于服务端写操作；安装器和更新器始终匿名 HTTPS 读取。

## 风险与依赖

- 当前业务数据仍使用 SQLite。Compose 中启动 MySQL/Redis 不表示应用数据已迁移到对应服务。
- 本地单测与 Docker 健康检查不能替代真实 AWS 读写、匿名客户端下载或生产迁移验收。
- Git 历史重写不能清除外部 fork、缓存、既有克隆和第三方保存的发行资产副本。
- 公开历史清理需要逐一复核所有分支、标签、PR 正文、Release 说明和资产；标签触发的发布工作流必须避免意外重复发布。

## 验证证据

| 日期 | 范围 | 结果 | 限制 |
| --- | --- | --- | --- |
| 2026-12-26 | 管理台升级、历史资源和登录 | [生产与补测记录](#fuwu-034-生产升级与验收)。升级自动恢复，Nginx 修复后两组旧页无刷新退出和重登通过。 | 补测使用正式包重建页。原升级页遇到旧脚本 404 后已刷新，未执行生产回滚。 |
| 2026-12-22 | Fuwu `0.3.2` 生产在线升级、Heyue `v1.2.14` 迁移/发布、Nginx 分流与双域名公网下载 | Fuwu 更新任务 `384e451294af717e67d608d121d00401` succeeded/100%；`/api/runtime-status` healthy；Heyue 项目绑定、GitHub 组织读取授权、stable 指针、对象 HEAD、审计、Docker/Python 完整下载和两个 Bootstrap 在 `fuwu.ylwg.me` 与 `fuwu.1213.cc` 均通过 | 未执行 Heyue 独立全新安装或生产业务启动；未做生产故障注入回滚；SMTP 仍未验收 |
| 2026-11-23 | Fuwu `0.1.1`、`0.1.2` 正式发布、首次宿主迁移与管理台在线更新 | 两版精确提交 CI/CD 与正式资产摘要独立核验通过；Chrome 实际创建更新任务 `9861f46ceac387b5a811072562937c51`，`0.1.1 → 0.1.2` succeeded/100%，独立 HTTPS API 同结果；current/manifest、systemd、健康版本、HTML/JS、数据库与自动备份完整性、配置保持及刷新后任务恢复均通过 | 首次 bootstrap 经 SSH 完成，后续升级由管理台真实触发；未生产故障注入验收 updater 自动回滚；SMTP 与独立 Heyue 客户端验收范围不变 |
| 2026-10-23 | Heyue v1.0.2 远端 Fuwu 发布与公开下载 | 远端 Fuwu 从绑定 Release 下载并校验 5 个资产，发布 HTTP 201；稳定发行记录、manifest、`SHA256SUMS` 和不可变对象已写入 S3；线上服务 revision `d64a89b` 在 `127.0.0.1:8088` 提供匿名 `/api/downloads/heyue/1.0.2/...`；外部 HTTPS 对 Docker、前端、安装器、Python 和源码归档均返回 HTTP 200，大小与 SHA256 全部匹配；项目构建说明已改为 Fuwu 地址且不含 GitHub 下载 URL | S3 bucket 原生匿名 GET 仍返回 403，因此公开下载由 Fuwu 代理流式提供；未将管理员账号、PAT、AWS 密钥或其他凭据写入记录；Heyue 客户端实际安装/升级仍需独立验收 |
| 2026-10-24 | Fuwu `v0.0.7` 远端部署与 Bootstrap 验收 | 远端运行文件 SHA256 与提交 `4844ae4` 一致；进程恢复在 `127.0.0.1:8088`，`/healthz` HTTP 200，`8000` 无监听；匿名 Bootstrap `--help` 真实执行返回 0；近期日志错误模式 0，敏感凭据模式 0 | Heyue `v1.0.5` 尚未冻结；stable/latest 保持 Heyue `v1.0.4` |
| 2026-10-21 | 0.0.3 正式发布本机验证 | 发布提交 `566603e` 的功能代码沿用已验证基线；82 项 pytest、Django check、迁移漂移检查、Python 编译和 `git diff --check` 通过；无缓存重建 `fuwu-api:0.0.3` 与 `fuwu-frontend:0.0.3`，前端使用 Node.js 22.18.0 / pnpm 10.33.0 构建；API、前端、MySQL 健康检查为 healthy，Redis 运行中但未配置健康检查；API `/healthz`、登录、用户信息、登出和前端首页访问通过，未认证 `/api/` 代理按预期返回 401 | 本机 SQLite 初始化账号仅用于验收并在结束时清除；MySQL/Redis 未接入业务仓库；云端主机状态未检查；真实对象存储和外网 HTTPS 未验证 |
| 2026-10-21 | 0.0.4 实现与发布验收 | `HEAD cfc2de2` 精确提交；`uv run --frozen pytest -q` 为 102 passed、80 subtests passed；Django check、迁移漂移检查、Python compileall、`git diff --check`、前端 typecheck/build、`docker-compose config` 和 API/frontend 无缓存镜像构建均通过；CI run `39505736490`、CD run `39505984483` 成功；GitHub `v0.0.4` Release 含源码归档与 `SHA256SUMS`，归档校验通过；远端 staging 的 checksum、manifest、清理、授权 header 与普通 publish 消费由 mock GitHub 测试覆盖 | 未使用真实 GitHub PAT 验证私有 Release；未执行真实对象存储写入、云端部署或生产客户端验收；本机未使用仓库声明的 Node.js 22.18.0 / pnpm 10.33.0 进行交互式前端构建，但 Docker 构建使用声明版本 |
| 2026-10-21 | GitHub `v0.0.3` 发布工作流 | CD run `39484401604` 成功：精确标签校验、成功 CI 复用、源码归档、`SHA256SUMS` 校验和复核及 GitHub Release 创建全部通过 | 仅证明 GitHub Release 与源代码包；不代表云端部署或真实对象存储验收 |
| 2026-10-20 | Docker 运行状态 | `fuwu-api:0.0.3` 与 `fuwu-frontend:0.0.3` 容器 healthy；API `/healthz` 与前端首页 HTTP 检查成功 | 当时为既有镜像，不包含后续源码改动；不代表生产或对象存储验收 |
| 2026-10-20 | 历史清理候选审计 | 已发现历史路径和消息仍有规则命中，候选尚未满足推送条件 | 远端 refs 未改写 |
| 已完成 | GitHub Actions | 发布基线的文档、Python 3.14/Django/测试和 Vben 前端 typecheck/build 全部通过 | 仅证明该提交的仓库 CI |
| 2026-10-21（历史） | 真实对象存储与云端部署 | 当时待补；后续准确请求、主机和服务证据见 2026-12-22 条目 | 该行不代表当前状态；Heyue 独立全新安装、生产业务启动、故障注入回滚和 SMTP 仍按最新条目保留未验收边界 |

## 下一步

1. 运维提供受保护 SMTP 配置与测试邮箱后，补真实投递、验证码找回与旧会话失效验收。
2. 按部署环境维护 Cloudflare/可信代理来源列表；当前宿主已由 `fuwu-server.service` 管理并启用开机启动，今后升级继续保留任务、版本、备份及健康证据。
3. 服务端已独立按五分钟间隔轮询。多实例部署前仍需验证共享任务状态、跨实例互斥和中断恢复。
4. 独立 Heyue 全新安装验收与此前公开历史清理范围保留各自证据边界，不由本次服务升级自动宣告完成。

## 变更日志

| 日期 | 变更 |
| --- | --- |
| 2026-12-26 | 补记已发布的 `v0.3.4` 生产升级、双站 Nginx 历史资源修复、业务验收及两组旧标签页补测。 |
| 2026-12-22 | 发布 Fuwu `0.3.2` 并通过在线更新到生产；迁移 Heyue 到 `shiyi-work/heyue`，定向发布 `v1.2.14` stable，切换 `fuwu.1213.cc` 下载分流并完成双域名公网验收；独立 Heyue 业务启动仍保持未执行 |
| 2026-11-23 | 发布 `0.1.1` 在线更新器及 `0.1.2` 配置路径修正；精确提交 CI/CD、正式资产摘要、首次生产 bootstrap 与管理台实际在线更新分别记录，生产已到 `0.1.2`；任务与刷新恢复成功，未生产故障注入验收回滚 |
| 2026-11-16 | 完成 `0.1.0` 整合、代理修复、业务回归、CI/CD、真实 S3 隔离验证和生产升级；SMTP 未配置保留待验收，正式标签不随台账更新改写 |
| 2026-10-23 | `0.0.6` 候选：GitHub PAT 授权统一到系统设置全局接口；畸形或旧项目级凭据文件 fail closed；公开 API/部署文档同步更新；本地测试与 Django 检查结果单独记录 |
| 2026-10-22 | 开发 `0.0.5`：前端安全性增强，统一会话过期处理，引入重定向路径验证防止开放重定向攻击 |
| 2026-10-21 | 完成并发布 `0.0.4`：加入 GitHub 项目授权、远端 Release staging、根目录配置和超级管理员成员管理；CI/CD、Release 资产和归档校验通过 |
| 2026-10-21 | 完成 `v0.0.3` 正式发布：标签固定 `566603e`，CD run `39484401604` 创建 GitHub Release；云端主机状态未检查 |
| 2026-10-20 | 补充中文公开台账、准确 API 契约、凭据安全边界和验证记录；历史清理仍待远端审计 |
