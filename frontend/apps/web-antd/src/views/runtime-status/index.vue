<script setup lang="ts">
import type { RuntimeStatus } from '#/api/platform';

import { computed, ref, watch } from 'vue';
import { useAccess } from '@vben/access';
import { Page } from '@vben/common-ui';
import { Activity, CircleAlert, CircleCheckBig, CircleX, RotateCw } from '@vben/icons';
import { Alert, Button } from 'ant-design-vue';

import { getRuntimeStatusApi } from '#/api';

const { hasAccessByCodes } = useAccess();
const canView = computed(() => hasAccessByCodes(['settings.manage']));
const loading = ref(false);
const error = ref('');
const result = ref<RuntimeStatus>();
let permissionVersion = 0;

const overallLabel = computed(() => ({
  healthy: '运行正常',
  degraded: result.value?.components.objectStorage.provider === 'MemoryObjectStore'
    ? '服务可用，持久化未配置'
    : '服务可用，部分检查未配置',
  unavailable: '存在异常',
}[result.value?.status || 'unavailable']));

const overallDescription = computed(() => ({
  healthy: '应用、数据库和对象存储检查均已返回正常结果。',
  degraded: '应用和数据库检查正常，对象存储未配置连通性检查。',
  unavailable: '至少有一项检查未通过，请根据下方组件状态排查。',
}[result.value?.status || 'unavailable']));

function formatDate(value: string | null | undefined) {
  if (!value) return '未检查';
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? value : date.toLocaleString('zh-CN', { hour12: false });
}

function componentLabel(status: string) {
  return ({ healthy: '正常', unavailable: '不可用', not_configured: '未配置' } as Record<string, string>)[status] || '未知';
}

function componentClass(status: string) {
  if (status === 'healthy') return 'runtime-status__state runtime-status__state--healthy';
  if (status === 'unavailable') return 'runtime-status__state runtime-status__state--unavailable';
  return 'runtime-status__state runtime-status__state--neutral';
}

const storageSummary = computed(() => {
  const storage = result.value?.components.objectStorage;
  if (!storage) return null;
  if (storage.status === 'not_configured') {
    if (storage.provider === 'MemoryObjectStore') {
      return {
        label: '当前为内存存储',
        value: '数据不会持久保存',
        detail: '配置对象存储以启用持久化发行制品',
      };
    }
    return {
      label: storage.provider || '对象存储',
      value: '未配置连通性检查',
      detail: '服务端没有返回对象存储探针结果，不能据此判断存储是否可用。',
    };
  }
  return {
    label: storage.provider || '对象存储',
    value: storage.bucket || '未提供 Bucket',
    detail: [
      storage.region || '区域未提供',
      storage.connectivityCheckedAt ? `检查于 ${formatDate(storage.connectivityCheckedAt)}` : '',
    ].filter(Boolean).join(' · '),
  };
});

async function refresh() {
  if (!canView.value || loading.value) return;
  const version = permissionVersion;
  loading.value = true;
  error.value = '';
  try {
    const status = await getRuntimeStatusApi();
    if (version === permissionVersion) result.value = status;
  } catch {
    if (version !== permissionVersion) return;
    result.value = undefined;
    error.value = '运行状态读取失败，请确认服务可用和当前账号权限。';
  } finally {
    if (version === permissionVersion) loading.value = false;
  }
}

watch(canView, (allowed) => {
  // 撤权后清除旧结果，重新授权时忽略先前尚未返回的请求。
  permissionVersion += 1;
  loading.value = false;
  error.value = '';
  result.value = undefined;
  if (allowed) void refresh();
}, { immediate: true, flush: 'sync' });
</script>

<template>
  <Page title="运行状态" description="查看 Fuwu 服务、数据库和对象存储的最近一次检查结果">
    <div class="runtime-status">
      <div v-if="canView" class="fw-toolbar runtime-status__toolbar">
        <div class="runtime-status__checked">
          <span>最近检查</span>
          <time>{{ formatDate(result?.checkedAt) }}</time>
        </div>
        <Button :loading="loading" @click="refresh">
          <template #icon><RotateCw :size="15" /></template>
          刷新状态
        </Button>
      </div>

      <Alert v-if="!canView" message="当前账号没有运行状态查看权限。" type="warning" show-icon class="runtime-status__alert" />
      <Alert v-else-if="error" :message="error" type="error" show-icon class="runtime-status__alert" />

      <section v-else-if="result" class="runtime-status__overview" aria-live="polite">
        <div :class="['runtime-status__signal', `runtime-status__signal--${result.status}`]">
          <component :is="result.status === 'healthy' ? CircleCheckBig : result.status === 'degraded' ? Activity : CircleX" :size="27" :stroke-width="1.8" />
          <div>
            <div class="runtime-status__signal-title">{{ overallLabel }}</div>
            <div class="runtime-status__signal-caption">{{ overallDescription }}</div>
          </div>
        </div>
        <div class="runtime-status__version">
          <span>当前版本</span>
          <strong>{{ result.components.application.version }}</strong>
        </div>
      </section>
      <section v-else class="runtime-status__loading" aria-live="polite">
        {{ loading ? '正在检查运行状态' : '尚未获取运行状态' }}
      </section>

      <section v-if="canView && result" class="runtime-status__components" aria-label="组件状态">
        <article class="runtime-status__component">
          <div class="runtime-status__component-heading">
            <h2>Fuwu 服务</h2>
            <span :class="componentClass(result.components.application.status)">{{ componentLabel(result.components.application.status) }}</span>
          </div>
          <p>应用版本</p>
          <strong>{{ result.components.application.version }}</strong>
        </article>

        <article class="runtime-status__component">
          <div class="runtime-status__component-heading">
            <h2>SQLite 数据库</h2>
            <span :class="componentClass(result.components.database.status)">{{ componentLabel(result.components.database.status) }}</span>
          </div>
          <p>发行数据读延迟</p>
          <strong>{{ result.components.database.releaseRepositoryLatencyMs }} ms</strong>
          <p class="runtime-status__secondary">管理数据读延迟 {{ result.components.database.latencyMs }} ms</p>
        </article>

        <article class="runtime-status__component">
          <div class="runtime-status__component-heading">
            <h2>对象存储</h2>
            <span :class="componentClass(result.components.objectStorage.status)">{{ componentLabel(result.components.objectStorage.status) }}</span>
          </div>
          <template v-if="storageSummary">
            <p>{{ storageSummary.label }}</p>
            <strong>{{ storageSummary.value }}</strong>
            <p class="runtime-status__secondary">{{ storageSummary.detail }}</p>
          </template>
        </article>
      </section>

      <div v-if="canView && result?.status === 'unavailable'" class="runtime-status__note" role="status">
        <CircleAlert :size="16" />
        <span>有组件未通过检查，请核对部署配置和服务端日志。</span>
      </div>
    </div>
  </Page>
