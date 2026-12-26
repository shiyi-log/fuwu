<script setup lang="ts">
import type { AwsAccount, LightsailServerOptions } from '#/api/aws-accounts';
import type { InstallationJob, InstallationPlan, InstallationRequest, InstallationSelection } from '#/api/installations';
import type { ReleaseRecord } from '#/api/release';
import type { SafeRequestError } from '#/api/request-errors';

import { computed, onScopeDispose, ref, shallowRef, watch } from 'vue';

import { Alert, Button, Form, Modal, Select } from 'ant-design-vue';

import {
  createInstallationApi, getAwsAccountsApi, getLightsailOptionsApi, getReleaseListApi, planInstallationApi,
} from '#/api';
import { awsErrorText } from '#/api/aws-errors';

import { bundleOption, defaultBundle } from '../aws-accounts/lightsail-bundles';
import { deployableArtifacts, deploymentRequestId, publishedVersions } from './deployment-options';

const props = defineProps<{ project: string; initialChannel: string; initialVersion: string }>();
const emit = defineEmits<{
  close: [];
  submitting: [request: Promise<InstallationJob>];
  submitted: [job: InstallationJob];
  uncertain: [];
}>();
const accounts = shallowRef<AwsAccount[]>([]);
const regions = shallowRef<string[]>([]);
const accountKey = ref<string>();
const region = ref<string>();
const channel = ref(props.initialChannel);
const versions = shallowRef<ReleaseRecord[]>([]);
const version = ref<string>();
const artifact = ref<string>();
const options = shallowRef<LightsailServerOptions>();
const zone = ref<string>();
const blueprint = ref<string>();
const bundle = ref<string>();
const reload = ref(0);
const loading = ref(false);
const planning = ref(false);
const submitting = ref(false);
const error = ref('');
const plan = shallowRef<InstallationPlan>();
const pending = shallowRef<InstallationRequest>();
let disposed = false;
onScopeDispose(() => { disposed = true; });

const account = computed(() => accounts.value.find((a) => a.id === accountKey.value));
const release = computed(() => versions.value.find((r) => r.version === version.value));
const artifacts = computed(() => deployableArtifacts(release.value));
const file = computed(() => artifacts.value.find((f) => f.name === artifact.value));
const offer = computed(() => options.value?.bundles.find((b) => b.id === bundle.value));
const accountOptions = computed(() => accounts.value.map((a) => ({
  value: a.id, label: `${a.name} · ${a.accountId}`,
})));
const versionOptions = computed(() => versions.value.map((r) => ({
  value: r.version, label: r.latest ? `${r.version}（当前渠道版本）` : r.version,
})));
const bundleOptions = computed(() => options.value?.bundles.map(bundleOption));
const selection = computed<InstallationSelection | undefined>(() => {
  if (!account.value || !region.value || !regions.value.includes(region.value) || !release.value || !file.value) return;
  return {
    accountKey: account.value.id, region: region.value, project: props.project, channel: channel.value,
    version: release.value.version, artifact: file.value.name,
  };
});
const machine = computed(() => {
  if (zone.value && options.value?.zones.includes(zone.value) &&
    blueprint.value && options.value.blueprints.some((b) => b.id === blueprint.value) && offer.value) {
    return { zone: zone.value, blueprint: blueprint.value, bundle: offer.value.id, price: offer.value.price };
  }
});
const busy = computed(() => loading.value || planning.value || submitting.value);
const ready = computed(() => !busy.value && !!selection.value && (plan.value?.action !== 'create' || !!machine.value));
const okText = computed(() => {
  if (pending.value) return '按原请求重试';
  if (!plan.value) return '查看安装计划';
  return plan.value.action === 'reuse' ? '确认复用并安装' : '确认创建、计费并安装';
});

function selectAccount(id: unknown) {
  accountKey.value = typeof id === 'string' ? id : undefined;
  const preferred = account.value?.region;
  region.value = preferred && regions.value.includes(preferred) ? preferred : undefined;
}

