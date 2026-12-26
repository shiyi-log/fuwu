<script setup lang="ts">
import type {
  ReleaseAuditRecord,
  ReleaseChannel,
  ReleaseRecord,
  ReleaseStorageStatus,
} from '#/api/release';

import { computed, onScopeDispose, reactive, ref, shallowRef, watch } from 'vue';
import { useRoute } from 'vue-router';

import { useAccess } from '@vben/access';
import { useUserStore } from '@vben/stores';

import {
  Alert,
  Button,
  Card,
  Form,
  Input,
  message,
  Modal,
  Progress,
  Select,
  Space,
  Table,
  Tag,
} from 'ant-design-vue';

import {
  getLatestGitHubReleaseApi,
  getReleaseAuditApi,
  getReleaseListApi,
  getReleaseStorageStatusApi,
  getSystemSettingsApi,
  publishReleaseApi,
  rollbackReleaseApi,
  stageRemoteReleaseApi,
} from '#/api';

import { isReleaseConflictError, type SafeRequestError } from '#/api/request-errors';
import ProjectPage from '#/views/projects/ProjectPage.vue';

import ReleaseJobs from './ReleaseJobs.vue';
import { isStageOutcomeUncertain } from './stage-errors';
import { useReleaseSync } from './use-release-sync';

const { hasAccessByCodes } = useAccess();
const route = useRoute();
const userStore = useUserStore();
const userId = computed(() => userStore.userInfo?.userId);
const versionPattern = /^(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)$/;
const stagingRefPattern = /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/;

const panelLabels = { release: '版本清单', storage: '存储状态', audit: '审计记录', head: '对象 HEAD' };
type Panel = keyof typeof panelLabels;
const pending = reactive({ release: false, storage: false, audit: false, head: false });
const panelErrors = reactive({ release: '', storage: '', audit: '', head: '' });
const loading = computed(() => pending.release || pending.storage || pending.audit);
const submitting = ref(false);
const releases = ref<ReleaseRecord[]>([]);
const audits = ref<ReleaseAuditRecord[]>([]);
const storage = ref<ReleaseStorageStatus>({});
const selectedProject = computed(() => String(route.meta.projectId || ''));
const selectedChannel = ref<ReleaseChannel>('');
const publishOpen = ref(false);
const remoteOpen = ref(false);
const stageRemotePending = ref(false);
const latestReleasePending = ref(false);
const stageContextRevision = ref(0);
const rollbackOpen = ref(false);

const publishModel = reactive({
  project: '',
  channel: 'stable',
  version: '',
  tag: '',
  revision: '',
  staging_ref: '',
});
const rollbackModel = reactive({
  project: '',
  channel: 'stable',
  version: '',
  confirmation: '',
  reason: '',
});
const remoteModel = reactive({ tag: '', staging_ref: '', assets: '', manifest: '' });

const canPublish = computed(
  () => hasAccessByCodes(['release.storage.publish']),
);
const canReadLatest = computed(
  () => Boolean(userId.value) && hasAccessByCodes(['release.storage.read']),
);
const canDeploy = computed(
  () => canReadLatest.value && hasAccessByCodes(['release.storage.deploy']),
);
const canRollback = computed(
  () => hasAccessByCodes(['release.storage.rollback']) &&
    userStore.userInfo?.roles?.includes('superadmin'),
);
const releaseScope = computed(() => {
  const project = selectedProject.value;
  const channel = selectedChannel.value;
  const account = userId.value;
  if (!account || !project || !channel || !canReadLatest.value) return;
  return { account, channel, project, canPublish: canPublish.value };
});
const {
  latestCheckedAt, latestRelease, latestSyncError, latestSyncPending, latestSyncState,
  refreshLatestRelease, resumePending, syncProgress, syncProgressLabel,
} = useReleaseSync(releaseScope, loadData);
const syncTarget = shallowRef<typeof releaseScope.value>();

const projectLabel = (project?: string) => {
  return project === selectedProject.value ? String(route.meta.projectName || project) : project || '—';
};
const releaseProject = (release: ReleaseRecord) =>
  release.project || release.project_id;
