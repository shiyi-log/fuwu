<script setup lang="ts">
import type { InstallationJob } from '#/api/installations';

import { ref, toRef, watch } from 'vue';

import { Alert, Button, Card, Progress, Table, Tag } from 'ant-design-vue';

import { getInstallationsApi } from '#/api';

import { secure } from './deployment-options';
import InstallationDialog from './InstallationDialog.vue';
import { useJobHistory } from './use-deployment-jobs';

const props = defineProps<{ project: string; initialChannel: string; initialVersion: string }>();
const emit = defineEmits<{ installed: []; submitting: [request: Promise<InstallationJob>] }>();
const open = ref(false);
const { active, failed, jobs, loading, refresh, track } = useJobHistory(toRef(props, 'project'), getInstallationsApi);
defineExpose({ active, failed, refresh });
const columns = [
  { title: '服务器 / 区域', key: 'server', width: 210 },
  { title: '渠道 / 版本 / 制品', key: 'release', width: 205 },
  { title: '安装进度', key: 'progress', width: 140 },
  { title: '安装结果', key: 'result' },
  { title: '最近更新', key: 'time', width: 180 },
];
const statuses = {
  queued: { label: '等待安装', color: 'default', progress: 'normal' },
  running: { label: '安装中', color: 'blue', progress: 'active' },
  succeeded: { label: '安装成功', color: 'green', progress: 'success' },
  failed: { label: '安装失败', color: 'red', progress: 'exception' },
} as const;
const statusOf = (status: InstallationJob['status']) => statuses[status];

watch(jobs, (items, previous) => {
  if (items.some((item) => item.status === 'succeeded' && previous.some((old) =>
    old.jobId === item.jobId && (old.status === 'running' || old.status === 'queued'),
  ))) emit('installed');
});

function submitted(job: InstallationJob) {
  if (job.status === 'succeeded') emit('installed');
  open.value = false;
  track(job);
}
</script>

<template>
  <Card title="项目安装">
    <div class="fw-toolbar">
      <p class="fw-muted mb-0 max-w-3xl text-sm">
        先选择 AWS 账号、区域和已发布制品。每台服务器只安装一份同一项目。优先复用区域内尚未安装此项目的可用服务器，确认计费后才会新建。
      </p>
      <div class="flex flex-wrap gap-2">
        <Button :loading="loading" @click="refresh">刷新安装记录</Button>
        <Button type="primary" :disabled="!secure || loading || failed" @click="open = true">一键安装</Button>
      </div>
    </div>
    <Alert v-if="!secure" class="mt-3" show-icon type="warning" message="一键安装需要 HTTPS 或本机直连。" />
    <Alert v-if="failed" class="mt-3" show-icon type="warning"
      message="无法读取安装记录，已暂停轮询。后台可能仍在执行，请刷新安装记录核对，避免重复创建。" />
    <Table v-if="jobs.length" class="mt-3" row-key="jobId" size="small"
      :columns="columns" :data-source="jobs" :scroll="{ x: 990 }"
      :pagination="{ pageSize: 5, hideOnSinglePage: true }">
      <template #bodyCell="{ column, record }">
        <template v-if="column.key === 'server'">
          <div class="break-all font-medium">{{ record.serverName }}</div>
          <Tag :color="record.action === 'reuse' ? 'green' : 'gold'">{{ record.action === 'reuse' ? '复用' : '新建' }}</Tag>
          <span class="text-xs fw-muted">{{ record.region }}</span>
        </template>
        <template v-else-if="column.key === 'release'">
          <span>{{ record.channel }} · {{ record.version }}</span>
          <div class="break-all text-xs fw-muted">{{ record.artifact }}</div>
        </template>
        <template v-else-if="column.key === 'progress'">
          <Tag :color="statusOf(record.status).color">{{ statusOf(record.status).label }}</Tag>
          <Progress :percent="record.progress" size="small" :status="statusOf(record.status).progress" />
        </template>
        <template v-else-if="column.key === 'result'">
          <div class="break-all">{{ record.message }}</div>
          <div v-if="record.status === 'succeeded' && record.accessUrl" class="break-all text-xs">
            服务地址（目标机） {{ record.accessUrl }}
          </div>
          <div v-if="record.status === 'failed'" class="mt-1 text-xs text-red-500">
            {{ record.errorCode }}
            <span v-if="record.action === 'create'">请核实 AWS 实例及计费状态后再重试。</span>
          </div>
        </template>
        <template v-else-if="column.key === 'time'">
          <div class="text-xs">{{ new Date(record.updatedAt).toLocaleString('zh-CN', { hour12: false }) }}</div>
          <span :title="record.jobId" class="font-mono text-xs fw-muted">任务 {{ record.jobId.slice(0, 8) }}…</span>
        </template>
      </template>
    </Table>
    <Alert v-else-if="!loading && !failed" class="mt-3" type="info" show-icon
      message="当前项目暂无安装记录。点击「一键安装」后会先生成计划，确认复用或月费后才会提交安装。" />
    <InstallationDialog
      v-if="open"
      :project="project"
      :initial-channel="initialChannel"
      :initial-version="initialVersion"
      @close="open = false"
      @submitting="emit('submitting', $event)"
      @submitted="submitted"
      @uncertain="refresh"
    />
  </Card>
</template>