watch([channel, reload], async ([selected], previous, onCleanup) => {
  let current = true;
  onCleanup(() => { current = false; });
  loading.value = true;
  error.value = '';
  versions.value = [];
  version.value = undefined;
  try {
    const [inventory, releases] = await Promise.all([
      getAwsAccountsApi(), getReleaseListApi(props.project, selected, false),
    ]);
    if (!current) return;
    accounts.value = inventory.items;
    regions.value = inventory.regions;
    if (!account.value) selectAccount(accounts.value.length === 1 ? accounts.value[0]?.id : undefined);
    versions.value = publishedVersions(releases, props.project, selected);
    if (!previous.length && props.initialVersion) {
      version.value = props.initialVersion;
      if (!release.value) {
        version.value = undefined;
        error.value = '指定版本未发布或已不可用，请重新选择。';
      }
    } else {
      version.value = versions.value.find((r) => r.latest)?.version;
    }
  } catch (cause) {
    if (current) error.value = awsErrorText(cause, '无法读取 AWS 账号或已发布版本，请重新加载。');
  } finally {
    if (current) loading.value = false;
  }
}, { immediate: true });

watch(artifacts, (items) => { artifact.value = items.length === 1 ? items[0]?.name : undefined; });

async function review(input: InstallationSelection) {
  planning.value = true;
  error.value = '';
  try {
    const result = await planInstallationApi(input);
    if (disposed || selection.value !== input) return;
    // 只在明确需要新建时才查询套餐。复用失败绝不切换到计费请求。
    if (result.action === 'create') {
      const all = await getLightsailOptionsApi(input.accountKey, input.region);
      const choices = { ...all, blueprints: all.blueprints.filter((image) => image.id === 'ubuntu_24_04') };
      if (disposed || selection.value !== input) return;
      if (!choices.zones.length || !choices.blueprints.length || !choices.bundles.length) {
        error.value = '自动安装需要 Ubuntu 24.04 和可用的区域套餐，请更换区域后重试。';
        return;
      }
      options.value = choices;
      zone.value = choices.zones.length === 1 ? choices.zones[0] : undefined;
      blueprint.value = choices.blueprints.length === 1 ? choices.blueprints[0]?.id : undefined;
      bundle.value = defaultBundle(choices.bundles);
    }
    plan.value = result;
  } catch (cause) {
    error.value = awsErrorText(cause, '无法获取安装计划，请检查项目安装配置、制品和云账号后重试。');
  } finally {
    planning.value = false;
  }
}

async function confirm() {
  if (disposed || !ready.value || !selection.value) return;
  if (!plan.value) return review(selection.value);
  if (!pending.value) {
    const { serverName, instanceRef, action, planId } = plan.value;
    const base = { ...selection.value, serverName, instanceRef, planId, requestId: deploymentRequestId() };
    if (action === 'reuse') pending.value = { ...base, action };
    else if (machine.value) pending.value = { ...base, action, ...machine.value, confirmBilling: true };
    else return;
  }
  submitting.value = true;
  error.value = '';
  try {
    const request = createInstallationApi(pending.value);
    emit('submitting', request);
    const job = await request;
    if (!disposed) emit('submitted', job);
  } catch (cause) {
    if (disposed) return;
    const status = (cause as SafeRequestError)?.status;
    if (status && [400, 401, 403, 404, 409, 422].includes(status)) {
      plan.value = pending.value = undefined;
      error.value = awsErrorText(cause, '安装条件已变更，请重新获取计划并核对。');
    } else {
      // 请求结果不明时冻结原计划和请求编号，防止重新分配机器或重复计费。
      emit('uncertain');
      error.value = '暂时无法确认提交结果。请先核对安装记录，重试将沿用原请求和服务器。';
    }
  } finally {
    submitting.value = false;
  }
}

function cancel() {
  if (submitting.value) return;
  if (!plan.value || pending.value) emit('close');
  else {
    plan.value = undefined;
    error.value = '';
  }
}
</script>

