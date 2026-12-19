<script setup lang="ts">
import type { ProjectRecord } from '#/api/platform';
import type { DeploymentRecord } from '#/api/deployments';

import { computed, onMounted, shallowRef, watch } from 'vue';

import { Alert, Button, Card, Input, Select, Table, Tag } from 'ant-design-vue';

import { getDeploymentRecordsApi } from '#/api';

const props = defineProps<{ projects: ProjectRecord[] }>();

const records = shallowRef<DeploymentRecord[]>([]);
const loading = shallowRef(false);
const failed = shallowRef(false);
const project = shallowRef<string>();
const dateFrom = shallowRef('');
const dateTo = shallowRef('');
let requestSerial = 0;

const projectOptions = computed(() => props.projects.map((item) => ({
  label: item.name === item.id ? item.name : `${item.name} · ${item.id}`,
  value: item.id,
})));

const columns = [
  { title: '部署日期', key: 'date', width: 112 },
  { title: '项目', key: 'project', width: 150 },
  { title: '测试版', key: 'version', width: 110 },
  { title: '目标服务器', key: 'target', width: 190 },
  { title: '制品', key: 'artifact', width: 220 },
  { title: '更新时间', key: 'updatedAt', width: 190 },
  { title: '任务', key: 'job', width: 120 },
];

function formatDateTime(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? '—' : date.toLocaleString('zh-CN', { hour12: false });
}

async function refresh() {
  const serial = ++requestSerial;
  loading.value = true;
  failed.value = false;
  try {
    const result = await getDeploymentRecordsApi({
      project: project.value || undefined,
      dateFrom: dateFrom.value || undefined,
      dateTo: dateTo.value || undefined,
      status: 'succeeded',
    });
    if (serial === requestSerial) records.value = result;
  } catch {
    if (serial === requestSerial) {
      records.value = [];
      failed.value = true;
    }
  } finally {
    if (serial === requestSerial) loading.value = false;
  }
}

watch([project, dateFrom, dateTo], () => { void refresh(); });
onMounted(() => { void refresh(); });
</script>

<template>
  <Card title="每日测试版部署">
    <template #extra>
      <Button :loading="loading" @click="refresh">刷新记录</Button>
    </template>
    <div class="mb-4 flex flex-wrap items-center gap-3">
      <span class="text-sm text-gray-500">按服务端 UTC 日期记录已成功部署到的服务器</span>
      <Select
        v-model:value="project"
        allow-clear
        class="w-full sm:w-56"
        placeholder="全部项目"
        :options="projectOptions"
      />
      <Input v-model:value="dateFrom" type="date" class="w-40" aria-label="开始日期" />
      <Input v-model:value="dateTo" type="date" class="w-40" aria-label="结束日期" />
    </div>
    <Alert
      v-if="failed"
      class="mb-3"
      type="warning"
      show-icon
      message="每日测试版部署记录加载失败，请刷新重试。"
    />
    <div v-else-if="!records.length && !loading" class="py-8 text-center text-gray-500">
      暂无符合条件的测试版部署记录
    </div>
    <Table
      v-else
      :columns="columns"
      :data-source="records"
      :loading="loading"
      :pagination="{ pageSize: 15, hideOnSinglePage: true }"
      :scroll="{ x: 1100 }"
      row-key="jobId"
      size="small"
    >
      <template #bodyCell="{ column, record }">
        <template v-if="column.key === 'date'">
          <span class="font-medium">{{ record.deploymentDate }}</span>
          <Tag color="gold" class="ml-1">beta</Tag>
        </template>
        <template v-else-if="column.key === 'project'">
          <div class="font-medium">{{ record.project }}</div>
        </template>
        <template v-else-if="column.key === 'version'">
          <span class="font-mono">{{ record.version }}</span>
        </template>
        <template v-else-if="column.key === 'target'">
          <div class="break-all font-medium">{{ record.targetName }}</div>
          <div class="break-all font-mono text-xs text-gray-500">{{ record.targetId }}</div>
        </template>
        <template v-else-if="column.key === 'artifact'">
          <div class="break-all">{{ record.artifact }}</div>
          <span :title="record.sha256" class="font-mono text-xs text-gray-500">
            SHA256 {{ record.sha256.slice(0, 12) }}…
          </span>
        </template>
        <template v-else-if="column.key === 'updatedAt'">
          {{ formatDateTime(record.updatedAt) }}
        </template>
        <template v-else-if="column.key === 'job'">
          <span :title="record.jobId" class="font-mono text-xs">{{ record.jobId.slice(0, 8) }}…</span>
        </template>
      </template>
    </Table>
  </Card>
</template>
