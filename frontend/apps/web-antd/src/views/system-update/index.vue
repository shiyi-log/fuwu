<script setup lang="ts">
import type { SafeRequestError } from '#/api/request-errors';
import type {
  SystemUpdateAsset,
  SystemUpdateJob,
  SystemUpdateResponse,
} from '#/api/system-update';

import { computed, onBeforeUnmount, onMounted, ref } from 'vue';

import { useAccess } from '@vben/access';
import { Page } from '@vben/common-ui';

import {
  Alert,
  Button,
  Card,
  Descriptions,
  List,
  Modal,
  Progress,
  Space,
  Spin,
  Tag,
  message,
} from 'ant-design-vue';

import { getSystemUpdateApi, getSystemUpdateJobApi } from '#/api';

import { clearJobId, pendingSubmission, storedJobId, submitOnce } from './submission';

const TERMINAL_STATUSES = new Set<SystemUpdateJob['status']>([
  'succeeded',
  'failed',
  'rolled_back',
]);

const { hasAccessByCodes } = useAccess();
const canManage = computed(() => hasAccessByCodes(['fuwu.update.manage']));

const loading = ref(false);
const starting = ref(false);
const error = ref('');
const notice = ref('');
const trackedJobId = ref('');
const retrySeconds = ref(0);
const update = ref<SystemUpdateResponse>();
const job = ref<SystemUpdateJob>();
const confirmOpen = ref(false);
let pollTimer: ReturnType<typeof setTimeout> | undefined;
let disposed = false;

function formatDate(value: string | null | undefined) {
  if (!value) return '—';
  const date = new Date(value);
  return Number.isNaN(date.valueOf())
    ? value
    : date.toLocaleString('zh-CN', { hour12: false });
}

function formatBytes(value: number) {
  if (!Number.isFinite(value) || value < 0) return '—';
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  if (value < 1024 * 1024 * 1024) return `${(value / 1024 / 1024).toFixed(1)} MB`;
  return `${(value / 1024 / 1024 / 1024).toFixed(1)} GB`;
}

function safeReleaseUrl(value: string | undefined) {
  if (!value) return '';
  try {
    const url = new URL(value);
    if (url.protocol !== 'https:') return '';
    if (url.hostname !== 'github.com' || url.port || url.username || url.password || url.search || url.hash) return '';
    if (!/^\/shiyi-work\/fuwu\/releases\/tag\/v[0-9]+\.[0-9]+\.[0-9]+$/.test(url.pathname)) return '';
    return url.href;
  } catch {
    return '';
  }
}

function safeAssets(value: SystemUpdateAsset[] | undefined) {
  if (!Array.isArray(value)) return [];
  return value.filter((asset) =>
    asset && typeof asset.name === 'string' &&
    (typeof asset.digest === 'string' || asset.digest === null) &&
    Number.isFinite(asset.size) && asset.size >= 0,
  );
}

const releaseUrl = computed(() => safeReleaseUrl(update.value?.releaseUrl));
const assets = computed(() => safeAssets(update.value?.assets));
const statusLabel = computed(() => update.value?.updateAvailable ? '有可用更新' : '已是最新版本');
const statusColor = computed(() => update.value?.updateAvailable ? 'orange' : 'green');
const jobLabel = computed(() => ({
  queued: '排队中', running: '更新中', downloading: '下载中', verifying: '校验中', preparing: '准备中',
  backing_up: '备份数据中', switching: '切换版本中', restarting: '重启服务中',
  health_check: '健康检查中', succeeded: '更新成功', failed: '更新失败',
  rolling_back: '正在回滚', rolled_back: '已回滚',
}[job.value?.status || 'queued'] || '处理中'));
const jobColor = computed(() => {
  if (job.value?.status === 'succeeded') return 'green';
  if (job.value?.status === 'failed' || job.value?.status === 'rolled_back') return 'red';
  return 'blue';
});
const updateBusy = computed(() => starting.value || Boolean(trackedJobId.value));

function stopPolling() {
  if (pollTimer !== undefined) clearTimeout(pollTimer);
  pollTimer = undefined;
}

function schedule(read: () => Promise<void>, seconds: number) {
  stopPolling();
  if (!disposed && canManage.value) {
    pollTimer = setTimeout(() => void read(), seconds * 1000);
  }
}

// 只重试读取。升级提交即使超时也不能重放，否则可能创建第二个任务。
function retryRead(cause: unknown, read: () => Promise<void>) {
  const { status, code } = (cause ?? {}) as SafeRequestError;
  const transient = status === undefined
    ? ['ERR_NETWORK', 'ECONNABORTED', 'ECONNRESET', 'ETIMEDOUT', 'ERR_BAD_RESPONSE'].includes(code ?? '')
    : status === 408 || status === 429 || (status >= 500 && status < 600);
  if (!transient) {
    retrySeconds.value = 0;
    return false;
  }
  retrySeconds.value = Math.min(10, retrySeconds.value * 2 || 1);
  schedule(read, retrySeconds.value);
  return true;
}

