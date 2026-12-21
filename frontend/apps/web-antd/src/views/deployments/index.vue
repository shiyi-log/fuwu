<script setup lang="ts">
import type { ProjectRecord } from '#/api/platform';

import { computed, shallowRef, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { useAccess } from '@vben/access';
import { Page } from '@vben/common-ui';
import { useUserStore } from '@vben/stores';

import { Alert, Button, Card, Select, Spin } from 'ant-design-vue';

import { listProjectsApi } from '#/api';

import DeploymentForm from './DeploymentForm.vue';
import DeploymentHistory from './DeploymentHistory.vue';
import DeploymentRecords from './DeploymentRecords.vue';
import InstallationPanel from './InstallationPanel.vue';
import { useDeploymentJobs } from './use-deployment-jobs';

const route = useRoute();
const router = useRouter();
const user = useUserStore();
const { hasAccessByCodes } = useAccess();
const canManageAws = computed(() => hasAccessByCodes(['aws.accounts.manage']));
const account = computed(() =>
  hasAccessByCodes(['release.storage.read']) && hasAccessByCodes(['release.storage.deploy'])
    ? user.userInfo?.userId
    : undefined,
);
const projects = shallowRef<ProjectRecord[]>([]);
const loading = shallowRef(false);
const failed = shallowRef(false);
const reload = shallowRef(0);
const lastProject = shallowRef('');
const requestedProject = computed(() => route.query.project);
const project = computed(() => {
  if (!account.value) return '';
  const id = requestedProject.value || lastProject.value;
  if (projects.value.some((item) => item.id === id)) return String(id);
  return requestedProject.value ? '' : projects.value[0]?.id || '';
});
const projectOptions = computed(() => projects.value.map((item) => ({
  label: item.name === item.id ? item.name : `${item.name} · ${item.id}`,
  value: item.id,
})));
const history = useDeploymentJobs(project);
const targetRevision = shallowRef(0);
function installed() {
  targetRevision.value++;
  void history.refresh();
}
const projectKey = computed(() => `fuwu-deploy-project:${account.value}`);
const preselectedVersion = computed(() =>
  typeof route.query.version === 'string' ? route.query.version : '',
);
const preselectedTarget = computed(() => {
  const { channel, targetId } = route.query;
  return requestedProject.value === project.value &&
    (channel === 'stable' || channel === 'beta') && typeof targetId === 'string'
    ? targetId
    : '';
});

watch([account, reload], async ([id], [previousId], onCleanup) => {
  if (id !== previousId) projects.value = [];
  failed.value = false;
  if (!id) return;
  let current = true;
  onCleanup(() => { current = false; });
  loading.value = true;
  try {
    lastProject.value = sessionStorage.getItem(projectKey.value) || '';
  } catch {
    lastProject.value = '';
  }
  try {
    const result = await listProjectsApi();
    if (current) projects.value = result.filter((item) => item.active);
  } catch {
    if (current) {
      projects.value = [];
      failed.value = true;
    }
  } finally {
    if (current) loading.value = false;
  }
}, { immediate: true, flush: 'sync' });

watch(project, (value) => {
  if (!value) return;
  try {
    sessionStorage.setItem(projectKey.value, value);
  } catch {
    // 浏览器禁用存储时，仍可从当前地址恢复指定项目。
  }
});

function selectProject(id: unknown) {
  if (typeof id === 'string' && id !== project.value) {
    void router.replace({ name: 'Deployments', query: { project: id } });
  }
}
</script>

<template>
  <Page title="服务器部署" description="将已发布的制品通过 SSH 部署到 AWS Lightsail 或其他服务器。">
    <Alert v-if="!account" show-icon type="warning" message="需要同时拥有发行读取和服务器部署权限。" />
    <Spin v-else :spinning="loading">
      <div class="flex flex-col gap-4">
        <DeploymentRecords :key="account" :projects="projects" :current-project="project" />
        <Card>
          <div class="flex flex-wrap items-center gap-3">
            <span class="font-medium">项目</span>
            <Select
              aria-label="项目"
              class="w-full sm:w-80"
              show-search
              option-filter-prop="label"
              placeholder="选择项目"
              :value="project || undefined"
              :options="projectOptions"
              @update:value="selectProject"
            />
            <Button :loading="loading" @click="reload++">刷新项目</Button>
            <Button
              v-if="canManageAws"
              class="sm:ml-auto"
              title="在 AWS 账号中选择区域和 Lightsail 实例"
              @click="router.push({ name: 'AwsAccounts' })"
            >从 Lightsail 导入目标</Button>
            <Button
              v-if="canManageAws"
              type="primary"
              title="在 AWS 账号中创建 Lightsail 服务器"
              @click="router.push({ name: 'AwsAccounts' })"
            >创建服务器</Button>
          </div>
          <Alert v-if="failed" class="mt-4" type="error" show-icon message="项目读取失败，请刷新项目重试。" />
          <Alert v-else-if="!loading && !project" class="mt-4" type="warning" show-icon
            :message="projects.length ? '指定项目不可用，请选择其他项目。' : '当前账号没有可部署的启用项目。'" />
          <Alert v-else-if="!loading && 'targetId' in route.query && !preselectedTarget"
            class="mt-4" type="warning" show-icon message="部署链接缺少有效的项目、渠道或目标，请重新选择。" />
        </Card>
        <template v-if="project">
          <InstallationPanel
            v-if="canManageAws"
            :key="JSON.stringify([account, project, route.query.channel, preselectedVersion])"
            :project="project"
            :initial-channel="route.query.channel === 'beta' ? 'beta' : 'stable'"
            :initial-version="preselectedVersion"
            @installed="installed"
          />
          <DeploymentForm
            :target-revision="targetRevision"
            :key="JSON.stringify([account, project, route.query.channel, preselectedVersion, preselectedTarget])"
            :project="project"
            :initial-channel="route.query.channel === 'beta' ? 'beta' : 'stable'"
            :initial-version="preselectedVersion"
            :initial-target-id="preselectedTarget"
            :can-manage-aws="canManageAws"
            :active-targets="history.activeTargets.value"
            :history-ready="!loading && !history.failed.value && !history.loading.value"
            @submitted="history.track"
            @uncertain="history.refresh"
          />
          <DeploymentHistory
            :jobs="history.jobs.value"
            :loading="history.loading.value"
            :failed="history.failed.value"
            @refresh="history.refresh"
          />
        </template>
      </div>
    </Spin>
  </Page>
</template>
