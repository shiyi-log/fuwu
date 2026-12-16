# 管理 AWS 账号和 Lightsail 服务器

在管理台左侧选择「AWS 账号」。也可以从「系统设置」或「服务器部署」进入。此功能需要全局权限 `aws.accounts.manage`，超级管理员默认具备。该权限持有者能查看和管理全部已登记账号，与 Fuwu 项目范围无关。只给需要管理这些账号的操作员授权。

## 添加和维护账号

1. 使用 HTTPS 打开管理台，点击「添加 AWS 账号」。使用便于辨认的唯一名称，选择默认区域。
2. 填写 Access Key ID 和 Secret Access Key。若使用临时凭据，同时填写 Session Token。请在管理台直接输入，不要放进仓库、命令行、工单或聊天。
3. 点击「验证并保存」。Fuwu 通过 AWS STS [GetCallerIdentity](https://docs.aws.amazon.com/STS/latest/APIReference/API_GetCallerIdentity.html) 核对账号 ID 和身份 ARN，验证成功后保存。列表会显示上次成功验证的时间。点击「验证身份」可以重新核验。
4. 编辑时可以只更改名称和默认区域。留空全部凭据会继续使用原凭据。更新时请一次填写完整的一组，临时凭据过期后也按此方式更换。轮换只允许同一个 AWS 账号。验证失败保留原配置。
5. 在列表选择「移除」并确认会删除 Fuwu 中的账号记录及其 AWS 凭据，关联目标也将无法通过部署前的 AWS 复核。AWS 中的实例和访问密钥保持原状。要停用访问密钥，请另行到 AWS 管理该凭据。

## 配置创建和部署权限

在 Fuwu 中，**同时授予「AWS 账号管理」「发行读取」「服务器部署」后，用户可以为获授权项目创建计费实例**，也可以导入或移除部署目标。只负责向已登记目标部署的操作员需要后两项权限和项目授权。

身份验证成功后，请按用途为选定的 AWS 身份配置 [Lightsail 权限](https://docs.aws.amazon.com/service-authorization/latest/reference/list_lightsail.html)。如仅需查询实例，只授予下表第一项即可。

| 用途 | AWS 操作 |
| --- | --- |
| 查看实例、导入和部署前核对实例 | `lightsail:GetInstances` |
| 加载可用区、镜像和套餐 | `lightsail:GetRegions`、`lightsail:GetBlueprints`、`lightsail:GetBundles` |
| 新建带有 `fuwu-id` 标签的实例 | `lightsail:CreateInstances`、`lightsail:TagResource` |
| 核实新机的 SSH 主机公钥 | `lightsail:GetInstanceAccessDetails` |

请为创建流程准备全部所需权限。尤其要限制 [GetInstanceAccessDetails](https://docs.aws.amazon.com/lightsail/2016-11-28/api-reference/API_GetInstanceAccessDetails.html) 的资源范围，该操作也可获取临时登录凭据。Fuwu 仅使用返回的主机公钥及实例信息来核对主机，部署使用独立生成的专用私钥。

## 查看和创建服务器

在账号列表点击「查看 Lightsail 实例」，选择账号与[区域](https://docs.aws.amazon.com/general/latest/gr/lightsail.html)。面板显示名称、状态、公私网地址、可用区、镜像和套餐。单次查询最多处理 50 页，超出上限或查询失败时显示错误。

有部署权限时，面板默认显示「可登录服务器」。只有通过 SSH 登录验证的主机才会出现在该列表中。切换到「全部云实例」可查看尚在启动、未绑定凭证或已停机的实例。仅有 AWS 账号管理权限时，面板直接显示区域内的云实例。

如需新服务器，按以下步骤操作。已有主机可直接跳到下一节。

1. 点击「创建服务器」，输入 2 至 63 位服务器名称。可使用英文字母、数字、短横线，首尾须为字母或数字。
2. 选择已启用的项目、发行渠道、可用区、Ubuntu 镜像和含公网 IPv4 的双栈套餐。支持的镜像为 Ubuntu 22.04 和 24.04，以该区域当前提供的选项为准。
3. 点击「核对配置」，再次核对 AWS 账号、区域、项目、渠道和美元月费。点击「确认创建并计费」后会向 AWS 提交一台实例的创建请求。**创建成功后 AWS 持续计费。移除 Fuwu 中的账号或部署目标不会删除实例，也不会停止计费。**
4. 等待几分钟，点击「刷新实例」。新机启动时会创建无 sudo 权限的 `fuwudeploy` 账号、安装公钥、制品接收器和项目脚本。Fuwu 核对主机公钥后，用服务端保留的私钥验证登录。请保留 AWS 上的 `fuwu-id` 标签，以便 Fuwu 识别该实例。

如果提交超时或结果不明确，先在「全部云实例」或 AWS 控制台核对原账号、区域和实例名称，避免重复创建。若显示「运行中」但 SSH 尚未就绪，先等待初始化完成再刷新。持续失败时检查 AWS 权限、初始化结果、Fuwu 到实例 TCP 22 的连通性和凭据目录权限。

## 导入并选择发行版本

- **新机**可在「可登录服务器」中点击「导入部署目标」，确认创建时绑定的项目和渠道。
- **已有主机**需先按[服务器部署指南](SSH_DEPLOYMENT.md)安装接收器、项目脚本并准备 `profiles.json`。在「全部云实例」找到运行中且有公网 IPv4 的 Linux 主机，点击「导入部署目标」，选择项目、渠道和 SSH 配置。

点击「导入并选择版本」。Fuwu 重新核对 AWS 实例并验证 SSH 登录，再跳转到已选好项目、渠道和目标的「服务器部署」页面。导入不会发送制品。

选择已发布版本和单个制品。核对服务器、版本、文件大小和摘要，点击「部署到服务器」并「确认部署」。在「部署记录」跟踪进度。新机默认脚本将已校验的文件放到 `/srv/fuwu-releases/<项目>/<渠道>/current/<制品名>`。运行应用还需要项目安装步骤和服务健康检查。

## 运维与备份

Fuwu 使用官方 botocore SDK，仅将显式提供的凭据用于选定区域的 STS 和 Lightsail 请求。首次成功保存时，服务在安装根目录的 `data/aws-accounts/` 下创建 `accounts.json`。可用 `FUWU_AWS_ACCOUNTS_DIR` 指定专用绝对目录，Compose 默认使用持久卷上的 `/data/aws-accounts`。不要指向静态文件目录、共享目录、版本目录或符号链接。

AWS 凭据以服务进程可读取的明文保存在该文件中，目录须为服务进程所有且权限为 `0700`，文件须为 `0600`。文件通过临时文件原子替换更新。新机各自的 Ed25519 部署私钥保存在同一根目录下的 `servers/<内部编号>/identity`，权限为 `0600`。API 不返回 AWS 访问密钥、临时令牌或 SSH 私钥，审计日志不记录请求体。

生产主机应使用受控磁盘和独立的加密备份。SQLite 自动备份只包含导入目标的绑定记录等数据库内容。迁移 Fuwu 时还要单独备份和恢复完整的 AWS 账号目录以及已有主机的 SSH 配置目录，核对属主和权限，再刷新服务器验证登录。只恢复数据库或重新添加 AWS 账号无法恢复部署私钥。