</template>

<style scoped>
.runtime-status {
  --runtime-healthy: #087443;
  --runtime-unavailable: #b42318;
  --runtime-degraded: #8a4b08;
  color: hsl(var(--foreground));
}
.dark .runtime-status {
  --runtime-healthy: #56d493;
  --runtime-unavailable: #ff7972;
  --runtime-degraded: #ffcb66;
}
.runtime-status__toolbar {
  color: hsl(var(--foreground));
  padding: 0 0 18px;
  border-bottom: 1px solid hsl(var(--border));
}
.runtime-status__checked {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px;
  font-size: 13px;
}
.runtime-status__checked time {
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
.runtime-status__toolbar :deep(.ant-btn) {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.runtime-status__alert {
  margin-top: 16px;
}
.runtime-status__overview {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 22px;
  margin-top: 18px;
  padding: 22px 20px;
  border: 1px solid hsl(var(--border));
  border-radius: var(--radius);
  background: hsl(var(--card));
}
.runtime-status__signal {
  display: flex;
  align-items: flex-start;
  gap: 14px;
  min-width: 0;
}
.runtime-status__signal > div { min-width: 0; }
.runtime-status__signal :deep(svg) { flex-shrink: 0; }
.runtime-status__signal--healthy { color: var(--runtime-healthy); }
.runtime-status__signal--unavailable { color: var(--runtime-unavailable); }
.runtime-status__signal--degraded { color: var(--runtime-degraded); }
.runtime-status__signal-title {
  color: hsl(var(--foreground));
  font-size: 22px;
  font-weight: 650;
  line-height: 1.25;
}
.runtime-status__signal-caption {
  max-width: 52ch;
  margin-top: 5px;
  color: hsl(var(--muted-foreground));
  font-size: 13px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}
.runtime-status__version {
  display: grid;
  gap: 5px;
  min-width: 0;
  overflow-wrap: anywhere;
}
.runtime-status__version span {
  color: hsl(var(--muted-foreground));
  font-size: 12px;
}
.runtime-status__version strong {
  color: hsl(var(--foreground));
  font-size: 17px;
  font-variant-numeric: tabular-nums;
}
.runtime-status__components {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  margin-top: 18px;
  border: 1px solid hsl(var(--border));
  border-radius: var(--radius);
  background: hsl(var(--card));
}
.runtime-status__component {
  min-width: 0;
  padding: 22px 24px;
  overflow-wrap: anywhere;
}
.runtime-status__component + .runtime-status__component {
  border-left: 1px solid hsl(var(--border));
}
.runtime-status__component-heading {
  display: flex;
  min-height: 30px;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
}
.runtime-status__component h2 {
  margin: 0;
  color: hsl(var(--foreground));
  font-size: 14px;
  font-weight: 600;
}
.runtime-status__state {
  font-size: 12px;
  line-height: 20px;
  white-space: nowrap;
}
.runtime-status__state::before {
  display: inline-block;
  width: 7px;
  height: 7px;
  margin: 0 7px 1px 0;
  border-radius: 50%;
  background: currentColor;
  content: '';
}
.runtime-status__state--healthy { color: var(--runtime-healthy); }
.runtime-status__state--unavailable { color: var(--runtime-unavailable); }
.runtime-status__state--neutral { color: hsl(var(--muted-foreground)); }
.runtime-status__component > p {
  margin: 17px 0 5px;
  color: hsl(var(--muted-foreground));
  font-size: 13px;
}
.runtime-status__component > strong {
  display: block;
  overflow-wrap: anywhere;
  color: hsl(var(--foreground));
  font-size: 17px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
.runtime-status__component > .runtime-status__secondary {
  margin-top: 9px;
  color: hsl(var(--muted-foreground));
  line-height: 1.6;
}
.runtime-status__note {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  margin-top: 16px;
  padding: 13px 16px;
  border: 1px solid hsl(var(--destructive) / 0.35);
  border-radius: var(--radius);
  color: var(--runtime-unavailable);
  background: hsl(var(--card));
  font-size: 13px;
}
.runtime-status__note :deep(svg) { flex: 0 0 auto; margin-top: 1px; }
.runtime-status__loading {
  padding: 36px 0;
  font-size: 14px;
}
@media (max-width: 760px) {
  .runtime-status__toolbar { align-items: flex-start; flex-direction: column; }
  .runtime-status__components { grid-template-columns: 1fr; }
  .runtime-status__component + .runtime-status__component { border-top: 1px solid hsl(var(--border)); border-left: 0; }
  .runtime-status__overview { align-items: flex-start; }
}
</style>
