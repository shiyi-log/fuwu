# 将发行部署到 Lightsail 或普通 Linux 服务器

在「服务器部署」页面选择项目、渠道、已发布版本、单个制品和一台可登录的目标机。点击「部署到服务器」，核对版本、服务器、文件大小和 SHA-256 后点击「确认部署」。也可以从项目的「发行版本」列表带入版本，或从「AWS 账号」的实例列表带入目标。发布、自动同步和渠道回滚都不会触发部署，手动部署也不会改变发行渠道指针。

## 选择接入方式

| 服务器 | 如何准备 | 如何选择目标 |
| --- | --- | --- |
| 通过 Fuwu 新建 Lightsail | 在[「AWS 账号」](AWS_ACCOUNTS.md)选择账号和区域，点击「创建服务器」并确认套餐月费。新机自动配置专用登录凭证、接收器和默认项目脚本 | 刷新实例，在「可登录服务器」中点击「导入部署目标」，沿用创建时的项目和渠道 |
| 已有 Lightsail | 按下文准备部署账号、接收器、项目脚本和 [profiles.json](fixtures/deploy-profiles.example.json) | 在「全部云实例」中选择运行中且有公网 IPv4 的 Linux 实例，导入时选择项目、渠道和 SSH 配置 |
| 普通 Linux 或按静态清单管理的主机 | 按下文准备部署账号、接收器、项目脚本和 [targets.json](fixtures/deploy-targets.example.json)，无需 AWS API 密钥 | 在「服务器部署」直接选择已登记的目标 |

从 Lightsail 导入时点击「导入并选择版本」。服务端核对实例并验证 SSH 登录，成功后跳转到「服务器部署」。再次导入相同配置会复用目标。这里仍需手动选择发行版本和制品，确认后才发送。导入目标会写入 SQLite 的 `lightsail_targets` 表。每次发送前，服务端会再次向 AWS 核实实例身份、运行状态和公网地址。

### 新建 Lightsail 的默认行为

Fuwu 在服务端生成独立的 Ed25519 密钥对，在新机上为没有 sudo 权限的 `fuwudeploy` 账号安装公钥，并通过 AWS 核实 SSH 主机公钥。服务端须能执行 `/usr/bin/ssh` 和 `/usr/bin/ssh-keygen`，并可连接实例的 TCP 22 端口。私钥保存在服务端的 [AWS 账号目录](AWS_ACCOUNTS.md)，不需要填写 `profiles.json` 或 `targets.json`。

首次绑定会固定实例身份、公网地址和主机公钥。为避免误投，主机更换或地址变化时 Fuwu 不会自动改投新地址。移除部署目标也不会清除这些凭据和绑定信息。遇到不匹配时，请管理员先通过 AWS 核对主机，保留原凭据和部署记录。

默认[项目脚本](../scripts/examples/deploy-release-file)只接受创建时指定的项目和渠道。它校验并保存单个制品到 `/srv/fuwu-releases/<项目>/<渠道>/<版本>/<制品名>`，再原子切换同渠道的 `current` 链接。相同版本的同名文件仅在摘要相同时可复用。以部署账号核对演示项目的当前版本和文件摘要时，可运行以下命令。

```bash
readlink /srv/fuwu-releases/demo/stable/current
sha256sum /srv/fuwu-releases/demo/stable/current/index.html
```

默认脚本成功表示制品已校验并完成版本目录切换。它不会解包、执行制品或重启服务。需要启动应用时，请按项目安装说明操作并执行健康检查，或由管理员安装下文所述的自定义项目脚本。

## 在已有服务器准备部署账号和接收器

使用专用非 root 账号，下面以已有的 `deploy` 用户和同名组为例。为该账号配置对应的 SSH 公钥，确认从 Fuwu 所在网络可达指定端口。在目标机安装 Python 3.8 或更高版本，确保存在 `/usr/bin/python3`。从受信任的 Fuwu 源码中取出 [接收器](../scripts/fuwu-deploy) 和需要的项目脚本。在目标机的源码目录执行以下安装命令。

```bash
sudo install -o root -g root -m 0755 scripts/fuwu-deploy /usr/local/bin/fuwu-deploy
sudo install -d -o root -g root -m 0755 /etc/fuwu-deploy /etc/fuwu-deploy/hooks
sudo install -d -o deploy -g deploy -m 0700 /var/lib/fuwu-deploy
```

