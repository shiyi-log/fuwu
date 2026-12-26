# 将项目的 GitHub Release 发布到 Fuwu

本例把 `example-org/my-app` 的 `v1.2.3` 发布到 Fuwu 项目 `my-app` 的 `stable` 频道。项目 CI 负责构建、上传 GitHub Release 并请求同步，安装器只需通过 HTTPS 匿名下载。发布成功后，先核对稳定版指针，再校验清单和安装包。

**发布前确认制品可以公开下载。** 即使 GitHub 源仓库是私有的，发布到 `stable` 的制品也能通过 Fuwu 匿名读取。不要打包配置密钥、数据库或其他私有文件。

## 1. 登记项目与授权

1. 管理员在「项目列表」注册并启用 `my-app`，仓库填 `example-org/my-app`。配置好对象存储和受保护的暂存目录，见[部署说明](DEPLOYMENT.md)。
2. 私有仓库由管理员在「系统设置」配置有读取权限的 GitHub 授权。公开仓库可匿名读取。若系统已有全局令牌且需对该仓库明确使用匿名读取，按[公开仓库配置](DEPLOYMENT.md#指定公开仓库匿名读取)设置 `FUWU_PUBLIC_GITHUB_REPOSITORIES=example-org/my-app`。
3. 为受信任的发布流水线分配仅限 `my-app` 的 `release-manager` 账号。同步和查询任务需要 `release.storage.publish` 及项目权限。CI 无需超级管理员、回滚权限或对象存储密钥。

## 2. 构建并上传 GitHub Release

以下命令使用 Bash、Git、`jq`、`curl` 和 `shasum`。在项目仓库的独立构建目录执行，确保已检出标签对应的提交，且已从该提交构建 `my-app-1.2.3.tar.gz`。版本是三段无前导零的数字，标签在版本前加 `v`。

```bash
set -euo pipefail
REPOSITORY=example-org/my-app
VERSION=1.2.3
TAG="v$VERSION"
ARCHIVE="my-app-$VERSION.tar.gz"
REVISION=$(git rev-parse --verify "refs/tags/$TAG^{commit}")
test "$(git rev-parse HEAD)" = "$REVISION"
test -s "$ARCHIVE"

shasum -a 256 "$ARCHIVE" > SHA256SUMS
jq -n --arg repo "$REPOSITORY" --arg v "$VERSION" --arg tag "$TAG" \
  --arg rev "$REVISION" --arg file "$ARCHIVE" \
  --argjson size "$(wc -c < "$ARCHIVE")" --arg sha "$(awk 'NR==1 {print $1}' SHA256SUMS)" '
  {
    schemaVersion: 1, repository: $repo, version: $v, tag: $tag,
    revision: $rev, releaseId: ($repo + "@" + $tag),
    draft: false, prerelease: false,
    assets: {python: [{path: $file, size: $size, sha256: $sha}]}
  }' > manifest.json
```

将 `my-app-1.2.3.tar.gz`、`manifest.json` 和 `SHA256SUMS` 作为同一个 GitHub Release 的附件，全部上传完成后再将草稿发布为正式版。`fuwu-server` 默认每 5 分钟轮询启用的项目，可能先于 CI 发布到系统默认频道。

- `releaseId` 在重复构建同一发行时应保持稳定。内容变化时使用新版本，不覆盖旧制品。
- 可在 `assets.python`、`assets.docker` 中列出多个制品。文件名在两组之间也必须唯一，直接使用根目录文件名。`SHA256SUMS` 只列制品，每项的名称、字节数和 SHA-256 必须与清单一致。

## 3. 请求同步并等待结果

`sync-latest` 选择仓库中的最新正式 Release，没有指定标签的参数。若多个版本可能并发发布且必须指定标签，改用下文的[指定标签流程](#指定标签流程)。两个流程只选一个。

在独立的受保护 CI 步骤中使用第 2 步的 `manifest.json`。把服务地址改成可信的 HTTPS 站点，通过 CI 密钥管理注入 `FUWU_USERNAME` 和 `FUWU_PASSWORD`。保持命令跟踪关闭，不打印登录响应、授权头或会话值。

```bash
set +x
set -euo pipefail
BASE=https://fuwu.example.com
PROJECT=my-app
: "${FUWU_USERNAME:?}" "${FUWU_PASSWORD:?}"
TOKEN=$(
  jq -nc '{username:env.FUWU_USERNAME, password:env.FUWU_PASSWORD}' |
    curl -q -fsS --proto '=https' --max-time 60 -H 'Content-Type: application/json' \
      --data-binary @- "$BASE/api/auth/login" |
    jq -er 'select(.code == 0) | .data.accessToken | strings | select(length > 0)'
)
unset FUWU_USERNAME FUWU_PASSWORD
api() {
  printf 'Authorization: Bearer %s\n' "$TOKEN" |
    curl -q -fsS --proto '=https' --max-time 60 -H @- -H 'Content-Type: application/json' "$@"
}
trap 'api -d "{}" "$BASE/api/auth/logout" >/dev/null || true; unset TOKEN' EXIT

SYNC="$BASE/api/release-storage"
JOB_ID=${FUWU_JOB_ID:-}
if [[ -z "$JOB_ID" ]]; then
  request=$(jq -nc --arg p "$PROJECT" '{project:$p,channel:"stable"}')
  JOB_ID=$(api -d "$request" "$SYNC/sync-latest" | jq -er '.job.jobId | strings')
fi
[[ "$JOB_ID" =~ ^[0-9a-f]{32}$ ]] || exit 1
printf '同步任务 %s\n' "$JOB_ID"
deadline=$((SECONDS + 900))
while (( SECONDS < deadline )); do
  job=$(api "$SYNC/sync-jobs/$JOB_ID?project=$PROJECT" |
    jq -ce --arg id "$JOB_ID" --arg p "$PROJECT" \
      '.job | select(.jobId == $id and .project == $p and .channel == "stable")')
  case "$(jq -er '.status' <<< "$job")" in
    queued|running) sleep 2 ;;
    failed) jq -r '.errorCode' <<< "$job" >&2; exit 1 ;;
    succeeded)
      result=$(jq -er '.result.status' <<< "$job")
      printf '同步结果 %s\n' "$result"
      [[ "$result" == published || "$result" == already_published ]] || exit 1
      curl -q -fsS --proto '=https' --max-time 60 "$BASE/api/downloads/$PROJECT/stable/latest.json" |
        jq -e --arg p "$PROJECT" --slurpfile m manifest.json '
          .project == $p and .channel == "stable" and .version == $m[0].version
          and .tag == $m[0].tag and .revision == $m[0].revision' >/dev/null
      exit 0 ;;
    *) exit 1 ;;
  esac
done
echo "查询超时，保留原任务 $JOB_ID" >&2
exit 1
```

- `POST` 返回 `202` 表示已排队。同项目同频道的活动任务会返回原 ID。查询失败或超时后，可在下一次运行时设置 `FUWU_JOB_ID`，只查询原任务。若提交响应丢失，先核对发行记录和指针，避免重复提交。
- `published` 表示完成发布。`already_published` 会保留人工回滚后的指针。`current_newer` 表示现有版本更高，服务不会自动降级。示例把“指定版本和提交已成为当前稳定版”作为成功条件。
- `401` 时重新登录。`403` 时核对项目范围和权限。查询返回 `404` 时核对项目和任务 ID，旧任务可能已清理。`409 release_sync_in_progress` 表示其他同步正在执行。任务失败时读取 `job.errorCode`，遇到 `release_conflict` 先核对同版本的发行内容。

### 指定标签流程

保留上方脚本从登录到设置 `SYNC` 的部分，将 `JOB_ID=` 开始的后续内容替换为下面的暂存、发布和指针核对步骤。先确认目标版本应成为当前稳定版。仅使用已核准的清单，将本次流水线唯一编号填入 `RUN_ID`，重试时保持编号和请求内容不变。

```bash
: "${RUN_ID:?请传入本次发布的唯一编号，例如 ci-my-app-123-001}"
[[ "$RUN_ID" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$ ]] || exit 1
stage=$(jq -c --arg p "$PROJECT" --arg id "$RUN_ID" '
  {project:$p, staging_ref:$id, tag, assets:[.assets.python[].path], manifest:.}' manifest.json)
ref=$(api --max-time 900 -d "$stage" "$SYNC/stage-remote" |
  jq -er --arg id "$RUN_ID" 'select(.status == "staged" and .staging_ref == $id) | .staging_ref')
publish=$(jq -c --arg p "$PROJECT" --arg ref "$ref" '
  {project:$p, channel:"stable", version, tag, revision, staging_ref:$ref}' manifest.json)
api --max-time 900 -H "Idempotency-Key: publish-$RUN_ID" -d "$publish" "$SYNC/publish" |
  jq -e '.status == "published" or .status == "idempotent"' >/dev/null
curl -q -fsS --proto '=https' --max-time 60 "$BASE/api/downloads/$PROJECT/stable/latest.json" |
  jq -e --arg p "$PROJECT" --slurpfile m manifest.json '
    .project == $p and .channel == "stable" and .version == $m[0].version
    and .tag == $m[0].tag and .revision == $m[0].revision' >/dev/null
```

该示例使用第 2 步的单组 Python 制品。多组时 `assets` 应列出清单内全部制品文件名。暂存成功返回 `201` 和 `staging_ref`，不会更新指针。若已暂存成功，仅重试发布请求。发布后核对稳定版指针。接口限制和幂等规则见[发布 API](API.md#发布)。

## 4. 安装器匿名下载与校验

以下示例独立运行，无需登录。默认跟随 `stable/latest.json`。若明确选择历史版本，设置 `WANTED_VERSION=1.2.3` 后运行，脚本将从 `versions.json` 中选择该条目。人工回滚后，稳定版可能低于列表中的最高版本。

```bash
set -euo pipefail
PROJECT=my-app
REPOSITORY=example-org/my-app
DOWNLOAD="https://fuwu.example.com/api/downloads/$PROJECT"
get() { curl -q -fsS --proto '=https' --connect-timeout 10 --max-time 900 "$@"; }
if [[ -n "${WANTED_VERSION:-}" ]]; then
  entry=$(get "$DOWNLOAD/versions.json" |
    jq -ce --arg p "$PROJECT" --arg v "$WANTED_VERSION" '
      select(.project == $p and .channel == "stable") | .versions[] | select(.version == $v)')
else
  entry=$(get "$DOWNLOAD/stable/latest.json" |
    jq -ce --arg p "$PROJECT" 'select(.project == $p and .channel == "stable")')
fi
version=$(jq -er '.version | strings | select(test("^[0-9]+\\.[0-9]+\\.[0-9]+$"))' <<< "$entry")
digest=$(jq -er '.manifestSha256 | strings | select(test("^[0-9a-f]{64}$"))' <<< "$entry")
file="my-app-$version.tar.gz"
dir=$(mktemp -d)
cd "$dir"
get -o manifest.json "$DOWNLOAD/$version/manifest.json"
printf '%s  manifest.json\n' "$digest" | shasum -a 256 -c -
asset=$(jq -ce --arg p "$PROJECT" --arg repo "$REPOSITORY" --argjson e "$entry" --arg f "$file" '
  select(.schemaVersion == 1 and .project == $p and .repository == $repo
    and .version == $e.version and .tag == ("v" + $e.version) and .revision == $e.revision)
  | .assets.python | if type == "array" then .[] else . end | select(.name == $f)' manifest.json)
sha=$(jq -er '.sha256 | strings | select(test("^[0-9a-f]{64}$"))' <<< "$asset")
size=$(jq -er '.size | numbers' <<< "$asset")
get -o package.part "$DOWNLOAD/$version/$file"
test "$(wc -c < package.part | tr -d '[:space:]')" = "$size"
printf '%s  package.part\n' "$sha" | shasum -a 256 -c -
mv package.part "$file"
printf '校验通过 %s/%s\n' "$PWD" "$file"
```

校验的是 **Fuwu 返回的清单原始字节**。发布时服务会补充项目、时间和对象键，不能用 GitHub 上传版清单的摘要代替 `manifestSha256`。同类只有一个制品时，公开清单中该组为对象，多个时为数组。Docker 制品请改用 `.assets.docker` 和相应的固定文件名规则。任何一步失败都应停止安装，只有校验通过的文件才交给安装流程。
