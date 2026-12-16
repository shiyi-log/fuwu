import type { Ref } from 'vue';

import type { LatestGitHubRelease, ReleaseSyncJob, SyncLatestGitHubReleaseResult } from '#/api/release';
import type { SafeRequestError } from '#/api/request-errors';

import { computed, onScopeDispose, shallowRef, watch } from 'vue';

import { message } from 'ant-design-vue';

import { getLatestGitHubReleaseApi, getReleaseSyncJobApi, syncLatestGitHubReleaseApi } from '#/api';

function latestRequestError(error: unknown) {
  const safeError = (error ?? {}) as Partial<SafeRequestError>;
  const messages: Record<string, string> = {
    release_worker_lost: '后台发布任务意外停止，请重新检查 GitHub 正式版。',
    release_worker_unavailable: '后台发布服务暂时不可用，请稍后重试。',
    github_authorization_required: '未配置 GitHub 授权，无法读取私有仓库 Release。',
    github_repository_access_denied: 'GitHub 授权账号无权读取项目绑定的仓库。',
    github_token_invalid: 'GitHub 授权已失效，请在系统设置中重新授权。',
    github_unavailable: 'GitHub 暂时不可用。',
    remote_asset_missing: 'Release 缺少 manifest 声明的资产。',
    remote_asset_unavailable: 'Release 资产下载失败。',
    remote_checksum_mismatch: 'Release 资产校验失败，同步已停止。',
    remote_checksums_invalid: 'Release 的 SHA256SUMS 格式无效，同步已停止。',
    remote_checksums_missing: 'Release 缺少 SHA256SUMS。',
    remote_manifest_missing: 'Release 缺少 manifest.json。',
    remote_manifest_unavailable: 'Release 的 manifest 暂时无法读取。',
    remote_release_not_found: '绑定仓库尚无正式 Release。',
    remote_release_unavailable: 'GitHub Release 信息暂时无法读取。',
    remote_size_mismatch: 'Release 资产大小校验失败，同步已停止。',
    release_conflict: '同一版本在 Fuwu 中存在不同内容，同步已停止。',
    immutable_object_conflict: '对象存储中已存在不同内容的同版本资产，同步已停止。',
  };
  if (safeError.serverCode && messages[safeError.serverCode]) {
    return messages[safeError.serverCode] || '读取或同步失败。';
  }
  if (safeError.code === 'ECONNABORTED' || safeError.code === 'ETIMEDOUT' || safeError.status === 504) {
    return '请求超时。可刷新页面查看发布状态。';
  }
  if (safeError.status === 403) return '当前账号没有读取或发布此项目发行的权限。';
  if (safeError.status === 409) return '当前有其他同步任务正在运行，请稍后重试。';
  if (safeError.status === 502) return 'GitHub 或对象存储暂时不可用。';
  return '读取或同步失败。请检查项目仓库、GitHub 授权和对象存储状态。';
}

interface ReleaseScope {
  account: string;
  canPublish: boolean;
  channel: string;
  project: string;
}

type SyncState = SyncLatestGitHubReleaseResult['status'] | 'error' | 'idle' | 'loading' | 'read_only';
const jobIdPattern = /^[\da-f]{32}$/;
const retryDelays = [5000, 10_000, 20_000];

function storageKey(scope: ReleaseScope) {
  return ['fuwu-release-sync-job', scope.account, scope.project, scope.channel].map(encodeURIComponent).join(':');
}

function storedJob(scope: ReleaseScope) {
  try {
    const value = sessionStorage.getItem(storageKey(scope));
    return value && jobIdPattern.test(value) ? value : '';
  } catch {
    return '';
  }
}

function saveJob(scope: ReleaseScope, jobId: string) {
  try {
    if (jobId) sessionStorage.setItem(storageKey(scope), jobId);
    else sessionStorage.removeItem(storageKey(scope));
  } catch {
    // 禁用浏览器存储时，当前页面仍能在内存中跟踪任务。
  }
}

