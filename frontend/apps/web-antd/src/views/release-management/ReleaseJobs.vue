<script setup lang="ts">
import type { ReleaseStorageStatus } from '#/api/release';

import { computed } from 'vue';

import { Progress, Tag } from 'ant-design-vue';

const props = defineProps<{ jobs?: ReleaseStorageStatus['jobs'] }>();
const states: Record<string, string> = {
  failed: '失败',
  published: '已发布',
  queued: '排队中',
  rolled_back: '已回滚',
  running: '执行中',
  validated: '校验通过',
};
const summaries = computed(() =>
  ([['validation', '校验'], ['publish', '发布'], ['rollback', '回滚']] as const).map(([key, title]) => {
    const job = props.jobs?.[key];
    const state = job?.status || 'idle';
    const date = job?.updatedAt ? new Date(job.updatedAt) : undefined;
    return {
      title,
      job: state === 'idle' ? undefined : job,
      label: state === 'idle' ? '尚无任务' : states[state] || state,
      color: state === 'failed' ? 'red' : ['validated', 'published', 'rolled_back'].includes(state) ? 'green' : state === 'idle' ? 'default' : 'blue',
      time: date && Number.isFinite(date.valueOf()) ? date.toLocaleString('zh-CN', { hour12: false }) : job?.updatedAt,
    };
  }),
);
</script>

<template>
  <div class="job-list" aria-label="最近的发行任务">
    <section v-for="item in summaries" :key="item.title" class="min-w-0">
      <div class="flex flex-wrap items-center gap-2">
        <strong>{{ item.title }}任务</strong>
        <Tag :color="item.color" :title="item.job?.status">{{ item.label }}</Tag>
      </div>
      <template v-if="item.job">
        <Progress
          v-if="Number.isFinite(item.job.progress)"
          :percent="Math.max(0, Math.min(100, item.job.progress))"
          :status="item.job.status === 'failed' ? 'exception' : 'normal'"
          size="small"
          class="mt-2"
        />
        <div class="fw-muted mt-2 text-xs">更新于 {{ item.time || '—' }}</div>
        <div class="fw-muted mt-1 break-all text-xs">请求标识 {{ item.job.requestId || '—' }}</div>
      </template>
    </section>
  </div>
</template>

<style scoped>
.job-list {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 220px), 1fr));
  gap: 16px 24px;
}
</style>