async function pollJob() {
  const id = trackedJobId.value;
  if (!id || disposed || !canManage.value) return;
  stopPolling();
  let current: SystemUpdateJob;
  try {
    current = await getSystemUpdateJobApi(id);
  } catch (cause) {
    if (disposed || !canManage.value || id !== trackedJobId.value) return;
    if (retryRead(cause, pollJob)) return;
    if ((cause as SafeRequestError | null)?.status === 404) {
      clearJobId();
      trackedJobId.value = '';
      job.value = undefined;
      notice.value = '无法读取更新任务，记录不存在。请先核对当前版本，避免重复提交。';
      await load();
    } else {
      error.value = '无法读取更新任务，请检查登录状态、权限和任务 ID。';
    }
    return;
  }
  if (disposed || !canManage.value || id !== trackedJobId.value) return;
  retrySeconds.value = 0;
  if (current.jobId !== id) {
    error.value = '返回的任务 ID 不匹配，已停止查询。';
    return;
  }
  job.value = current;
  if (!TERMINAL_STATUSES.has(current.status)) {
    schedule(pollJob, 2);
    return;
  }
  clearJobId();
  trackedJobId.value = '';
  if (current.status === 'succeeded') {
    message.success(`系统已更新到 ${current.toVersion}`);
  } else if (current.status === 'failed') {
    message.error(current.message || '系统更新失败');
  }
  // 版本查询与任务终态分开。即使服务暂时不可用，也保留完成结果。
  update.value = undefined;
  await load();
}

async function load() {
  if (disposed || loading.value || trackedJobId.value || !canManage.value) return;
  stopPolling();
  loading.value = true;
  error.value = '';
  try {
    const latest = await getSystemUpdateApi();
    if (disposed || !canManage.value) return;
    update.value = latest;
    retrySeconds.value = 0;
  } catch (cause) {
    if (disposed || !canManage.value) return;
    update.value = undefined;
    if (!retryRead(cause, load)) error.value = '系统更新信息加载失败，请检查登录状态和权限。';
  } finally {
    loading.value = false;
  }
}

function showUpdateConfirm() {
  if (!canManage.value || !update.value?.updateAvailable || updateBusy.value || loading.value) return;
  confirmOpen.value = true;
}

function startUpdate() {
  if (!canManage.value || !update.value?.updateAvailable || updateBusy.value || loading.value) return;
  void followSubmission(submitOnce(update.value.tag));
}

async function followSubmission(submission: ReturnType<typeof submitOnce>) {
  starting.value = true;
  error.value = '';
  notice.value = '';
  try {
    const { created, persisted } = await submission;
    if (disposed || !canManage.value) return;
    if (!persisted) {
      notice.value = '更新任务已提交，但浏览器无法保存任务 ID；请保持本页打开直至任务完成。';
    }
    trackedJobId.value = created.jobId;
    job.value = created;
    confirmOpen.value = false;
    message.success('更新任务已提交，页面会持续显示执行进度。');
    void pollJob();
  } catch {
    confirmOpen.value = false;
    error.value = '未确认更新任务是否提交成功，请核对服务状态，避免重复提交。';
  } finally {
    starting.value = false;
  }
}

onMounted(() => {
  if (!canManage.value) return;
  const pending = pendingSubmission();
  if (pending) {
    void followSubmission(pending);
    return;
  }
  // 恢复任务不依赖 GitHub 最新版本查询，重启期间直接跟踪原任务。
  trackedJobId.value = storedJobId();
  if (trackedJobId.value) void pollJob();
  else void load();
});
onBeforeUnmount(() => {
  disposed = true;
  stopPolling();
});
</script>

