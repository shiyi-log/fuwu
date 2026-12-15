# 管理 AWS 账号和查看 Lightsail 实例

在管理台左侧选择「AWS 账号」。也可以从「系统设置」或「服务器部署」进入。此功能需要全局权限 `aws.accounts.manage`，超级管理员默认具备。该权限持有者能查看和管理全部已登记账号，与 Fuwu 项目范围无关。只给需要管理这些账号的操作员授权。

## 添加和维护账号

1. 使用 HTTPS 打开管理台，点击「添加 AWS 账号」。使用便于辨认的唯一名称，选择默认区域。
2. 填写 Access Key ID 和 Secret Access Key。若使用临时凭据，同时填写 Session Token。请在管理台直接输入，不要放进仓库、命令行、工单或聊天。
3. 点击「验证并保存」。Fuwu 通过 AWS STS [GetCallerIdentity](https://docs.aws.amazon.com/STS/latest/APIReference/API_GetCallerIdentity.html) 核对账号 ID 和身份 ARN，验证成功后保存。列表会显示上次成功验证的时间。点击「验证身份」可以重新核验。
4. 编辑时可以只更改名称和默认区域。留空全部凭据会继续使用原凭据。更新时请一次填写完整的一组，临时凭据过期后也按此方式更换。轮换只允许同一个 AWS 账号。验证失败保留原配置。
5. 在列表选择「移除」并确认，只删除 Fuwu 中的本地记录。AWS 中的实例和访问密钥保持原状。要停用访问密钥，请另行到 AWS 管理该凭据。

## 查看实例

点击账号的「查看 Lightsail 实例」，可以在面板内切换账号、区域，也可以刷新当前结果。提供 [Lightsail 商用区域](https://docs.aws.amazon.com/general/latest/gr/lightsail.html) 列表，按区域调用 [GetInstances](https://docs.aws.amazon.com/lightsail/2016-11-28/api-reference/API_GetInstances.html)。显示实例名称、状态、公私网地址、可用区、镜像和套餐。当前查询最多处理 50 页，超出上限或查询失败时显示错误，不显示部分结果。

身份验证成功后仍需具备 `lightsail:GetInstances` 读取权限。建议为查询配置专用身份，并按需限制可用区域。若提示无权访问，请检查所选区域及该身份的有效权限。若列表为空，请先核对账号和区域。

这个入口只读取 AWS 资源。它不会调整实例状态、修改 S3 制品存储，或自动把云主机加入部署目标。要通过 SSH 发布项目，仍需依照[服务器部署指南](SSH_DEPLOYMENT.md)配置 SSH 账号、已核实的主机公钥、接收器和项目脚本。

## 运维与备份

Fuwu 使用官方 botocore SDK，仅将显式提供的凭据用于选定区域的 STS 和 Lightsail 请求。首次成功保存时，服务在安装根目录的 `data/aws-accounts/` 下创建 `accounts.json`。可用 `FUWU_AWS_ACCOUNTS_DIR` 指定专用绝对目录，Compose 默认使用持久卷上的 `/data/aws-accounts`。不要指向静态文件目录、共享目录、版本目录或符号链接。

凭据以服务进程可读取的明文保存在该文件中，目录须为服务进程所有且权限为 `0700`，文件须为 `0600`。文件通过临时文件原子替换更新。API 不返回 Access Key ID、Secret Access Key 和 Session Token，审计日志不记录请求体。生产主机应使用受控磁盘和独立的加密备份。SQLite 自动备份不包括此文件，迁移主机时需在切换前单独备份和恢复，并核对属主和权限。
