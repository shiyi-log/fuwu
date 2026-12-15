# 将发行部署到 Lightsail 或普通 Linux 服务器

在 Fuwu 的「服务器部署」页面选项目、渠道、已发布版本、一个制品和一台目标机。核对版本、服务器、文件大小和 SHA-256 后点击「确认部署」。也可以在项目的「发行版本」列表点击「部署到服务器」，带入项目、渠道和版本。

部署通过 SSH 完成。服务器可以是已有的 AWS Lightsail Linux 实例或其他可直连的 Linux 主机。无需为此配置 AWS API 密钥。发行发布、自动同步和渠道回滚都不会触发服务器部署，手动部署也不会改变渠道指针。

## 1. 在目标服务器准备部署账号和接收器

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

## 2. 在 Fuwu 服务端登记目标

直接运行 Fuwu 时需要 `/usr/bin/ssh`。默认目标清单是安装根目录下的 `secrets/deploy/targets.json`，设置了 `FUWU_INSTALL_ROOT` 时以该目录为根。也可以用 `FUWU_DEPLOY_TARGETS_FILE` 指定绝对路径。Compose 的 API 镜像包含 OpenSSH 客户端，宿主机的 `./secrets/deploy/targets.json` 从现有只读卷映射到 `/run/secrets/deploy/targets.json`。升级旧镜像时需重新构建 API 镜像。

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

- `id` 全局唯一，使用与项目 ID 相同的格式。主机填写 DNS 名或 IP 地址，端口单独填写。
- 私钥和已验证的主机公钥文件与清单放在同一目录，配置中只填文件名。目录与文件由 root 或服务进程用户拥有，组和其他用户不可写。建议目录权限 `0700`，清单和主机公钥文件用 `0600`，私钥必须为 `0400` 或 `0600`。路径不能经过符号链接。Compose 部署按容器内的属主和权限检查。
- 私钥须可用于非交互式登录。服务不请求密码或使用本机 SSH Agent。通过可信渠道核对目标机公钥后，将与主机名及端口匹配的 OpenSSH 记录放入 `known_hosts`，非默认端口使用 `[主机]:端口`。主机密钥未知或变更时连接会失败。
- 省略清单时目标列表为空。清单格式、权限或任何一项配置错误会使整个清单不可用。每次列出目标、提交部署及发送制品前都会读取配置。服务端与目标机各需留出至少一份制品的临时空间。

## 3. 授权、观察进度和处理失败

超级管理员默认具备权限。其他用户在「账号管理」中同时授予「发行读取」和「服务器部署」，并勾选允许操作的项目。部署人可在授权项目内选择历史版本，授权时应考虑降级影响。提交需要 HTTPS 或本机直连。经反向代理部署时，按[部署说明](DEPLOYMENT.md)配置可信代理与转发协议。

任务进入 SQLite 的 `deployment_jobs` 表，服务启动时自动创建。提交与结束也会写入发行审计。「部署记录」显示当前项目最多 50 条记录，活动任务优先，有活动任务时约每 2 秒刷新。进度按阶段显示，0% 排队、10% 至 50% 读取并校验制品、60% 传输并等待脚本结果、100% 已结束。结果以成功或失败状态为准。离开页面不会取消任务。

| 现象或错误码 | 处理方式 |
| --- | --- |
| `invalid_deploy_config` 或无目标 | 检查清单路径、属主、文件权限、项目和渠道 |
| `storage_verification_failed` | 清单或制品与发行记录不一致，SSH 发送已停止。检查对象存储中的不可变对象 |
| `deploy_target_busy` | 等待同一目标或目标机上同一项目的任务结束 |
| `deploy_ssh_failed`、`deploy_ssh_timeout`、`deploy_worker_lost` | 远端结果可能未知。先检查服务器上的实际版本、服务健康状态和部署日志，再决定是否重新提交 |
| `deploy_receiver_unavailable`、`deploy_artifact_mismatch` | 检查接收器、目录、项目脚本权限及目标机磁盘空间 |
| `deploy_hook_failed`、`deploy_hook_timeout` | 查看目标机业务脚本日志，确认是否已切换或回退 |

SSH 连接超时 15 秒，传输与远端执行共用 600 秒。必须收到接收器的成功回执并以零退出才记录成功。API 进程中断后，下一次查询或提交会核对执行锁，将失去执行进程的任务标记为失败，系统不会自动重发。所有使用同一数据库的 API 进程应共享 `FUWU_RELEASE_SYNC_DIR`。保留相同请求标识重试可查询原任务，详情见 [API 文档](API.md)。

## 本地模拟验证

在仓库根目录运行以下测试。它使用临时数据库、内存对象存储、本地进程和模拟连接，不需要 AWS 账号或真实 SSH 主机。

```bash
uv run --frozen --extra dev python -m pytest -q tests/test_deployments.py tests/test_ssh_deploy.py tests/test_deploy_receiver.py tests/test_deployment_roundtrip.py
```