export function useReleaseSync(scope: Readonly<Ref<ReleaseScope | undefined>>, reload: () => Promise<void>) {
  const latestRelease = shallowRef<LatestGitHubRelease>();
  const latestSyncState = shallowRef<SyncState>('idle');
  const latestSyncError = shallowRef('');
  const latestCheckedAt = shallowRef('');
  const syncProgress = shallowRef<number>();
  const syncProgressLabel = shallowRef('');
  const jobId = shallowRef('');
  const latestSyncPending = computed(() => latestSyncState.value === 'loading');
  const resumePending = computed(() => Boolean(jobId.value) && !latestSyncPending.value);
  let timer: ReturnType<typeof setTimeout> | undefined;
  let disposed = false;

  // 上下文变化会生成新的对象，切回同一频道也不能接收上一轮请求的结果。
  const current = (context: ReleaseScope) => !disposed && scope.value === context;

  function fail(reason: string) {
    syncProgress.value = undefined;
    latestSyncState.value = 'error';
    latestSyncError.value = reason;
  }

  function acceptJob(context: ReleaseScope, job: ReleaseSyncJob) {
    if (!current(context)) return;
    if (job.status === 'queued' || job.status === 'running') {
      if (!jobId.value) {
        jobId.value = job.jobId;
        saveJob(context, job.jobId);
      }
      syncProgress.value = job.progress;
      syncProgressLabel.value = job.status === 'queued' ? '同步任务排队中' : '正在同步发行版本…';
      timer = setTimeout(() => void poll(context), 2000);
      return;
    }

    jobId.value = '';
    saveJob(context, '');
    syncProgress.value = undefined;
    latestCheckedAt.value = new Date().toISOString();
    if (job.status === 'failed' || !job.result) {
      fail(latestRequestError({ serverCode: job.errorCode }));
      return;
    }
    latestRelease.value = job.result.latest;
    latestSyncState.value = job.result.status;
    if (job.result.status === 'published') {
      message.success(`已发布 GitHub ${job.result.latest.tag} 到 ${context.channel}`);
    }
    void reload();
  }

  async function poll(context: ReleaseScope, retries = 0) {
    if (!current(context) || !jobId.value) return;
    try {
      const job = await getReleaseSyncJobApi(jobId.value, context.project, context.channel);
      acceptJob(context, job);
    } catch (error) {
      if (!current(context)) return;
      const { status } = (error ?? {}) as Partial<SafeRequestError>;
      const permanent = status && status < 500 && status !== 408 && status !== 429;
      if (permanent || (error instanceof Error && error.message === 'release_sync_job_invalid')) {
        jobId.value = '';
        saveJob(context, '');
        fail(status === 404 ? '同步任务已失效，请重新检查。' : latestRequestError(error));
        return;
      }
      // 只重试查询，不因网络错误重新提交发布。
      const delay = retryDelays[retries];
      if (!delay) {
        fail('同步任务状态暂时无法读取，请稍后重新查询任务。');
        return;
      }
      syncProgressLabel.value = '同步任务状态暂时无法读取，正在重试…';
      timer = setTimeout(() => void poll(context, retries + 1), delay);
    }
  }

  async function refreshLatestRelease(action: 'read' | 'sync') {
    const context = scope.value;
    if (!context || disposed || latestSyncPending.value) return;
    latestSyncState.value = 'loading';
    latestSyncError.value = '';
    syncProgressLabel.value = '';
    if (jobId.value) {
      syncProgressLabel.value = '正在查询同步任务…';
      await poll(context);
      return;
    }
    try {
      if (action === 'sync' && context.canPublish) {
        const job = await syncLatestGitHubReleaseApi(context.project, context.channel);
        if (!current(context)) {
          // 提交返回前离开页面时，只保留原账号及频道的任务，供下次进入时查询。
          if (['queued', 'running'].includes(job.status) && !storedJob(context)) saveJob(context, job.jobId);
          return;
        }
        acceptJob(context, job);
        return;
      }
      const latest = await getLatestGitHubReleaseApi(context.project);
      if (!current(context)) return;
      latestRelease.value = latest;
      latestSyncState.value = 'read_only';
      latestCheckedAt.value = new Date().toISOString();
    } catch (error) {
      if (current(context)) fail(latestRequestError(error));
    }
  }

  watch(scope, (context, _, onCleanup) => {
    onCleanup(() => clearTimeout(timer));
    latestRelease.value = undefined;
    latestSyncState.value = 'idle';
    latestCheckedAt.value = '';
    latestSyncError.value = '';
    syncProgress.value = undefined;
    syncProgressLabel.value = '';
    jobId.value = context?.canPublish ? storedJob(context) : '';
    if (context) void refreshLatestRelease('read');
  }, { immediate: true });

  onScopeDispose(() => { disposed = true; });

  return {
    latestCheckedAt, latestRelease, latestSyncError, latestSyncPending, latestSyncState,
    refreshLatestRelease, resumePending, syncProgress, syncProgressLabel,
  };
}