接收器使用 SSH 标准输入接收制品，写入私有临时目录。它会重新核对大小和 SHA-256，再执行 `/etc/fuwu-deploy/hooks/<项目 ID>`。接收器只运行预置的项目脚本。该脚本及其上级两个目录必须归 root 所有，组和其他用户不可写。脚本须允许部署账号执行。

### 可运行的静态站点示例

仅用于专门准备的演示站点。假设 Fuwu 项目 ID 为 `demo`，稳定版中包含名为 `index.html` 的制品。示例会将站点目录中的同名文件原子替换为通过校验的新版本。请先确保该目录用于演示。

```bash
sudo install -d -o deploy -g deploy -m 0755 /srv/fuwu-site
sudo install -o root -g root -m 0755 scripts/examples/deploy-static-page /etc/fuwu-deploy/hooks/demo
```

部署完成后检查 `/srv/fuwu-site/index.html` 的内容和摘要。示例仅负责文件切换，站点的 Web 服务需另行配置。

### 自己的应用

把经过审核的部署脚本安装为对应项目 ID 的可执行文件。接收器以 SSH 账号运行它，按顺序传入以下四个参数。

| 参数 | 含义 |
| --- | --- |
| `$1` | 目标机上的制品绝对路径，文件名与发行一致。脚本结束后临时目录会被清理 |
| `$2` | 三段版本号，例如 `1.2.3` |
| `$3` | `stable` 或 `beta` |
| `$4` | 制品 SHA-256，64 位小写十六进制 |

按项目限制可接受的渠道和文件类型。由脚本决定如何安装、切换版本、重启服务、做健康检查及失败回退。需要保留的文件应复制到应用自己的目录。只有业务验收成功才退出 `0`，否则返回非零。若要留存运行细节，请在目标机写入受保护的日志，Fuwu 不收集标准输出或错误文本。脚本最长运行 420 秒，不要将后台进程留在脚本中持有部署锁。目标机按项目互斥。

## 在 Fuwu 服务端配置已有主机

直接运行 Fuwu 时需要 `/usr/bin/ssh`。默认配置目录是安装根目录下的 `secrets/deploy/`，设置了 `FUWU_INSTALL_ROOT` 时以该目录为根。也可以用 `FUWU_DEPLOY_TARGETS_FILE` 指定静态目标清单的绝对路径，SSH 配置文件 `profiles.json` 始终与该清单同目录。Compose 的 API 镜像包含 OpenSSH 客户端，宿主机的 `./secrets/deploy/` 从只读卷映射到 `/run/secrets/deploy/`。升级旧镜像时需重新构建 API 镜像。

### 从 Lightsail 导入已有主机

按 [SSH 配置示例](fixtures/deploy-profiles.example.json) 创建 `profiles.json`。每项包含配置 ID、显示名、项目、渠道、SSH 用户、端口、私钥文件名和主机公钥文件名。服务端通过 AWS 获取连接地址，配置中不填 `host`。配置 ID 在相同项目与渠道下唯一，不能使用 `managed` 或 `managed-` 前缀。管理台只列出对应项目和渠道的配置 ID 与显示名。

把已核实的该实例公网地址与 SSH 主机公钥写入所选的 `knownHostsFile`。回到「AWS 账号」→「查看 Lightsail 实例」→「全部云实例」导入目标。只使用此方式时可以省略 `targets.json`。

### 静态目标清单

从 [目标清单示例](fixtures/deploy-targets.example.json) 创建配置。每个目标绑定一个项目和一个渠道，所有字段必填，示例域名须换成实际主机。使用有辨识度的目标名称，名称和 ID 会显示在管理台及部署记录里。切换物理主机时使用新的目标 ID。

```json
{
  "targets": [
    {
      "id": "demo-lightsail",
      "name": "演示站点 · Lightsail",
      "project": "demo",
      "channel": "stable",
      "host": "demo.example.invalid",
      "port": 22,
      "user": "deploy",
      "identityFile": "demo.pem",
      "knownHostsFile": "known_hosts"
    }
  ]
}
```

静态目标 `id` 全局唯一，使用与项目 ID 相同的格式。主机填写 DNS 名或 IP 地址，端口单独填写。同一项目和渠道下，避免将已导入的 IP 再登记为静态目标。

### 文件和登录要求