<template>
  <Page title="系统更新" description="检查并在线升级 Fuwu 服务">
    <Alert v-if="!canManage" message="当前账号没有系统更新权限。" show-icon type="error" />
    <Alert v-if="error" :message="error" show-icon type="error" class="mb-4" />
    <Alert v-if="notice" :message="notice" show-icon type="warning" class="mb-4" />
    <Alert
      v-if="canManage && retrySeconds"
      :message="`服务暂时不可用，${retrySeconds} 秒后自动重试${trackedJobId ? '原任务查询，请勿重复提交' : '版本查询'}。`"
      show-icon type="warning" class="mb-4"
    />
    <div v-if="canManage && starting && !update" class="mb-4">正在等待更新任务编号…</div>
    <div v-if="canManage && trackedJobId && !job" class="mb-4">更新任务 ID：{{ trackedJobId }}</div>
    <Spin v-if="canManage" :spinning="loading && !job">
      <Card v-if="job" class="mb-4" title="更新任务">
        <div class="flex flex-wrap items-center gap-3">
          <Tag :color="jobColor">{{ jobLabel }}</Tag>
          <span class="text-sm text-gray-500">{{ job.message || '服务端正在处理更新任务。' }}</span>
        </div>
        <Progress class="mt-3" :percent="Math.max(0, Math.min(100, job.progress))" :status="job.status === 'failed' ? 'exception' : job.status === 'succeeded' ? 'success' : 'active'" />
        <Descriptions class="mt-3" :column="1" bordered size="small">
          <Descriptions.Item label="任务 ID">{{ job.jobId }}</Descriptions.Item>
          <Descriptions.Item label="版本变更">{{ job.fromVersion }} → {{ job.toVersion }}</Descriptions.Item>
          <Descriptions.Item label="开始时间">{{ formatDate(job.startedAt) }}</Descriptions.Item>
          <Descriptions.Item label="更新时间">{{ formatDate(job.updatedAt) }}</Descriptions.Item>
          <Descriptions.Item v-if="job.errorCode" label="错误代码">{{ job.errorCode }}</Descriptions.Item>
        </Descriptions>
      </Card>

      <template v-if="update">
        <Alert
          v-if="update.updateAvailable && !updateBusy"
          message="已发现新版本，可从此页面提交线上更新任务。"
          show-icon
          type="warning"
          class="mb-4"
        />
        <div class="grid grid-cols-1 gap-4 xl:grid-cols-3">
          <Card title="更新状态">
            <Tag :color="statusColor">{{ statusLabel }}</Tag>
            <div class="mt-3 text-2xl font-semibold">{{ update.currentVersion }}</div>
            <div class="mt-1 text-sm text-gray-500">当前服务版本</div>
          </Card>
          <Card title="最新正式版">
            <div class="text-2xl font-semibold">{{ update.latestVersion }}</div>
            <div class="mt-1 text-sm text-gray-500">{{ update.tag }} · {{ formatDate(update.publishedAt) }}</div>
          </Card>
          <Card title="发行操作">
            <Space wrap>
              <Button :loading="loading" :disabled="updateBusy" @click="load()">重新检查</Button>
              <Button v-if="update.updateAvailable" type="primary" :disabled="updateBusy || loading" @click="showUpdateConfirm">在线更新</Button>
              <a v-if="releaseUrl" :href="releaseUrl" target="_blank" rel="noopener noreferrer">查看 GitHub Release</a>
            </Space>
          </Card>
        </div>

        <Card class="mt-4" title="版本信息">
          <Descriptions :column="1" bordered size="small">
            <Descriptions.Item label="当前版本">{{ update.currentVersion }}</Descriptions.Item>
            <Descriptions.Item label="最新版本">{{ update.latestVersion }}</Descriptions.Item>
            <Descriptions.Item label="Tag">{{ update.tag }}</Descriptions.Item>
            <Descriptions.Item label="发布时间">{{ formatDate(update.publishedAt) }}</Descriptions.Item>
            <Descriptions.Item label="Release 地址">{{ releaseUrl || '未返回有效 GitHub Release 地址' }}</Descriptions.Item>
          </Descriptions>
        </Card>

        <Card class="mt-4" title="发行说明">
          <pre class="m-0 max-h-[28rem] overflow-auto whitespace-pre-wrap break-words">{{ update.notes || '该版本没有发行说明。' }}</pre>
        </Card>

        <Card class="mt-4" title="发行资产">
          <List v-if="assets.length" :data-source="assets" item-layout="horizontal">
            <template #renderItem="{ item }">
              <List.Item>
                <List.Item.Meta :description="`${formatBytes(item.size)} · SHA-256 ${item.digest || '未提供'}`" :title="item.name" />
              </List.Item>
            </template>
          </List>
          <div v-else class="text-sm text-gray-500">没有可显示的发行资产。</div>
        </Card>
      </template>
    </Spin>
    <Modal v-model:open="confirmOpen" title="确认在线更新" :confirm-loading="starting" ok-text="开始更新" cancel-text="取消" @ok="startUpdate">
      <Alert type="warning" show-icon :message="`将从 ${update?.currentVersion} 更新到 ${update?.latestVersion}（${update?.tag}）。服务会按发布包校验、备份、切换并重启，失败时尝试回滚。`" />
    </Modal>
  </Page>
</template>
