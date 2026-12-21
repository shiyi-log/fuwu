# 一键安装适配器

管理员在 Fuwu 服务端审批每个项目的安装规则。批准 Heyue 和 TRON 后，第一台受管服务器安装 Heyue 时会同时收到两份规则。再安装 TRON 时，如果该机还没有 TRON、端口可用且规则一致，Fuwu 可以复用它。下一次新装 Heyue 会跳过已有 Heyue 的机器。升级现有实例请走项目的更新流程。

## 选择适配器

以下示例面向 Ubuntu 24.04、systemd、Python 3.11 及以上版本。健康地址仅绑定目标机回环。跨主机访问需另行配置受控入口。复用前应评估 CPU、内存、磁盘余量和项目之间的信任关系。

| 项目 | install | 制品与渠道 | 建议 root | port 和 healthPath |
| --- | --- | --- | --- | --- |
| heyue | [heyue-nile.sh](../fuwu_service/install_examples/heyue-nile.sh) | `heyue-python-X.Y.Z.tar.gz`，stable | `/opt/heyue-python` | `2222`、`/api/health`，另保留 API 端口 `2221` |
| tron | [tron.sh](../fuwu_service/install_examples/tron.sh) | `tron-python-X.Y.Z.tar.gz`，stable | `/opt/tron-fuwu` | `18080`、`/` |
| 自有 Web 应用 | [python-web.sh](../fuwu_service/install_examples/python-web.sh) | 自包含 `.pyz`，stable 或 beta | `/opt/python-web` | 例如 `18081`、`/health`，依应用约定配置 |

### Heyue 仅供 Nile 专用测试安装

只在明确批准专用测试安装后启用此规则。示例向官方安装器传递 `--new-test-install`、`--network nile` 和 `--configuration web`。该确认允许官方安装器处理标为 blocked 的测试发行，不能视为生产验收。

制品来自 `shiyi-work/heyue`。脚本使用同包官方校验器核对版本与提交，再将已验证的本地归档、版本和 revision 交给官方安装器。主机仍需能访问 `https://fuwu.1213.cc/api/downloads/heyue` 核对发行记录与校验表，以及联网安装工具链和运行依赖。缺少可用的稳定版记录时会失败。

安装器启动 API、Web 和更新器，并检查健康状态。返回 `setup_required` 表示初始化页面已就绪。请从受控入口打开 `/api/setup`，在目标机按 Heyue 文档取得一次性初始化凭据，填写独立 MySQL、Redis 与首个管理员信息。示例不代填凭据、不启用链上业务。

### TRON 本机 Docker 部署

制品来自 `shiyi-log/tron`。脚本核对包内 `release.json` 和安装客户端摘要，使用同一包的客户端执行首次安装。客户端使用独立的 Compose 项目 `tron-fuwu` 和本机 MySQL，自动生成运行配置并检查实际版本、数据库和工作进程。主机需能访问容器镜像和应用依赖源，安装根目录名不能包含点号。

优先使用现有 Docker Engine 与 Compose v2。Ubuntu 24.04 新机缺少 Docker 时，脚本通过 Docker 官方签名 APT 源安装并启动引擎。已有 Docker CE 缺少 Compose 时仅补装插件。遇到原引擎不可用、已有数据目录或软件包冲突时停止，管理员需检查原环境。不要删除原有数据后直接重试。

### Python Web

制品须含顶层 `__main__.py`，可由系统 Python 直接执行，按环境变量 `HOST` 和 `PORT` 监听并对所选健康路径返回 200。使用全新目录，端口范围为 1024 至 65535。脚本安装 `fuwu-<目录名>.service`，通过 systemd 动态用户运行，开机自动启动。应用目录只读，持久写入需求应使用专用适配器。

## 审批与运行

在安装根目录的 `secrets/install-profiles.json` 保存按项目 ID 索引的 JSON 对象，也可通过 `FUWU_INSTALL_PROFILES` 指定绝对路径。文件权限设为 `0600`，由管理员或服务账号持有，目录禁止组和其他用户写入。每项填写 `name`、`repository`、`channel`、`version`、`revision`、`artifact`、`sha256`、`size`、`root`、`port`、`healthPath` 和 `install`。请从已审阅的发行清单固定完整提交、制品名、SHA-256 和字节数，目录与端口不能跨项目重复。