const releaseDigest = (release: ReleaseRecord) => release.digest || '—';
const formatDate = (value?: null | string) => {
  if (!value) return '—';
  const date = new Date(value);
  return Number.isNaN(date.valueOf())
    ? value
    : date.toLocaleString('zh-CN', { hour12: false });
};
const reachabilityLabel = computed(() => {
  if (storage.value.reachable === true) return '可访问';
  if (storage.value.reachable === false) return '不可用';
  return '未检查';
});
const reachabilityColor = computed(() => {
  if (storage.value.reachable === true) return 'green';
  if (storage.value.reachable === false) return 'red';
  return 'default';
});
const connectivityCheckedAt = computed(() =>
  storage.value.connectivityCheckedAt ?? storage.value.checked_at,
);
const formatBytes = (value?: number) => {
  if (value === undefined || value === null) return '—';
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / 1024 / 1024).toFixed(1)} MB`;
};
const asRelease = (value: unknown) => value as ReleaseRecord;
const auditField = (value: unknown, key: unknown) => {
  const record = value as Record<string, unknown>;
  const field = typeof key === 'string' ? key : '';
  const result = record[field];
  if (result === undefined || result === null || result === '') return '—';
  return typeof result === 'object' ? JSON.stringify(result) : String(result);
};
const statusColor = (value?: string) => {
  const status = String(value || '').toLowerCase();
  if (['completed', 'healthy', 'published', 'ready', 'rolled_back', 'succeeded', 'success', 'validated', 'verified'].includes(status)) return 'green';
  if (['error', 'failed', 'rejected', 'unreachable', 'unverified'].includes(status)) return 'red';
  return 'orange';
};
const progressPercent = (value?: number) =>
  typeof value === 'number' && Number.isFinite(value)
    ? Math.max(0, Math.min(100, value))
    : 0;

const filteredReleases = computed(() =>
  releases.value.filter((item) => {
    const projectMatches = !selectedProject.value || releaseProject(item) === selectedProject.value;
    const channelMatches = item.channel === selectedChannel.value;
    return projectMatches && channelMatches;
  }),
);
const releasesLoaded = computed(() => Boolean(releaseScope.value) && !pending.release && !panelErrors.release);
const releaseCount = computed(() => {
  if (!pending.storage && !panelErrors.storage && storage.value.releases !== undefined) return storage.value.releases;
  return releasesLoaded.value ? filteredReleases.value.length : '—';
});
const currentChannelLatest = computed(() =>
  releasesLoaded.value ? filteredReleases.value.find((item) => item.latest) : undefined,
);
function compareVersions(left: string, right: string) {
  const leftParts = left.split('.');
  const rightParts = right.split('.');
  for (let index = 0; index < Math.max(leftParts.length, rightParts.length); index += 1) {
    const leftPart = leftParts[index] || '0';
    const rightPart = rightParts[index] || '0';
    if (leftPart.length !== rightPart.length) return leftPart.length - rightPart.length;
    if (leftPart !== rightPart) return leftPart > rightPart ? 1 : -1;
  }
  return 0;
}
const latestSyncMessage = computed(() => {
  if (latestSyncState.value === 'loading') return syncProgressLabel.value || '正在检查 GitHub 正式版…';
  if (latestSyncState.value === 'error') return latestSyncError.value;
  if (!latestRelease.value) return '尚未读取上游版本';
  if (latestSyncState.value === 'published') {
    return `已同步 ${latestRelease.value.tag} 到 ${selectedChannel.value}`;
  }
  if (latestSyncState.value === 'current_newer') {
    return `Fuwu ${latestSyncMessageCurrentVersion.value} 高于 GitHub ${latestRelease.value.version}，已跳过降级`;
  }
  if (latestSyncState.value === 'already_published') {
    return `Fuwu 已包含 GitHub 最新正式版 ${latestRelease.value.tag}`;
  }
  if (latestSyncState.value === 'read_only') {
    if (!releasesLoaded.value) {
      return `GitHub 最新正式版 ${latestRelease.value.tag} 已读取，暂时无法与当前渠道比较`;
    }
    const current = currentChannelLatest.value;
    if (!current) return `GitHub 最新正式版 ${latestRelease.value.tag} 尚未发布到 ${selectedChannel.value}`;
    const comparison = compareVersions(latestRelease.value.version, current.version);
    if (comparison > 0) return `发现上游新版本 ${latestRelease.value.tag}，当前 ${selectedChannel.value} 为 ${current.version}`;
    if (comparison < 0) return `GitHub ${latestRelease.value.version} 低于当前 ${selectedChannel.value} ${current.version}`;
    return latestRelease.value.revision === current.revision
      ? `GitHub ${latestRelease.value.tag} 与当前 ${selectedChannel.value} 版本一致`
      : `GitHub ${latestRelease.value.tag} 与当前版本号相同，但 Revision 不同`;
  }
  return '尚未读取上游版本';
});
const latestSyncMessageCurrentVersion = computed(() => currentChannelLatest.value?.version || '当前发行');
const latestSyncColor = computed(() => {
  if (latestSyncState.value === 'error') return 'red';
  if (latestSyncState.value === 'published' || latestSyncState.value === 'already_published') return 'green';
  if (latestSyncState.value === 'current_newer') return 'orange';
  if (latestSyncState.value === 'read_only' && latestRelease.value) {
    if (!releasesLoaded.value) return 'blue';
    const current = currentChannelLatest.value;
    if (!current) return 'orange';
    const comparison = compareVersions(latestRelease.value.version, current.version);
    return comparison === 0 && latestRelease.value.revision === current.revision ? 'green' : 'orange';
  }
  return 'blue';
});
const syncLabels = {
  loading: '检查中',
  error: '检查失败',
  published: '已发布',
  already_published: '已同步',
  current_newer: '跳过降级',
  read_only: '已读取',
  idle: '未检查',
};
const channelOptions = ['stable', 'beta'];

const releaseColumns = [
  { title: '版本', dataIndex: 'version', key: 'version', width: 150 },
  { title: '渠道', dataIndex: 'channel', key: 'channel', width: 90 },
  { title: '状态', dataIndex: 'status', key: 'status', width: 110 },
  { title: '操作', key: 'actions', width: 220 },
  { title: '项目', dataIndex: 'project', key: 'project' },
  { title: 'Revision', dataIndex: 'revision', key: 'revision' },
  { title: 'Digest', dataIndex: 'digest', key: 'digest' },
  { title: '大小', dataIndex: 'size', key: 'size' },
  { title: '对象 HEAD', dataIndex: 'head_status', key: 'head_status' },
  { title: '发布时间', dataIndex: 'published_at', key: 'published_at' },
];
const auditColumns = [
  { title: '时间', dataIndex: 'created_at', key: 'created_at' },
  { title: '执行人', dataIndex: 'actor', key: 'actor' },
  { title: '操作', dataIndex: 'action', key: 'action' },
  { title: '项目 / 渠道', dataIndex: 'project', key: 'project' },
  { title: '版本', dataIndex: 'version', key: 'version' },
  { title: '状态', dataIndex: 'status', key: 'status' },
  { title: '任务进度', dataIndex: 'progress', key: 'progress' },
  { title: '操作前', dataIndex: 'before', key: 'before' },
  { title: '操作后', dataIndex: 'after', key: 'after' },
];

let loadRevision = 0;
function describeLoadFailure(label: string, error: unknown) {
  const requestError = (
    typeof error === 'object' && error !== null ? error : {}
  ) as SafeRequestError;
  if (requestError.status === 401) return `${label}加载失败：登录已失效 (401)`;
  if (requestError.status === 403) return `${label}加载失败：没有访问权限 (403)`;
  if (requestError.status) return `${label}加载失败：服务返回 ${requestError.status}`;
  if (
    requestError.code === 'ECONNABORTED' ||
    requestError.code === 'ETIMEDOUT'
  ) {
    return `${label}加载超时`;
  }
  return `${label}加载失败：网络或服务暂不可用`;
}

async function loadData() {
  const revision = ++loadRevision;
  const project = selectedProject.value;
  const channel = selectedChannel.value;
  pending.head = false;
  panelErrors.head = '';
  if (!releaseScope.value) return;

  async function loadPanel<T>(key: Panel, request: Promise<T>, update: (value: T) => void) {
    pending[key] = true;
    panelErrors[key] = '';
    try {
      const value = await request;
      if (revision === loadRevision) update(value);
    } catch (error) {
      if (revision === loadRevision) panelErrors[key] = describeLoadFailure(panelLabels[key], error);
    } finally {
      if (revision === loadRevision) pending[key] = false;
    }
  }

  // 先显示发行元数据，再补充对象校验。存储、清单和审计可以独立成功或失败。
  await Promise.all([
    loadPanel('release', getReleaseListApi(project, channel, false), (items) => {
      releases.value = items;
      if (items.some((item) => item.id && !item.head_status)) {
        void loadPanel('head', getReleaseListApi(project, channel), (checked) => {
          const statuses = new Map(checked.map(({ id, head_status }) => [id, head_status]));
          releases.value = releases.value.map((item) => ({
            ...item,
            head_status: statuses.get(item.id) ?? item.head_status,
          }));
        });
      }
    }),
    loadPanel('storage', getReleaseStorageStatusApi(project, channel), (result) => {
      storage.value = result || {};
    }),
    loadPanel('audit', getReleaseAuditApi(project, channel), (items) => {
      audits.value = items;
    }),
  ]);
}

function showPublishModal() {
  publishModel.project = selectedProject.value;
  publishModel.channel = selectedChannel.value;
  publishOpen.value = true;
}
function showRemoteModal() {
  if (stageRemotePending.value) {
    publishOpen.value = true;
    message.warning('当前 staging 结果仍待确认，请先继续提交已有 staging 引用，不要重复下载。');
    return;
  }
  remoteModel.tag = '';
  remoteModel.staging_ref = '';
  remoteModel.assets = '';
  remoteModel.manifest = '';
  remoteOpen.value = true;
}

function generatedStagingRef(project: string, tag: string) {
  const normalizedProject = project.replaceAll(/[^A-Za-z0-9._-]/g, '-');
  const normalizedTag = tag.replaceAll(/[^A-Za-z0-9._-]/g, '-');
  return `job-${normalizedProject}-${normalizedTag}-${Date.now().toString(36)}`.slice(0, 128);
}

async function discoverLatestRelease() {
  if (stageRemotePending.value) {
    publishOpen.value = true;
    message.warning('当前 staging 结果仍待确认，请先继续提交已有 staging 引用，不要重复下载。');
    return;
  }
  const project = selectedProject.value;
  const channel = selectedChannel.value;
  const contextRevision = stageContextRevision.value;
  if (!project) {
    message.warning('当前没有选择项目。');
    return;
  }
  latestReleasePending.value = true;
  try {
    const latest = await getLatestGitHubReleaseApi(project);
    if (contextRevision !== stageContextRevision.value || selectedProject.value !== project || selectedChannel.value !== channel) return;
    remoteModel.tag = latest.tag;
    remoteModel.staging_ref = generatedStagingRef(project, latest.tag);
    remoteModel.assets = latest.assets.join(', ');
    remoteModel.manifest = JSON.stringify(latest.manifest, null, 2);
    remoteOpen.value = true;
    message.success(`已发现最新正式 Release ${latest.tag}，请确认后下载到 staging。`);
  } catch {
    if (contextRevision === stageContextRevision.value) message.error('自动获取最新正式 Release 失败，请确认 GitHub 授权和项目仓库配置。');
  } finally {
    if (contextRevision === stageContextRevision.value) latestReleasePending.value = false;
  }
}

function refreshPage() {
  void loadData();
  void refreshLatestRelease('read');
}
function requestLatestRefresh() {
  if (!releaseScope.value || latestSyncPending.value) return;
  if (releaseScope.value.canPublish && !resumePending.value) {
    syncTarget.value = releaseScope.value;
  } else {
    void refreshLatestRelease('read');
  }
}
function confirmLatestSync() {
  // 只允许提交打开确认框时的账号、项目、渠道和权限上下文。
  const target = syncTarget.value;
  syncTarget.value = undefined;
  if (!target?.canPublish || target !== releaseScope.value || resumePending.value || latestSyncPending.value) return;
  void refreshLatestRelease('sync');
}
function resetStagingState() {
  remoteOpen.value = false;
  stageRemotePending.value = false;
  submitting.value = false;
  latestReleasePending.value = false;
  Object.assign(remoteModel, { tag: '', staging_ref: '', assets: '', manifest: '' });
  Object.assign(publishModel, { project: '', channel: 'stable', version: '', tag: '', revision: '', staging_ref: '' });
}
function preparePublishFromManifest(
  manifest: Record<string, unknown>,
  tag: string,
  stagingRef: string,
  project: string,
  channel: ReleaseChannel,
) {
  const version = typeof manifest.version === 'string' ? manifest.version : tag.slice(1);
  const revision = typeof manifest.revision === 'string' ? manifest.revision : '';
  Object.assign(publishModel, {
    project,
    channel,
    version,
    tag,
    revision,
    staging_ref: stagingRef,
  });
}
async function submitRemote() {
  if (submitting.value || !releaseScope.value?.canPublish) return;
  if (stageRemotePending.value) {
    publishOpen.value = true;
    message.warning('当前 staging 结果仍待确认，请先继续提交已有 staging 引用，不要重复下载。');
    return;
  }
  const operationProject = selectedProject.value;
  const operationChannel = selectedChannel.value;
  const operationRevision = stageContextRevision.value;
  const operationTag = remoteModel.tag;
  const operationStagingRef = remoteModel.staging_ref;
  const assets = remoteModel.assets.split(',').map((item) => item.trim()).filter(Boolean);
  if (!operationTag || !operationStagingRef || assets.length === 0 || !remoteModel.manifest.trim()) {
    message.warning('请填写 Release tag、staging 引用、资产名称和 manifest JSON。');
    return;
  }
  if (!/^v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)$/.test(operationTag) || !stagingRefPattern.test(operationStagingRef)) {
    message.warning('Tag 或 staging 引用格式不正确。');
    return;
  }
  let manifest: Record<string, unknown>;
  try {
    const parsed = JSON.parse(remoteModel.manifest);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('invalid');
    manifest = parsed as Record<string, unknown>;
  } catch {
    message.warning('manifest 必须是 JSON 对象。');
    return;
  }
  submitting.value = true;
  try {
    await stageRemoteReleaseApi({ project: operationProject, tag: operationTag, staging_ref: operationStagingRef, assets, manifest });
    if (operationRevision !== stageContextRevision.value || selectedProject.value !== operationProject || selectedChannel.value !== operationChannel) {
      return;
    }
    message.success('远端 Release 已下载到受保护 staging；请继续提交发布任务。');
    remoteOpen.value = false;
    stageRemotePending.value = false;
    preparePublishFromManifest(manifest, operationTag, operationStagingRef, operationProject, operationChannel);
    publishOpen.value = true;
  } catch (error) {
    if (operationRevision !== stageContextRevision.value || selectedProject.value !== operationProject || selectedChannel.value !== operationChannel) {
      return;
    }
    if (isStageOutcomeUncertain(error)) {
      // 浏览器超时后服务端可能仍在下载。保留原引用和清单字段，避免重复下载导致冲突。
      stageRemotePending.value = true;
      remoteOpen.value = false;
      preparePublishFromManifest(manifest, operationTag, operationStagingRef, operationProject, operationChannel);
      publishOpen.value = true;
      message.warning('远端 staging 结果暂时无法确认；已保留 staging 引用，请稍后直接提交发布，不要重复下载。');
      return;
    }
    message.error('远端 Release 下载失败，请确认 GitHub 授权、资产和校验清单。');
  } finally {
    if (operationRevision === stageContextRevision.value) submitting.value = false;
  }
}
function showRollbackModal(record: ReleaseRecord) {
  rollbackModel.project = releaseProject(record) || '';
  rollbackModel.channel = record.channel;
  rollbackModel.version = record.version;
  rollbackModel.confirmation = '';
  rollbackModel.reason = '';
  rollbackOpen.value = true;
}
async function submitPublish() {
  if (submitting.value || !releaseScope.value?.canPublish) return;
  const operationRevision = stageContextRevision.value;
  if (!publishModel.project || !publishModel.version || !publishModel.revision || !publishModel.staging_ref) {
    message.warning('请填写项目、数字版本、40 位 revision 和受保护 staging 引用。');
    return;
  }
  if (!versionPattern.test(publishModel.version)) {
    message.warning('版本须为无前导零的三段数字，例如 1.0.14。');
    return;
  }
  if (!/^[0-9a-f]{40}$/i.test(publishModel.revision)) {
    message.warning('Revision 须为完整 40 位十六进制提交 SHA。');
    return;
  }
  if (!stagingRefPattern.test(publishModel.staging_ref)) {
    message.warning('staging 引用须为合法 job 标识，仅支持字母、数字、点、下划线和短横线。');
    return;
  }
  if (publishModel.tag && publishModel.tag !== `v${publishModel.version}`) {
    message.warning('Tag 须与数字版本一致，例如版本 0.0.1 对应 v0.0.1。');
    return;
  }
  submitting.value = true;
  try {
    await publishReleaseApi({
      project: publishModel.project,
      channel: publishModel.channel,
      version: publishModel.version,
      tag: publishModel.tag || `v${publishModel.version}`,
      revision: publishModel.revision,
      staging_ref: publishModel.staging_ref,
    });
    if (operationRevision !== stageContextRevision.value) return;
    message.success('发布任务已提交，服务端校验通过后才会更新 latest 指针。');
    stageRemotePending.value = false;
    publishOpen.value = false;
    await loadData();
  } catch (error) {
    // 冲突提示由请求拦截器统一处理。
    if (operationRevision === stageContextRevision.value && !isReleaseConflictError(error)) {
      message.error('发布任务提交失败，请查看服务端返回的安全错误信息。');
    }
  } finally {
    if (operationRevision === stageContextRevision.value) submitting.value = false;
  }
}
async function submitRollback() {
  if (submitting.value || !rollbackOpen.value || !canRollback.value || !releaseScope.value) return;
  if (rollbackModel.project !== selectedProject.value || rollbackModel.channel !== selectedChannel.value) return;
  const operationRevision = stageContextRevision.value;
  if (rollbackModel.confirmation !== 'ROLLBACK' || !rollbackModel.reason) {
    message.warning('请输入 ROLLBACK，并填写回滚原因。');
    return;
  }
  submitting.value = true;
  try {
    await rollbackReleaseApi({
      project: rollbackModel.project,
      channel: rollbackModel.channel,
      version: rollbackModel.version,
      confirm: true,
      reason: rollbackModel.reason,
    });
    if (operationRevision !== stageContextRevision.value) return;
    message.success('回滚任务已提交，只会切换 latest 指针。');
    rollbackOpen.value = false;
    await loadData();
  } catch {
    if (operationRevision === stageContextRevision.value) message.error('回滚任务提交失败，请确认超级管理员权限和二次确认。');
  } finally {
    if (operationRevision === stageContextRevision.value) submitting.value = false;
  }
}

watch([userId, canReadLatest], async ([account, allowed], _, onCleanup) => {
  selectedChannel.value = '';
  if (!account || !allowed) return;
  let cancelled = false;
  onCleanup(() => { cancelled = true; });
  try {
    const { defaultChannel } = await getSystemSettingsApi();
    if (!cancelled) selectedChannel.value = defaultChannel === 'beta' ? 'beta' : 'stable';
  } catch {
    if (!cancelled) {
      selectedChannel.value = 'stable';
      message.warning('默认频道读取失败，暂时显示 stable。');
    }
  }
}, { immediate: true, flush: 'sync' });

watch(canRollback, (allowed) => {
  if (!allowed) rollbackOpen.value = false;
});

watch(releaseScope, () => {
  stageContextRevision.value += 1;
  publishOpen.value = false;
  rollbackOpen.value = false;
  syncTarget.value = undefined;
  resetStagingState();
  releases.value = [];
  audits.value = [];
  storage.value = {};
  for (const key of Object.keys(panelLabels) as Panel[]) {
    pending[key] = false;
    panelErrors[key] = '';
  }
  void loadData();
}, { immediate: true });

onScopeDispose(() => {
  stageContextRevision.value += 1;
  loadRevision += 1;
});
</script>

<template>
  <ProjectPage title="发行版本" description="切换渠道或刷新只读取版本、任务和审计信息。">
    <div class="fw-toolbar mb-4">
      <Space wrap>
        <span>发行渠道</span>
        <Select v-model:value="selectedChannel" aria-label="发行渠道" :disabled="!releaseScope" style="width: 130px">
          <Select.Option v-for="channel in channelOptions" :key="channel" :value="channel">{{ channel }}</Select.Option>
        </Select>
        <Button :disabled="!releaseScope" :loading="loading || latestSyncPending" @click="refreshPage">刷新</Button>
      </Space>
      <Space v-if="releaseScope?.canPublish" wrap>
        <Button @click="showRemoteModal">按 Tag 获取 Release</Button>
        <Button type="primary" @click="showPublishModal">发布版本</Button>
      </Space>
    </div>

    <div class="fw-stack">
      <Alert v-if="!canReadLatest" show-icon type="warning" message="当前账号没有读取发行版本的权限。" />
      <Card size="small">
        <div class="fw-toolbar">
          <div class="min-w-0" role="status">
            <div class="flex flex-wrap items-center gap-2">
              <strong>GitHub 最新正式版</strong>
              <span>{{ latestRelease?.tag || '—' }}</span>
              <Tag :color="latestSyncColor">{{ syncLabels[latestSyncState] }}</Tag>
              <span v-if="latestRelease" class="fw-muted text-sm">版本 {{ latestRelease.version }}</span>
            </div>
            <div class="mt-2 break-all text-sm">{{ latestSyncMessage }}</div>
            <Progress v-if="syncProgress !== undefined" :percent="progressPercent(syncProgress)" size="small" />
            <div class="fw-muted mt-1 break-all text-xs">
              <template v-if="latestRelease">{{ latestRelease.repository }} · {{ latestRelease.revision.slice(0, 12) }} · 发布于 {{ formatDate(latestRelease.publishedAt) }} · </template>
              最近检查 {{ formatDate(latestCheckedAt) }}
            </div>
          </div>
          <div>
            <Button :loading="latestSyncPending" :disabled="!releaseScope" @click="requestLatestRefresh">
              {{ resumePending ? '重新查询任务' : canPublish ? '立即检查并同步' : '重新读取' }}
            </Button>
            <div v-if="releaseScope?.canPublish && !resumePending && !latestSyncPending" class="fw-muted mt-1 text-xs">
              确认后可能发布到 {{ selectedChannel }}
            </div>
          </div>
        </div>
      </Card>

      <Card v-if="releaseScope" title="版本清单">
        <div class="fw-toolbar mb-3 text-sm">
          <span>发行记录 {{ releaseCount }} 条</span>
          <span v-if="canDeploy" class="fw-muted">已发布版本可带入服务器部署页，需另行选择目标并确认。</span>
        </div>
        <Alert v-if="panelErrors.head" show-icon type="warning" :message="panelErrors.head" class="mb-3" />
        <Alert v-if="panelErrors.release" show-icon type="error" :message="panelErrors.release" />
        <div v-else-if="releasesLoaded && !filteredReleases.length" class="fw-muted py-8 text-center" role="status">当前项目的 {{ selectedChannel }} 渠道没有发行记录。</div>
        <Table v-else :columns="releaseColumns" :data-source="filteredReleases" :loading="pending.release" :pagination="{ pageSize: 10 }" row-key="id" :scroll="{ x: 1300 }" size="small">
          <template #bodyCell="{ column, record }">
            <template v-if="column.key === 'project'">{{ projectLabel(releaseProject(asRelease(record))) }}</template>
            <template v-else-if="column.key === 'channel'"><Tag :color="record.channel === 'stable' ? 'blue' : 'gold'">{{ record.channel }}</Tag></template>
            <template v-else-if="column.key === 'version'"><span class="font-semibold">{{ record.version }}</span><Tag v-if="record.latest" color="green" class="ml-1">latest</Tag></template>
            <template v-else-if="column.key === 'status'"><Tag :color="statusColor(record.status)">{{ record.status === 'published' ? '已发布' : record.status || '—' }}</Tag></template>
            <template v-else-if="column.key === 'revision'"><span :title="record.revision" class="font-mono text-xs">{{ record.revision?.slice(0, 12) || '—' }}</span></template>
            <template v-else-if="column.key === 'digest'"><span :title="releaseDigest(asRelease(record))" class="font-mono text-xs">{{ releaseDigest(asRelease(record)).slice(0, 16) }}</span></template>
            <template v-else-if="column.key === 'size'"><div v-for="artifact in asRelease(record).artifacts" :key="artifact.key" class="text-xs">{{ artifact.name }}：{{ formatBytes(artifact.size) }}</div><span v-if="!asRelease(record).artifacts?.length">{{ formatBytes(record.size) }}</span></template>
            <template v-else-if="column.key === 'head_status'"><Tag :color="statusColor(record.head_status)">{{ record.head_status || (pending.head ? '检查中' : '未检查') }}</Tag></template>
            <template v-else-if="column.key === 'published_at'">{{ formatDate(record.published_at) }}</template>
            <template v-else-if="column.key === 'actions'">
              <Space wrap>
                <RouterLink
                  v-if="canDeploy && record.status === 'published'"
                  :to="{ name: 'Deployments', query: { project: selectedProject, channel: record.channel, version: record.version } }"
                >部署到服务器</RouterLink>
                <Button v-if="canRollback" danger size="small" @click="showRollbackModal(asRelease(record))">回滚到此版本</Button>
              </Space>
            </template>
          </template>
        </Table>
      </Card>

      <Card v-if="releaseScope" :loading="pending.storage" title="最近的发行任务与对象存储">
        <Alert v-if="panelErrors.storage" show-icon type="error" :message="panelErrors.storage" />
        <template v-else-if="!pending.storage">
          <ReleaseJobs :jobs="storage.jobs" />
          <div class="storage-summary fw-muted text-sm">
            <strong>对象存储</strong>
            <Tag :color="reachabilityColor">{{ reachabilityLabel }}</Tag>
            <span>{{ storage.provider || '—' }} / {{ storage.prefix || '—' }}</span>
            <span>{{ storage.bucket || 'Bucket 未返回' }} · {{ storage.region || '区域未返回' }}</span>
            <span>连通性检查 {{ formatDate(connectivityCheckedAt) }}</span>
          </div>
        </template>
      </Card>

      <Card v-if="releaseScope" title="发布 / 校验 / 回滚审计">
        <Alert v-if="panelErrors.audit" show-icon type="error" :message="panelErrors.audit" />
        <div v-else-if="!pending.audit && !audits.length" class="fw-muted py-8 text-center" role="status">当前项目的 {{ selectedChannel }} 渠道没有发行审计记录。</div>
        <template v-else>
          <div v-if="!pending.audit" class="fw-muted mb-3 text-sm">本次读取 {{ audits.length }} 条审计记录</div>
          <Table :columns="auditColumns" :data-source="audits" :loading="pending.audit" :pagination="{ pageSize: 10 }" row-key="id" :scroll="{ x: 1100 }" size="small">
            <template #bodyCell="{ column, record }">
              <template v-if="column.key === 'created_at'">{{ formatDate(record.created_at) }}</template>
              <template v-else-if="column.key === 'project'">{{ projectLabel(record.project || record.project_id) }} / {{ record.channel || '—' }}</template>
              <template v-else-if="column.key === 'action'">{{ record.action || record.operation || '—' }}</template>
              <template v-else-if="column.key === 'status'"><Tag :color="statusColor(record.status)">{{ record.status || '—' }}</Tag></template>
              <template v-else-if="column.key === 'progress'"><Progress v-if="typeof record.progress === 'number'" :percent="progressPercent(record.progress)" size="small" :status="record.status === 'failed' ? 'exception' : 'normal'" /><span v-else>—</span></template>
              <template v-else-if="column.key === 'before' || column.key === 'after'"><span class="font-mono text-xs">{{ auditField(record, column.key) }}</span></template>
              <template v-else>{{ auditField(record, column.dataIndex) }}</template>
            </template>
          </Table>
        </template>
      </Card>
    </div>

    <Modal v-model:open="publishOpen" :confirm-loading="submitting" ok-text="提交发布任务" title="确认发布版本" @ok="submitPublish">
      <Alert class="mb-4" message="服务端校验通过后将更新所选渠道的 latest 指针。仅填写受保护的 staging 引用，请勿输入本地路径或云凭据。" show-icon type="info" />
      <Alert v-if="stageRemotePending" class="mb-4" message="远端 staging 结果暂时无法确认" description="服务端可能仍在下载和校验资产。请稍后直接提交当前 staging 引用；不要再次发起远端下载，否则会产生 staging 冲突。" show-icon type="warning" />
      <Form layout="vertical">
        <Form.Item label="当前项目" required><Input :value="publishModel.project" disabled /></Form.Item>
        <Form.Item label="发行渠道"><Select v-model:value="publishModel.channel"><Select.Option value="stable">stable</Select.Option><Select.Option value="beta">beta</Select.Option></Select></Form.Item>
        <Form.Item label="数字版本" required><Input v-model:value="publishModel.version" pattern="(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)" placeholder="例如 1.0.14" /></Form.Item>
        <Form.Item label="Tag"><Input v-model:value="publishModel.tag" placeholder="可选，默认 v + 数字版本" /></Form.Item>
        <Form.Item label="完整 40 位 Revision" required><Input v-model:value="publishModel.revision" :maxlength="40" placeholder="40 位 commit SHA" /></Form.Item>
        <Form.Item label="受保护 staging 引用" required><Input v-model:value="publishModel.staging_ref" :maxlength="128" placeholder="例如 job-20261020-001" /></Form.Item>
      </Form>
    </Modal>

    <Modal v-model:open="remoteOpen" :confirm-loading="submitting" ok-text="下载远端 Release" title="从 GitHub Release 获取" @ok="submitRemote">
      <Alert class="mb-4" message="服务端会按项目绑定的 GitHub 仓库读取 Release，并校验远端 SHA256SUMS；下载成功后仍需提交发布任务。" show-icon type="info" />
      <Button class="mb-4" :loading="latestReleasePending" @click="discoverLatestRelease">自动填充最新正式 Release</Button>
      <Form layout="vertical">
        <Form.Item label="Release Tag" required><Input v-model:value="remoteModel.tag" placeholder="例如 v1.0.2" /></Form.Item>
        <Form.Item label="受保护 staging 引用" required><Input v-model:value="remoteModel.staging_ref" :maxlength="128" placeholder="例如 job-20261021-001" /></Form.Item>
        <Form.Item label="资产名称（逗号分隔）" required><Input v-model:value="remoteModel.assets" placeholder="例如 app.tar.gz, app.zip" /></Form.Item>
        <Form.Item label="manifest JSON" required><Input.TextArea v-model:value="remoteModel.manifest" :rows="10" placeholder="粘贴包含 assets、revision、releaseId 等字段的 manifest.json" /></Form.Item>
      </Form>
    </Modal>

    <Modal v-model:open="rollbackOpen" :ok-button-props="{ danger: true }" :confirm-loading="submitting" ok-text="确认回滚" title="确认回滚 latest 指针" @ok="submitRollback">
      <Alert class="mb-4" message="回滚只切换 latest 指针，历史资产和已部署的服务器保持不变。需要超级管理员权限。" show-icon type="warning" />
      <p>目标项目 <strong>{{ projectLabel(rollbackModel.project) }}（{{ rollbackModel.project }}）</strong></p>
      <p>回滚到 <strong>{{ rollbackModel.channel }} / {{ rollbackModel.version }}</strong></p>
      <Form layout="vertical">
        <Form.Item label="二次确认" required><Input v-model:value="rollbackModel.confirmation" placeholder="输入 ROLLBACK" /></Form.Item>
        <Form.Item label="回滚原因" required><Input.TextArea v-model:value="rollbackModel.reason" :rows="3" placeholder="说明回滚原因" /></Form.Item>
      </Form>
    </Modal>

    <Modal
      :open="Boolean(syncTarget)"
      @cancel="syncTarget = undefined"
      :ok-button-props="{ danger: true }"
      ok-text="确认检查并同步"
      title="确认检查并同步发行版本"
      @ok="confirmLatestSync"
    >
      <Alert
        class="mb-4"
        message="此操作会提交后台同步任务"
        description="服务端将重新读取项目绑定的 GitHub 正式 Release，并在校验通过后可能发布到当前项目和渠道，更新 latest 指针。不会执行服务器部署。"
        show-icon
        type="warning"
      />
      <p>目标项目 <strong>{{ projectLabel(syncTarget?.project) }}（{{ syncTarget?.project }}）</strong></p>
      <p>发行渠道 <strong>{{ syncTarget?.channel }}</strong></p>
      <p class="fw-muted text-sm">如果请求超时，请先查看任务状态再决定是否重新查询，避免重复提交。</p>
    </Modal>
  </ProjectPage>
</template>

<style scoped>
.storage-summary {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 16px;
  margin-top: 16px;
  padding-top: 16px;
  border-top: 1px solid hsl(var(--border));
  overflow-wrap: anywhere;
}
</style>