<template>
  <Modal :open="true" :title="plan ? '核对安装计划' : '一键安装'" :width="600"
    :ok-text="okText" :cancel-text="pending ? '查看记录' : plan ? '返回修改' : '取消'"
    :mask-closable="false" :closable="!submitting" :confirm-loading="planning || submitting"
    :ok-button-props="{ disabled: !ready }" :cancel-button-props="{ disabled: submitting }"
    @ok="confirm" @cancel="cancel">
    <p class="break-all font-medium">当前项目　{{ project }}</p>
    <template v-if="!plan">
      <Form layout="vertical">
        <div class="grid gap-x-3 sm:grid-cols-2">
          <Form.Item required label="AWS 账号">
            <Select :value="accountKey || undefined" aria-label="安装账号" :disabled="busy" show-search
              option-filter-prop="label" placeholder="选择账号" :options="accountOptions" @update:value="selectAccount" />
          </Form.Item>
          <Form.Item required label="区域">
            <Select v-model:value="region" aria-label="安装区域" :disabled="!account || busy" show-search
              placeholder="选择区域" :options="regions.map(value => ({ value, label: value }))" />
          </Form.Item>
          <Form.Item required label="发行渠道">
            <Select v-model:value="channel" aria-label="安装渠道" :disabled="planning"
              :options="[{ label: '稳定版 · stable', value: 'stable' }, { label: '测试版 · beta', value: 'beta' }]" />
          </Form.Item>
          <Form.Item required label="已发布版本">
            <Select v-model:value="version" aria-label="安装版本" :disabled="busy" show-search
              placeholder="选择版本" :options="versionOptions" />
          </Form.Item>
        </div>
        <Form.Item required label="安装制品">
          <Select v-model:value="artifact" aria-label="安装制品" :disabled="busy || !release" show-search
            placeholder="选择安装包" :options="artifacts.map(f => ({ value: f.name, label: f.name }))" />
        </Form.Item>
      </Form>
      <p v-if="loading">正在读取 AWS 账号与发行版本…</p>
      <p v-else-if="planning">正在检查可复用服务器和项目占用情况…</p>
      <p v-else-if="!error && !accounts.length">请先在「AWS 账号」中添加账号。</p>
      <p v-else-if="!error && !versions.length">当前渠道没有已发布版本。</p>
      <p v-else-if="release && !artifacts.length">该版本没有可用制品。</p>
      <p v-else>查看计划不会创建服务器或启动安装。项目安装适配器需由管理员预先核准。要升级已有项目，请使用项目自身的升级入口。</p>
    </template>
    <template v-else>
      <Alert show-icon :type="plan.action === 'reuse' ? 'success' : 'info'"
        :message="plan.action === 'reuse' ? '复用现有服务器。若服务器不可用，任务将停止，不会自动新建。' : '没有可复用的服务器，需要新建一台 Lightsail 实例。'" />
      <Alert v-if="plan.notice" show-icon type="warning" class="mt-2" :message="plan.notice" />
      <div class="my-4 grid gap-2 break-all rounded-md bg-muted px-4 py-3">
        <strong>{{ plan.serverName }}</strong>
        <span>{{ account?.name }} · {{ account?.accountId }} · {{ region }}</span>
        <span>{{ channel }} · {{ version }} · {{ file?.name }}</span>
        <span class="font-mono text-xs fw-muted">SHA-256 {{ file?.sha256 }}</span>
        <span>安装配置　{{ plan.profileName }}</span>
        <span>健康检查　端口 {{ plan.port }} · {{ plan.healthPath }}</span>
      </div>
      <Form v-if="plan.action === 'create' && options" layout="vertical">
        <div class="grid gap-x-3 sm:grid-cols-2">
          <Form.Item required label="可用区">
            <Select v-model:value="zone" aria-label="安装可用区" placeholder="选择可用区" :disabled="!!pending"
              :options="options.zones.map(value => ({ value, label: value }))" />
          </Form.Item>
          <Form.Item required label="Ubuntu 镜像">
            <Select v-model:value="blueprint" aria-label="安装镜像" placeholder="选择系统镜像" :disabled="!!pending"
              :options="options.blueprints.map(b => ({ value: b.id, label: b.name }))" />
          </Form.Item>
        </div>
        <Form.Item required label="实例套餐">
          <p v-if="!bundle" class="mb-2 text-sm">未找到可用的通用双栈 2 核 4 GB 套餐，请手动选择。</p>
          <Select v-model:value="bundle" aria-label="安装套餐" placeholder="选择套餐并核对月费"
            :options="bundleOptions" :disabled="!!pending" />
        </Form.Item>
        <Alert v-if="offer" type="warning" show-icon
          :message="`套餐月费 ${offer.price} 美元。新建后 AWS 将持续计费，安装失败或移除部署目标不会停止计费。`" />
      </Form>
    </template>
    <Alert v-if="error" class="mt-3" type="warning" show-icon :message="error" />
    <Button v-if="error && !plan" class="mt-2" :disabled="busy" @click="reload++">重新加载</Button>
  </Modal>
</template>