脚本以 root 身份在目标机执行。批准前应审核适配器及制品中将被执行的安装代码。自定义脚本放在配置文件同目录，使用独立的 `.sh` 文件名。不要把口令、令牌、私钥或业务配置写入规则、脚本和日志。已有主机需预置相同的规则。更改脚本或制品后请重新核对主机配置，原规则摘要不会自动匹配。

接收器通过 `/bin/sh` 顺序传入已验证的制品绝对路径、数字版本、渠道、完整提交、安装根目录及健康端口。脚本成功退出后还需通过本机 HTTP 200 探测。可选 `rollback` 指向管理员自行审核的补偿脚本，接收相同参数。三个示例都保留失败现场，未配置自动卸载或删除数据。失败或连接中断后请先核对安装状态、服务和云端计费，避免重复安装。

## 准备安装规则

选择已经发布、核实过来源的稳定版。以下命令从本地发行数据库只读生成草稿。请把版本参数替换为已审阅版本，也可以只指定一个项目。

```sh
umask 077
uv run --frozen python -m fuwu_service.install_profiles \
  --database "$FUWU_DATABASE" --heyue-nile "$HEYUE_VERSION" --tron "$TRON_VERSION" \
  > install-profiles.draft.json
```

核对草稿的仓库、提交、校验值、目录和端口，与已有规则合并后再将审批结果保存到受保护的配置位置。Compose 读取宿主机 `./secrets/install-profiles.json`。同一项目当前只允许一个核准的版本和渠道。即使版本或渠道改变，已经安装过该项目的主机也不会被选来重新初装。

## 接入旧机与更新规则

新机首次启动自动写入接收器和本次账号有权使用的项目规则。接收器只接受规则固定的项目、版本、提交、渠道、文件名、大小和 SHA-256。云端初始化脚本包含接收器和批准的脚本正文，请勿放入私密配置。压缩后超出 Lightsail 用户数据上限时，任务在提交计费请求前停止。

旧版 Fuwu 创建的 Lightsail 主机需保留原始绑定和部署账号。管理员审核将要下发的全部规则后，可在控制端生成接入脚本。

```sh
umask 077
uv run --frozen python -m fuwu_service.install_bootstrap > fuwu-enroll.sh
```

检查脚本后，通过已授权的运维通道交给对应机器的系统管理员，确认该机器允许安装全部所列项目，再以 root 运行。它会配置 `/etc/fuwu-install/`、`/usr/local/bin/fuwu-install` 和固定接收器的 sudoers 规则。只在没有安装任务时更新规则。更换核准版本或脚本时，同步更新要复用的主机，避免因摘要不匹配而被跳过。

## 操作与异常恢复

1. 管理台打开「服务器部署」，选择项目，点击「一键安装」。选择账号、区域、渠道、版本和制品，预览机器分配。仅支持拥有本机托管凭据和对应项目授权的 Lightsail 实例。普通手动 SSH 目标继续走原有部署入口。
2. 复用计划会列出机器名称。新建计划默认选择 2 核 4 GB 通用双栈套餐，需要单独核对 Ubuntu 24.04、套餐、可用区和月费。页面显示旧机规则不匹配时，可先接入或更新旧机再预览。
3. 同一账号、区域有新建任务执行时，第二次新建会收到冲突提示。等首个任务结束后重新预览。已确认复用的机器失效时任务停止，不会自动改为计费创建。
4. 安装历史记录保存在 SQLite 的 `installation_jobs` 表。目标机在 `/var/lib/fuwu-install/` 按项目保存完成或待核实标记。遇到失败，先确认 AWS 计费、机器名称、安装目录、服务和数据。标记、非空旧版交付记录、既有安装目录或端口占用会阻止覆盖。应用升级使用原项目更新流程。
5. 自动检查仅限目标机本地 HTTP。安装失败不会自动删除实例、数据或停止 AWS 计费。任务中断后无自动重发。回退 Fuwu 前请等待在途任务完成，备份 SQLite、受管服务器凭据及安装规则，保留新增任务表和主机端标记。
