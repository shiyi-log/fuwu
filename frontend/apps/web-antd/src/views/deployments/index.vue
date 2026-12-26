<script setup lang="ts">
import type { InstallationJob } from '#/api/installations';
import type { ProjectRecord } from '#/api/platform';

import { computed, shallowRef, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { useAccess } from '@vben/access';
import { Page } from '@vben/common-ui';
import { useUserStore } from '@vben/stores';

import { Alert, Button, Select, Spin } from 'ant-design-vue';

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
const workflow = shallowRef<'manual' | 'installation' | 'registration'>('manual');
const installer = shallowRef<InstanceType<typeof InstallationPanel>>();

function followInstallation(request: Promise<InstallationJob>) {
  const original = installer.value;
  const owner = account.value;
  const selected = project.value;
  // 提交期间若前进、后退重建了面板，新面板可能在任务落库前已读到空列表。
  // 只在原账号和项目下重新查询，不把旧响应写入新面板，也不重发安装请求。
  function refreshIfReplaced() {
    if (owner === account.value && selected === project.value && canManageAws.value &&
      installer.value && installer.value !== original) {
      void installer.value.refresh();
    }
  }
  void request.then(refreshIfReplaced, refreshIfReplaced);
}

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

// 发行和导入链接只预选手动部署参数，切换项目则保留当前操作。
watch([account, () => route.query], ([current, query], [previous]) => {
  if (current !== previous || 'version' in query || 'targetId' in query) workflow.value = 'manual';
});

watch(canManageAws, (value) => {
  if (!value && workflow.value === 'installation') workflow.value = 'manual';
});
</script>

<template>
  <Page title="服务器部署" description="将已发布制品部署到已有目标，或查看和补登记已完成的部署。">
    <Alert v-if="!account" show-icon type="warning" message="需要同时拥有发行读取和服务器部署权限。" />
    <Spin v-else :spinning="loading">
      <div class="fw-stack">
        <div class="fw-surface deployment-bar">
          <div class="fw-toolbar">
            <div class="deployment-sections" role="group" aria-label="部署流程">
              <button type="button" :aria-pressed="workflow === 'manual'" @click="workflow = 'manual'">手动部署</button>
              <button v-if="canManageAws" type="button" :aria-pressed="workflow === 'installation'"
                @click="workflow = 'installation'">项目安装</button>
              <button type="button" :aria-pressed="workflow === 'registration'" @click="workflow = 'registration'">部署登记</button>
            </div>
            <div v-if="workflow === 'manual' && canManageAws" class="flex flex-wrap gap-2">
              <Button title="在 AWS 账号中选择区域和 Lightsail 实例"
                @click="router.push({ name: 'AwsAccounts' })">从 Lightsail 导入目标</Button>
              <Button title="在 AWS 账号中创建计费的 Lightsail 服务器"
                @click="router.push({ name: 'AwsAccounts' })">创建服务器</Button>
            </div>
          </div>
          <div v-if="workflow !== 'registration'" class="mt-3 flex flex-wrap items-center gap-3 border-t pt-3">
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
          </div>
          <div class="fw-muted flex flex-wrap gap-3 text-sm" role="status">
            <span v-if="workflow !== 'manual' && history.failed.value">部署记录读取失败，请在手动部署中刷新。</span>
            <span v-else-if="workflow !== 'manual' && history.active.value.length">进行中的部署 {{ history.active.value.length }}</span>
            <span v-if="workflow !== 'installation' && canManageAws && installer?.failed">安装记录读取失败，请在项目安装中刷新。</span>
            <span v-else-if="workflow !== 'installation' && canManageAws && installer?.active.length">进行中的安装 {{ installer.active.length }}</span>
          </div>
          <Alert v-if="failed && workflow !== 'registration'" class="mt-4" type="error" show-icon message="项目读取失败，请刷新项目重试。" />
          <Alert v-else-if="workflow !== 'registration' && !loading && !project" class="mt-4" type="warning" show-icon
            :message="projects.length ? '指定项目不可用，请选择其他项目。' : '当前账号没有可部署的启用项目。'" />
          <Alert v-else-if="workflow === 'manual' && !loading && 'targetId' in route.query && !preselectedTarget"
            class="mt-4" type="warning" show-icon message="部署链接缺少有效的项目、渠道或目标，请重新选择。" />
        </div>
        <template v-if="project">
          <div v-show="workflow === 'manual'" class="fw-stack" role="region" aria-label="手动部署与记录">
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
          </div>
          <div v-if="canManageAws" v-show="workflow === 'installation'" role="region" aria-label="项目安装与记录">
            <InstallationPanel
              ref="installer"
              :key="JSON.stringify([account, project, route.query.channel, preselectedVersion])"
              :project="project"
              :initial-channel="route.query.channel === 'beta' ? 'beta' : 'stable'"
              :initial-version="preselectedVersion"
              @installed="installed"
              @submitting="followInstallation"
            />
          </div>
        </template>
        <div v-show="workflow === 'registration'" role="region" aria-label="部署登记">
          <Alert v-if="failed" class="mb-4" type="error" show-icon message="项目读取失败。可查看登记历史，刷新项目后再补登记。" />
          <Button v-if="failed" class="mb-4" :loading="loading" @click="reload++">刷新项目</Button>
          <DeploymentRecords :key="account" :projects="projects" :current-project="project" />
        </div>
      </div>
    </Spin>
  </Page>
</template>

<style scoped>
.deployment-bar { padding: 12px 16px; }
.deployment-sections { display: flex; flex-wrap: wrap; gap: 4px; }
.deployment-sections button {
  padding: 9px 12px;
  color: hsl(var(--foreground));
  border-bottom: 2px solid transparent;
}
.deployment-sections button[aria-pressed='true'] { border-color: hsl(var(--primary)); font-weight: 600; }
.deployment-sections button:hover { background: hsl(var(--muted)); }
.deployment-sections button:focus-visible { outline: 2px solid hsl(var(--ring)); }
.deployment-bar [role='status']:not(:empty) { margin-top: 12px; }
@media (max-width: 480px) {
  .deployment-bar { padding: 8px; }
  .deployment-sections button { padding-inline: 6px; }
}
</style>
