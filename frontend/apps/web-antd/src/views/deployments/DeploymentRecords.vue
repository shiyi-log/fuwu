<script setup lang="ts">
import type { ProjectRecord } from '#/api/platform';
import type { DeploymentRecord } from '#/api/deployments';

import { computed, onMounted, shallowRef, watch } from 'vue';

import { Alert, Button, Card, Input, Select, Table, Tag } from 'ant-design-vue';

import { getDeploymentRecordsApi } from '#/api';

import { secure } from './deployment-options';
import ManualDeployment from './ManualDeployment.vue';

const props = defineProps<{ currentProject?: string; projects: ProjectRecord[] }>();

const records = shallowRef<DeploymentRecord[]>([]);
const loading = shallowRef(false);
const failed = shallowRef(false);
const project = shallowRef<string>();
const channel = shallowRef<'beta' | 'stable'>('beta');
const notice = shallowRef('');
const dateFrom = shallowRef('');
const dateTo = shallowRef('');
let requestSerial = 0;

const projectOptions = computed(() => props.projects.map((item) => ({
  label: item.name === item.id ? item.name : `${item.name} · ${item.id}`,
  value: item.id,
})));

const projectNames = computed(() => new Map(props.projects.map((p) => [p.id, p.name])));

const columns = [
  { title: '日期（UTC）', key: 'date', width: 130 },
  { title: '项目', key: 'project', width: 150 },
  { title: '版本', key: 'version', width: 110 },
  { title: '来源', key: 'source', width: 130 },
  { title: '目标服务器', key: 'target', width: 164 },
  { title: '制品', key: 'artifact', width: 220 },
  { title: '本地部署时间', key: 'deployedAt', width: 174 },
  { title: '操作人 / 记录编号', key: 'job', width: 174 },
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
      channel: channel.value,
      includeManual: true,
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

function saved(record: DeploymentRecord) {
  const next = record.channel === 'stable' ? 'stable' : 'beta';
  const changed = project.value !== record.project || channel.value !== next || dateFrom.value || dateTo.value;
  project.value = record.project;
  channel.value = next;
  dateFrom.value = '';
  dateTo.value = '';
  notice.value = `已登记 ${record.project} ${record.version} 的手工部署。未触发部署任务。`;
  if (!changed) void refresh();
}

watch([project, channel, dateFrom, dateTo], () => { void refresh(); });
onMounted(() => { void refresh(); });
</script>

<template>
  <Card title="项目部署登记">
    <div class="fw-toolbar mb-4">
      <p class="fw-muted mb-0 max-w-3xl text-sm">此处汇总自动部署成功记录和手工登记。补登记只记录已经完成的外部部署，不会连接服务器或执行部署。</p>
      <div class="flex flex-wrap gap-2">
        <ManualDeployment :projects="projectOptions" :project="project || currentProject" :channel="channel" @saved="saved" />
        <Button :loading="loading" @click="refresh">刷新登记</Button>
      </div>
    </div>
    <Alert v-if="!secure" class="mb-4" type="warning" show-icon message="补登记需要 HTTPS 或本机直连。" />
    <Alert v-else-if="!projects.length" class="mb-4" type="info" show-icon message="补登记需要可选的启用项目，仍可查询历史记录。" />
    <Alert v-if="notice" class="mb-3" type="success" show-icon closable :message="notice" @close="notice = ''" />
    <div class="mb-4 flex flex-wrap items-center gap-3">
      <span class="text-sm fw-muted">按 UTC 日期筛选。手工记录由操作人申报，未经自动核验。</span>
      <Select
        v-model:value="project"
        aria-label="登记项目筛选"
        allow-clear
        class="w-full sm:w-56"
        placeholder="全部项目"
        :options="projectOptions"
      />
      <Select v-model:value="channel" class="w-32" aria-label="登记渠道筛选"
        :options="[{ label: '测试版', value: 'beta' }, { label: '正式版', value: 'stable' }]" />
      <Input v-model:value="dateFrom" type="date" style="max-width: 164px" aria-label="开始日期" />
      <Input v-model:value="dateTo" type="date" style="max-width: 164px" aria-label="结束日期" />
    </div>
    <Alert
      v-if="failed"
      class="mb-3"
      type="warning"
      show-icon
      message="项目部署登记加载失败，请刷新重试。"
    />
    <div v-else-if="!records.length && !loading" class="py-8 text-center fw-muted">
      暂无符合条件的部署登记
    </div>
    <Table
      v-else
      :columns="columns"
      :data-source="records"
      :loading="loading"
      :pagination="{ pageSize: 15, hideOnSinglePage: true }"
      :scroll="{ x: 1300 }"
      row-key="jobId"
      size="small"
    >
      <template #bodyCell="{ column, record }">
        <template v-if="column.key === 'date'">
          <span class="font-medium">{{ record.deploymentDate }}</span>
          <Tag :color="record.channel === 'beta' ? 'gold' : 'green'" class="ml-1">{{ record.channel }}</Tag>
        </template>
        <template v-else-if="column.key === 'project'">
          <div class="font-medium" :title="record.project">{{ projectNames.get(record.project) || record.project }}</div>
        </template>
        <template v-else-if="column.key === 'source'">
          <Tag :color="record.source === 'manual' ? 'orange' : 'blue'">
            {{ record.source === 'manual' ? '手工补登记' : '自动部署' }}
          </Tag>
        </template>
        <template v-else-if="column.key === 'version'">
          <span class="font-mono">{{ record.version }}</span>
        </template>
        <template v-else-if="column.key === 'target'">
          <div class="break-all font-medium">{{ record.targetName }}</div>
          <div v-if="record.targetId" class="break-all font-mono text-xs fw-muted">{{ record.targetId }}</div>
        </template>
        <template v-else-if="column.key === 'artifact'">
          <div class="break-all">{{ record.artifact || '未填写' }}</div>
          <span v-if="record.sha256" :title="record.sha256" class="font-mono text-xs fw-muted">
            SHA256 {{ record.sha256.slice(0, 12) }}…
          </span>
        </template>
        <template v-else-if="column.key === 'deployedAt'">
          {{ formatDateTime(record.deployedAt || record.updatedAt) }}
        </template>
        <template v-else-if="column.key === 'job'">
          <div class="truncate" :title="record.actor">{{ record.actor }}</div>
          <span :title="record.jobId" class="font-mono text-xs">{{ record.jobId.replace(/^manual-/, '').slice(0, 10) }}…</span>
        </template>
      </template>
    </Table>
  </Card>
</template>