- 私钥和已验证的主机公钥文件与清单放在同一目录，配置中只填文件名。目录与文件由 root 或服务进程用户拥有，组和其他用户不可写。建议目录权限 `0700`，清单和主机公钥文件用 `0600`，私钥必须为 `0400` 或 `0600`。路径不能经过符号链接。Compose 部署按容器内的属主和权限检查。
- 私钥须可用于非交互式登录。服务不请求密码或使用本机 SSH Agent。通过可信渠道核对目标机公钥后，将与主机名及端口匹配的 OpenSSH 记录放入 `known_hosts`，非默认端口使用 `[主机]:端口`。主机密钥未知或变更时连接会失败。
- 全部使用导入目标时可省略静态清单。清单格式或权限错误会导致目标查询失败。服务端与目标机均需预留制品暂存空间，使用默认脚本时另需计入目标机保留的各版本文件。
- 查询目标时，Fuwu 使用与部署相同的 SSH 配置执行 `true` 验证登录。仅在验证成功后才列入「目标服务器」。登录成功后仍需确认接收器和项目脚本可执行。

## 授权、观察进度和处理失败

超级管理员默认具备权限。其他用户在「账号管理」中同时授予「发行读取」和「服务器部署」，并勾选允许操作的项目。部署人可在授权项目内选择历史版本，授权时应考虑降级影响。创建 Lightsail 服务器、导入或移除目标还需全局权限 `aws.accounts.manage`。提交需要 HTTPS 或本机直连。经反向代理部署时，按[部署说明](DEPLOYMENT.md)配置可信代理与转发协议。

要解除 Lightsail 绑定，选择目标后点击「移除部署目标」并确认。无法登录或配置失效的导入目标会单独列出，可在修复后刷新，也可点击「移除失效目标」。有活动任务时须等待任务结束。移除仅解除 Fuwu 中的绑定，保留部署记录、服务器和已部署文件。**AWS 仍会计费。** 如需退役，请单独在 AWS 核对并处理对应资源。

任务进入 SQLite 的 `deployment_jobs` 表，服务启动时自动创建。提交与结束也会写入发行审计。「部署记录」显示当前项目最多 50 条记录，活动任务优先，有活动任务时约每 2 秒刷新。进度按阶段显示，0% 排队、10% 至 50% 读取并校验制品、60% 传输并等待脚本结果、100% 已结束。结果以成功或失败状态为准。离开页面不会取消任务。

| 现象或错误码 | 处理方式 |
| --- | --- |
| `invalid_deploy_config` 或无目标 | 检查清单路径、属主、文件权限、项目和渠道 |
| `deploy_login_failed`、`deploy_profile_unavailable` | 检查 SSH 登录、主机公钥、配置 ID、项目和渠道。新机需等待初始化完成后刷新 |
| `lightsail_instance_changed` | 刷新实例，核对实例身份、地址、运行状态及主机公钥。使用预置 SSH 配置的已有主机可在核对后移除失效目标并重新导入 |
| `lightsail_verification_failed` | 检查已登记 AWS 账号、区域权限及 AWS 连接 |
| `deploy_target_conflict` | 核对相同项目、渠道下的实例、地址及配置，避免与其他导入目标或静态清单重复 |
| `storage_verification_failed` | 清单或制品与发行记录不一致，SSH 发送已停止。检查对象存储中的不可变对象 |
| `deploy_target_busy` | 等待同一目标或目标机上同一项目的任务结束 |
| `deploy_ssh_failed`、`deploy_ssh_timeout`、`deploy_worker_lost` | 远端结果可能未知。先检查服务器上的实际版本、服务健康状态和部署日志，再决定是否重新提交 |
| `deploy_receiver_unavailable`、`deploy_artifact_mismatch` | 检查接收器、目录、项目脚本权限及目标机磁盘空间 |
| `deploy_hook_failed`、`deploy_hook_timeout` | 查看目标机业务脚本日志，确认是否已切换或回退 |

SSH 连接超时 15 秒，传输与远端执行共用 600 秒。必须收到接收器的成功回执并以零退出才记录成功。API 进程中断后，下一次查询或提交会核对执行锁，将失去执行进程的任务标记为失败，系统不会自动重发。所有使用同一数据库的 API 进程应共享 `FUWU_RELEASE_SYNC_DIR`。保留相同请求标识重试可查询原任务，详情见 [API 文档](API.md)。

## 本地模拟验证

在仓库根目录运行以下测试。它使用临时数据库、内存对象存储、本地进程和模拟连接，不需要 AWS 账号或真实 SSH 主机。

```bash
uv run --frozen --extra dev python -m pytest -q \
  tests/test_aws_accounts.py tests/test_aws_client.py tests/test_server_bootstrap.py \
  tests/test_lightsail_import.py tests/test_deployments.py tests/test_ssh_deploy.py \
  tests/test_deploy_receiver.py tests/test_deployment_roundtrip.py
```
