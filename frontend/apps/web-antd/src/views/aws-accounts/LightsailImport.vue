<script setup lang="ts">
import type {
  AwsAccount,
  LightsailDeploymentProfile,
  LightsailImportRequest,
  LightsailInstance,
} from '#/api/aws-accounts';
import type { ProjectRecord } from '#/api/platform';

import { computed, onScopeDispose, ref, shallowRef, watch } from 'vue';
import { useRouter } from 'vue-router';

import { Alert, Button, Form, message, Modal, Select } from 'ant-design-vue';

import { getDeploymentProfilesApi, importLightsailTargetApi, listProjectsApi } from '#/api';
import { awsErrorText } from '#/api/aws-errors';

const props = defineProps<{ account: AwsAccount; instance: LightsailInstance; region: string }>();
const emit = defineEmits<{ close: []; imported: [] }>();
const router = useRouter();
const managed = props.instance.managed === true;
const projects = shallowRef<ProjectRecord[]>([]);
const profiles = shallowRef<LightsailDeploymentProfile[]>([]);
const project = ref(managed ? props.instance.project : undefined);
const channel = ref<LightsailImportRequest['channel']>(managed && props.instance.channel ? props.instance.channel : 'stable');
const profileId = ref<string | undefined>(managed ? 'managed' : undefined);
const loadingProjects = ref(false);
const loadingProfiles = ref(false);
const submitting = ref(false);
const reload = ref(0);
const error = ref('');
const ready = computed(() => {
  if (submitting.value || loadingProjects.value || loadingProfiles.value) return false;
  if (managed) return !!(props.instance.loginReady && props.instance.project && props.instance.channel);
  return projects.value.some((item) => item.id === project.value) &&
    profiles.value.some((item) => item.id === profileId.value);
});
const projectOptions = computed(() => projects.value.map((item) => ({
  label: item.name === item.id ? item.id : `${item.name} · ${item.id}`,
  value: item.id,
})));
const profileOptions = computed(() => profiles.value.map((item) => ({
  label: item.name === item.id ? item.id : `${item.name} · ${item.id}`,
  value: item.id,
})));

let disposed = false;
onScopeDispose(() => { disposed = true; });

async function loadProjects() {
  loadingProjects.value = true;
  error.value = '';
  try {
    const result = await listProjectsApi();
    if (disposed) return;
    projects.value = result.filter((item) => item.active);
    if (projects.value.length === 1) project.value = projects.value[0]?.id;
  } catch {
    error.value = '项目读取失败，请刷新项目重试。';
  } finally {
    loadingProjects.value = false;
  }
}
if (!managed) void loadProjects();

watch([project, channel, reload], async ([id, selected], _, onCleanup) => {
  // 配置只适用于查询时的项目和渠道，切换时立即清空旧选择。
  let current = true;
  onCleanup(() => { current = false; });
  profiles.value = [];
  profileId.value = undefined;
  error.value = '';
  if (!id) return;
  loadingProfiles.value = true;
  try {
    const result = await getDeploymentProfilesApi(id, selected);
    if (!current) return;
    profiles.value = result;
    if (result.length === 1) profileId.value = result[0]?.id;
  } catch (cause) {
    if (current) error.value = awsErrorText(cause, '读取 SSH 配置失败，请刷新配置重试。');
  } finally {
    if (current) loadingProfiles.value = false;
  }
}, { flush: 'sync' });

async function submit() {
  const { instanceRef } = props.instance;
  if (!ready.value || !project.value || !profileId.value || !instanceRef) return;
  submitting.value = true;
  error.value = '';
  try {
    const { created, target } = await importLightsailTargetApi({
      project: project.value,
      channel: channel.value,
      accountKey: props.account.id,
      region: props.region,
      instanceRef,
      profileId: profileId.value,
    });
    if (disposed) return;
    message.success(created ? '已导入部署目标，请选择发行版本。' : '已复用现有部署目标，请选择发行版本。');
    emit('imported');
    void router.push({
      name: 'Deployments',
      query: { project: target.project, channel: target.channel, targetId: target.id },
    });
  } catch (cause) {
    error.value = awsErrorText(cause, '无法确认导入结果，请重新导入或查看已有部署目标。');
  } finally {
    submitting.value = false;
  }
}
</script>

<template>
  <Modal
    open
    title="导入部署目标"
    ok-text="导入并选择版本"
    cancel-text="取消"
    :ok-button-props="{ disabled: !ready }"
    :confirm-loading="submitting"
    :cancel-button-props="{ disabled: submitting }"
    :closable="!submitting"
    :mask-closable="false"
    @cancel="!submitting && emit('close')"
    @ok="submit"
  >
    <div class="mb-4 rounded-md bg-muted px-4 py-3">
      <div class="break-all font-medium">{{ instance.name }} · {{ instance.publicIpAddress }}</div>
      <div class="mt-1 break-all text-sm text-gray-500">{{ account.name }} · {{ account.accountId }} · {{ region }}</div>
    </div>
    <div v-if="managed" class="mb-3 break-all">
      <div class="mb-1 font-medium">项目 {{ project }} · 发行渠道 {{ channel }}</div>
      已绑定创建时的项目、渠道和专属 SSH 凭证。
    </div>
    <Form v-else layout="vertical" :disabled="submitting">
      <div class="grid gap-x-3 sm:grid-cols-2">
        <Form.Item required label="项目">
          <Select
            v-model:value="project" aria-label="项目" show-search option-filter-prop="label"
            placeholder="选择启用的项目" :options="projectOptions" :loading="loadingProjects"
            :disabled="loadingProjects || !projects.length || submitting"
          />
        </Form.Item>
        <Form.Item required label="发行渠道">
          <Select
            v-model:value="channel" aria-label="发行渠道"
            :options="[{ label: '稳定版 · stable', value: 'stable' }, { label: '测试版 · beta', value: 'beta' }]"
          />
        </Form.Item>
      </div>
      <template v-if="!loadingProjects && !projects.length">
        <Alert v-if="!error" type="warning" show-icon message="当前账号没有可部署的启用项目。" />
        <Button class="mt-2" @click="loadProjects">刷新项目</Button>
      </template>
      <Form.Item v-else required label="SSH 配置">
        <div class="flex gap-2">
          <Select
            v-model:value="profileId" class="min-w-0 grow" aria-label="SSH 配置"
            :options="profileOptions" :loading="loadingProfiles" show-search option-filter-prop="label"
            :disabled="!profiles.length || loadingProfiles || submitting"
            :placeholder="project ? '选择服务端预置的 SSH 配置' : '请先选择项目'"
          />
          <Button :disabled="!project || submitting" :loading="loadingProfiles" @click="reload++">刷新配置</Button>
        </div>
      </Form.Item>
    </Form>
    <Alert v-if="error" type="error" show-icon :message="error" />
    <Alert
      v-else-if="!managed && project && !loadingProfiles && !profiles.length"
      type="warning" show-icon
      message="当前项目和渠道没有可用的 SSH 配置。请联系管理员在 Fuwu 服务端配置后刷新。"
    />
    <p class="mb-0 mt-3 text-sm text-gray-500">
      导入时验证 SSH 登录并登记目标。下一步选择版本和制品，确认后才会部署。
      <a v-if="!managed" href="https://github.com/shiyi-log/fuwu/blob/main/docs/SSH_DEPLOYMENT.md"
        target="_blank" rel="noopener noreferrer">SSH 配置指南</a>
    </p>
  </Modal>
</template>
