<script setup lang="ts">
import type { OperationLog } from '#/api/platform';
import type { ReleaseStorageStatus } from '#/api/release';

import { computed, shallowRef, watch } from 'vue';
import { useRoute } from 'vue-router';

import { useAccess } from '@vben/access';

import { Alert, Button, Card, Select, Space, Table, Tag } from 'ant-design-vue';

import { getReleaseStorageStatusApi, listLogsApi } from '#/api';
import ProjectPage from '#/views/projects/ProjectPage.vue';
import ReleaseJobs from '#/views/release-management/ReleaseJobs.vue';

const route = useRoute();
const { hasAccessByCodes } = useAccess();
const project = computed(() => String(route.meta.projectId || ''));
const canView = computed(() => hasAccessByCodes(['logs.read']));
const canReadRelease = computed(() => canView.value && hasAccessByCodes(['release.storage.read']));
const channel = shallowRef('stable');
const category = shallowRef<string>();
const level = shallowRef<string>();
const reload = shallowRef(0);
const loading = shallowRef(false);
const failed = shallowRef(false);
const records = shallowRef<OperationLog[]>([]);
const tasksLoading = shallowRef(false);
const tasksFailed = shallowRef(false);
const jobs = shallowRef<ReleaseStorageStatus['jobs']>();
const categories = [
  { value: 'auth', label: '认证' },
  { value: 'account', label: '账号' },
  { value: 'project', label: '项目' },
  { value: 'release', label: '发行' },
  { value: 'settings', label: '设置' },
  { value: 'system', label: '系统' },
];
const levels = [
  { value: 'info', label: '信息' },
  { value: 'warning', label: '警告' },
  { value: 'error', label: '错误' },
];
const columns = [
  { title: '时间', dataIndex: 'created_at', key: 'created_at', width: 190 },
  { title: '级别', key: 'level', width: 100 },
  { title: '类别', dataIndex: 'category', key: 'category' },
  { title: '操作', dataIndex: 'action', key: 'action' },
  { title: '执行人', dataIndex: 'actor', key: 'actor' },
  { title: 'HTTP', dataIndex: 'status_code', key: 'status_code', width: 75 },
  { title: '耗时 (ms)', dataIndex: 'duration_ms', key: 'duration_ms', width: 100 },
  { title: '请求标识', dataIndex: 'request_id', key: 'request_id' },
  { title: '方法', dataIndex: 'method', key: 'method', width: 95 },
  { title: '路由', dataIndex: 'route', key: 'route' },
];

// 日志筛选只更新日志列表，发行任务另行授权和加载。
watch([project, channel, category, level, canView, reload], async ([id, selected, kind, severity, allowed], _, onCleanup) => {
  let current = true;
  onCleanup(() => { current = false; });
  records.value = [];
  loading.value = false;
  failed.value = false;
  if (!id || !allowed) return;
  loading.value = true;
  try {
    const items = await listLogsApi({ project: id, channel: selected, category: kind, level: severity, limit: 50 });
    if (current) records.value = items;
  } catch {
    if (current) failed.value = true;
  } finally {
    if (current) loading.value = false;
  }
}, { immediate: true });

watch([project, channel, canReadRelease, reload], async ([id, selected, allowed], _, onCleanup) => {
  let current = true;
  onCleanup(() => { current = false; });
  jobs.value = undefined;
  tasksLoading.value = false;
  tasksFailed.value = false;
  if (!id || !allowed) return;
  tasksLoading.value = true;
  try {
    const result = await getReleaseStorageStatusApi(id, selected);
    if (current) jobs.value = result.jobs;
  } catch {
    if (current) tasksFailed.value = true;
  } finally {
    if (current) tasksLoading.value = false;
  }
}, { immediate: true });
</script>

<template>
  <ProjectPage title="任务与日志" description="按渠道追踪最近的发行任务和操作记录。">
    <Alert v-if="!canView" show-icon type="warning" message="当前账号没有查看项目日志的权限。" />
    <div v-else class="fw-stack">
      <div class="fw-toolbar">
        <Space wrap>
          <span>发行渠道</span>
          <Select
            v-model:value="channel"
            aria-label="发行渠道"
            style="width: 130px"
            :options="[{ value: 'stable', label: 'stable' }, { value: 'beta', label: 'beta' }]"
          />
        </Space>
        <Button :loading="loading || tasksLoading" @click="reload++">刷新</Button>
      </div>
      <Card v-if="canReadRelease" title="最近的发行任务" :loading="tasksLoading">
        <Alert v-if="tasksFailed" show-icon type="error" message="发行任务读取失败，请刷新重试。" />
        <ReleaseJobs v-else-if="!tasksLoading" :jobs="jobs" />
      </Card>
      <Card title="运营日志">
        <div class="fw-toolbar mb-4">
          <Space wrap>
            <Select v-model:value="category" aria-label="日志类别" allow-clear placeholder="全部类别" style="width: 130px" :options="categories" />
            <Select v-model:value="level" aria-label="日志级别" allow-clear placeholder="全部级别" style="width: 130px" :options="levels" />
          </Space>
          <span class="fw-muted text-sm">最多显示最近 50 条匹配记录</span>
        </div>
        <Alert v-if="failed" show-icon type="error" message="运营日志读取失败，请刷新重试。" />
        <div v-else-if="!loading && !records.length" class="fw-muted py-8 text-center" role="status">当前筛选条件没有运营日志。</div>
        <Table v-else :columns="columns" :data-source="records" :loading="loading" row-key="id" :scroll="{ x: 1400 }" :pagination="{ pageSize: 20 }" size="small">
          <template #bodyCell="{ column, record }">
            <Tag v-if="column.key === 'level'" :color="record.level === 'error' ? 'red' : record.level === 'warning' ? 'orange' : 'blue'">
              {{ record.level }}
            </Tag>
          </template>
        </Table>
      </Card>
    </div>
  </ProjectPage>
</template>
