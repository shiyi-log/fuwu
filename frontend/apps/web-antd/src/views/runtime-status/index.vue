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
  degraded: '服务可用，持久化未配置',
  unavailable: '存在异常',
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
  <Page title="运行状态" description="查看 Fuwu 服务、数据库和对象存储的实时检查结果">
    <div class="runtime-status">
      <div v-if="canView" class="runtime-status__toolbar">
        <div class="runtime-status__checked">
          最近检查 <time>{{ formatDate(result?.checkedAt) }}</time>
        </div>
        <Button :loading="loading" @click="refresh">
          <template #icon><RotateCw :size="15" /></template>
          刷新状态
        </Button>
      </div>

      <Alert v-if="error" :message="error" type="error" show-icon class="runtime-status__alert" />
      <Alert v-if="!canView" message="当前账号没有运行状态查看权限。" type="warning" show-icon class="runtime-status__alert" />

      <section v-else-if="result" class="runtime-status__overview" aria-live="polite">
        <div :class="['runtime-status__signal', `runtime-status__signal--${result.status}`]">
          <component :is="result.status === 'healthy' ? CircleCheckBig : result.status === 'degraded' ? Activity : CircleX" :size="25" :stroke-width="1.8" />
          <div>
            <div class="runtime-status__signal-title">{{ overallLabel }}</div>
            <div class="runtime-status__signal-caption">当前已检查 3 项服务组件</div>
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
          <template v-if="result.components.objectStorage.status !== 'not_configured'">
            <p>{{ result.components.objectStorage.provider }}</p>
            <strong>{{ result.components.objectStorage.bucket || '未提供 Bucket' }}</strong>
            <p class="runtime-status__secondary">
              {{ result.components.objectStorage.region || '区域未提供' }}
              <template v-if="result.components.objectStorage.connectivityCheckedAt">
                <span class="runtime-status__separator">·</span>
                检查于 {{ formatDate(result.components.objectStorage.connectivityCheckedAt) }}
              </template>
            </p>
          </template>
          <template v-else>
            <p>目前使用内存存储</p>
            <strong>数据不会持久保存</strong>
            <p class="runtime-status__secondary">配置对象存储以启用持久化发行制品</p>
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
.runtime-status { color: #1d2939; }
.runtime-status__toolbar { display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 0 0 18px; border-bottom: 1px solid #e5e9ef; }
.runtime-status__checked { display: flex; flex-wrap: wrap; align-items: baseline; gap: 8px; color: #667085; font-size: 13px; }
.runtime-status__checked time { color: #344054; font-variant-numeric: tabular-nums; }
.runtime-status__toolbar :deep(.ant-btn) { display: inline-flex; align-items: center; gap: 6px; }
.runtime-status__alert { margin-top: 16px; }
.runtime-status__overview { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 22px; padding: 27px 0 26px; border-bottom: 1px solid #e5e9ef; }
.runtime-status__signal { display: flex; align-items: center; gap: 14px; }
.runtime-status__signal--healthy { color: #16794b; }
.runtime-status__signal--unavailable { color: #b42318; }
.runtime-status__signal--degraded { color: #b54708; }
.runtime-status__signal-title { color: #182230; font-size: 22px; font-weight: 650; }
.runtime-status__signal-caption { margin-top: 3px; color: #667085; font-size: 13px; }
.runtime-status__version { display: grid; gap: 5px; min-width: 130px; }
.runtime-status__version span { color: #667085; font-size: 12px; }
.runtime-status__version strong { font-size: 17px; font-variant-numeric: tabular-nums; }
.runtime-status__components { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); }
.runtime-status__component { min-width: 0; padding: 23px 24px 22px 0; }
.runtime-status__component + .runtime-status__component { padding-left: 24px; border-left: 1px solid #e5e9ef; }
.runtime-status__component-heading { display: flex; min-height: 30px; flex-wrap: wrap; align-items: flex-start; justify-content: space-between; gap: 8px; }
.runtime-status__component h2 { margin: 0; color: #344054; font-size: 14px; font-weight: 600; }
.runtime-status__state { font-size: 12px; line-height: 20px; white-space: nowrap; }
.runtime-status__state::before { display: inline-block; width: 7px; height: 7px; margin: 0 7px 1px 0; border-radius: 50%; background: currentColor; content: ''; }
.runtime-status__state--healthy { color: #16804a; }
.runtime-status__state--unavailable { color: #b42318; }
.runtime-status__state--neutral { color: #667085; }
.runtime-status__component > p { margin: 17px 0 5px; color: #667085; font-size: 12px; }
.runtime-status__component > strong { display: block; overflow-wrap: anywhere; color: #182230; font-size: 17px; font-weight: 600; font-variant-numeric: tabular-nums; }
.runtime-status__component > .runtime-status__secondary { margin-top: 9px; color: #667085; line-height: 1.6; }
.runtime-status__separator { margin: 0 7px; color: #98a2b3; }
.runtime-status__note { display: flex; align-items: flex-start; gap: 9px; padding: 13px 0; border-top: 1px solid #e5e9ef; color: #b42318; font-size: 13px; }
.runtime-status__note :deep(svg) { flex: 0 0 auto; margin-top: 1px; }
.runtime-status__loading { padding: 36px 0; color: #667085; font-size: 14px; }
@media (max-width: 760px) {
  .runtime-status__components { grid-template-columns: 1fr; }
  .runtime-status__component, .runtime-status__component + .runtime-status__component { padding: 18px 0; border-left: 0; }
  .runtime-status__component + .runtime-status__component { border-top: 1px solid #e5e9ef; }
  .runtime-status__overview { align-items: flex-start; }
}
</style>
