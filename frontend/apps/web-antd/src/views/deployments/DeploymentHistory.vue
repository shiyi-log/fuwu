<script setup lang="ts">
import type { DeploymentJob } from '#/api/deployments';

import { Alert, Button, Card, Progress, Table, Tag } from 'ant-design-vue';

defineProps<{ jobs: DeploymentJob[]; loading: boolean; failed: boolean }>();
const emit = defineEmits<{ refresh: [] }>();

const columns = [
  { title: '目标服务器', key: 'target', width: 155 },
  { title: '渠道 / 版本', key: 'release', width: 112 },
  { title: '制品', key: 'artifact', width: 200 },
  { title: '任务进度', key: 'progress', width: 145 },
  { title: '部署结果', key: 'result' },
  { title: '提交人', key: 'actor', width: 132 },
  { title: '时间', key: 'time', width: 210 },
];

const statuses = {
  queued: { label: '排队中', color: 'default', progress: 'normal' },
  running: { label: '部署中', color: 'blue', progress: 'active' },
  succeeded: { label: '部署成功', color: 'green', progress: 'success' },
  failed: { label: '部署失败', color: 'red', progress: 'exception' },
} as const;
const statusOf = (status: DeploymentJob['status']) => statuses[status];

function formatDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? '—' : date.toLocaleString('zh-CN', { hour12: false });
}
</script>

<template>
  <Card title="部署记录">
    <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
      <span class="text-sm text-gray-500">当前项目所有渠道最近 50 条记录</span>
      <Button :loading="loading" @click="emit('refresh')">刷新记录</Button>
    </div>
    <Alert
      v-if="failed"
      class="mb-3"
      type="warning"
      message="部署记录加载失败，已暂停轮询。后台任务可能仍在执行，请刷新记录确认结果。"
      show-icon
    />
    <div v-if="!jobs.length && !loading && !failed" class="py-8 text-center text-gray-500">
      暂无部署记录
    </div>
    <Table
      v-else-if="jobs.length || loading"
      :columns="columns"
      :data-source="jobs"
      :loading="loading"
      :pagination="{ pageSize: 10, hideOnSinglePage: true }"
      :scroll="{ x: 1160 }"
      row-key="jobId"
      size="small"
    >
      <template #bodyCell="{ column, record }">
        <template v-if="column.key === 'target'">
          <div class="break-all font-medium">{{ record.targetName }}</div>
          <div class="break-all font-mono text-xs text-gray-500">{{ record.targetId }}</div>
        </template>
        <template v-else-if="column.key === 'release'">
          <Tag :color="record.channel === 'stable' ? 'blue' : 'gold'">{{ record.channel }}</Tag>
          <div class="mt-1 break-all font-medium">{{ record.version }}</div>
        </template>
        <template v-else-if="column.key === 'artifact'">
          <div class="break-all">{{ record.artifact }}</div>
          <span :title="record.sha256" class="font-mono text-xs text-gray-500">
            SHA256 {{ record.sha256?.slice(0, 12) }}…
          </span>
        </template>
        <template v-else-if="column.key === 'progress'">
          <Tag :color="statusOf(record.status).color">{{ statusOf(record.status).label }}</Tag>
          <Progress :percent="record.progress" size="small" :status="statusOf(record.status).progress" />
          <span :title="record.jobId" class="font-mono text-xs text-gray-500">
            任务 {{ record.jobId.slice(0, 8) }}…
          </span>
        </template>
        <template v-else-if="column.key === 'result'">
          <div class="break-all">{{ record.message }}</div>
          <div v-if="record.errorCode" class="break-all font-mono text-xs text-red-500">
            {{ record.errorCode }}
          </div>
          <div v-if="record.status === 'failed'" class="mt-1 text-xs text-gray-500">
            请先核实目标服务器上的版本和服务状态，再决定是否重试。
          </div>
        </template>
        <div v-else-if="column.key === 'actor'" :title="record.actor" class="max-w-28 truncate text-xs">
          {{ record.actor }}
        </div>
        <template v-else-if="column.key === 'time'">
          <div class="text-xs">提交 {{ formatDate(record.createdAt) }}</div>
          <div class="mt-1 text-xs text-gray-500">更新 {{ formatDate(record.updatedAt) }}</div>
        </template>
      </template>
    </Table>
  </Card>
</template>
