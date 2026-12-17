<script setup lang="ts">
import type { AwsAccount, LightsailServerOptions, LightsailServerRequest } from '#/api/aws-accounts';
import type { ProjectRecord } from '#/api/platform';
import type { SafeRequestError } from '#/api/request-errors';

import { computed, onScopeDispose, ref, shallowRef } from 'vue';

import { Alert, Button, Form, Input, Modal, Select } from 'ant-design-vue';

import { createLightsailServerApi, getLightsailOptionsApi, listProjectsApi } from '#/api';
import { awsErrorText } from '#/api/aws-errors';

import { bundleOption, defaultBundle } from './lightsail-bundles';

type Selection = Omit<LightsailServerRequest, 'requestId'>;

const props = defineProps<{ account: AwsAccount; region: string }>();
const emit = defineEmits<{ close: []; created: [] }>();
const loading = ref(false);
const submitting = ref(false);
const error = ref('');
const projects = shallowRef<ProjectRecord[]>([]);
const options = shallowRef<LightsailServerOptions>();
const name = ref('');
const project = ref<string>();
const channel = ref<Selection['channel']>('stable');
const zone = ref<string>();
const blueprint = ref<string>();
const bundle = ref<string>();
const reviewed = shallowRef<Selection>();
let disposed = false;
onScopeDispose(() => { disposed = true; });

function label(item: { id: string; name: string }) {
  return item.name === item.id ? item.name : `${item.name} · ${item.id}`;
}
const projectOptions = computed(() => projects.value.map((item) => ({ value: item.id, label: label(item) })));
const zoneOptions = computed(() => options.value?.zones.map((value) => ({ value, label: value })));
const blueprintOptions = computed(() => options.value?.blueprints.map((item) => ({
  value: item.id, label: label(item),
})));
const bundleOptions = computed(() => options.value?.bundles.map(bundleOption));
const validName = computed(() => /^[A-Za-z0-9][A-Za-z0-9-]{0,61}[A-Za-z0-9]$/.test(name.value.trim()));
const selection = computed<Selection | undefined>(() => {
  const plan = options.value?.bundles.find((item) => item.id === bundle.value);
  if (!validName.value || !plan || !project.value || !zone.value || !blueprint.value ||
    !projects.value.some((item) => item.id === project.value) ||
    !options.value?.zones.includes(zone.value) ||
    !options.value.blueprints.some((item) => item.id === blueprint.value)) return;
  return {
    region: props.region, project: project.value, channel: channel.value, name: name.value.trim(),
    zone: zone.value, blueprint: blueprint.value, bundle: plan.id, price: plan.price,
  };
});

async function load() {
  if (loading.value || submitting.value || disposed) return;
  loading.value = true;
  error.value = '';
  options.value = undefined;
  try {
    const [items, result] = await Promise.all([
      listProjectsApi(), getLightsailOptionsApi(props.account.id, props.region),
    ]);
    if (disposed) return;
    projects.value = items.filter((item) => item.active);
    if (!projects.value.length) {
      error.value = '当前账号没有可部署的启用项目。';
      return;
    }
    if (!result.zones.length || !result.blueprints.length || !result.bundles.length) {
      error.value = '该区域暂无可用的可用区、镜像或套餐，请更换区域或稍后重试。';
      return;
    }
    options.value = result;
    project.value = projects.value.length === 1 ? projects.value[0]?.id : undefined;
    zone.value = result.zones.length === 1 ? result.zones[0] : undefined;
    blueprint.value = result.blueprints.length === 1 ? result.blueprints[0]?.id : undefined;
    bundle.value = defaultBundle(result.bundles);
  } catch (cause) {
    error.value = awsErrorText(cause, '项目或服务器配置读取失败，请重新加载。');
  } finally {
    loading.value = false;
  }
}
void load();

function review() {
  if (!selection.value || loading.value || submitting.value) return;
  error.value = '';
  reviewed.value = selection.value;
}

// 响应丢失时，相同配置再次确认仍使用同一个请求标识，避免重复创建计费资源。
const pending = new Map<string, string>();
async function submit() {
  if (!reviewed.value || submitting.value || disposed) return;
  const key = JSON.stringify(reviewed.value);
  const requestId = pending.get(key) || Array.from(
    crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, '0'),
  ).join('');
  pending.set(key, requestId);
  submitting.value = true;
  try {
    await createLightsailServerApi(props.account.id, { ...reviewed.value, requestId });
    if (!disposed) emit('created');
  } catch (cause) {
    if (disposed) return;
    reviewed.value = undefined;
    if ((cause as SafeRequestError)?.serverCode === 'lightsail_options_changed') options.value = undefined;
    error.value = awsErrorText(cause, '暂时无法确认创建结果，请先刷新实例核对。相同配置重试会复用原请求。');
  } finally {
    submitting.value = false;
  }
}
</script>

<template>
  <Modal
    v-if="!reviewed"
    open title="创建服务器" ok-text="核对配置" cancel-text="取消"
    :mask-closable="false" :ok-button-props="{ disabled: !selection || loading }"
    @ok="review" @cancel="emit('close')"
  >
    <p class="break-all text-sm text-gray-500">{{ account.name }} · {{ account.accountId }} · {{ region }}</p>
    <p v-if="loading">正在读取项目、可用区、镜像和套餐…</p>
    <Form v-else-if="options" layout="vertical" autocomplete="off">
      <Form.Item
        required label="服务器名称" :validate-status="name && !validName ? 'error' : undefined"
        help="2 至 63 个字母、数字或短横线，首尾须为字母或数字。"
      >
        <Input v-model:value="name" aria-label="服务器名称" :maxlength="63" placeholder="例如 web-prod-01" />
      </Form.Item>
      <div class="grid gap-x-3 sm:grid-cols-2">
        <Form.Item required label="项目">
          <Select v-model:value="project" aria-label="项目" show-search option-filter-prop="label"
            placeholder="选择启用的项目" :options="projectOptions" />
        </Form.Item>
        <Form.Item required label="发行渠道">
          <Select v-model:value="channel" aria-label="发行渠道"
            :options="[{ label: '稳定版 · stable', value: 'stable' }, { label: '测试版 · beta', value: 'beta' }]" />
        </Form.Item>
        <Form.Item required label="可用区">
          <Select v-model:value="zone" aria-label="可用区" placeholder="选择可用区" :options="zoneOptions" />
        </Form.Item>
        <Form.Item required label="镜像">
          <Select v-model:value="blueprint" aria-label="镜像" placeholder="选择镜像" :options="blueprintOptions" />
        </Form.Item>
      </div>
      <Form.Item required label="套餐">
        <p v-if="!bundle" class="mb-2 text-sm">未找到可用的通用双栈 2 核 4 GB 套餐，请手动选择。</p>
        <Select v-model:value="bundle" aria-label="套餐" placeholder="选择套餐并核对月费" :options="bundleOptions" />
      </Form.Item>
    </Form>
    <template v-if="error">
      <Alert type="error" show-icon :message="error" />
      <Button class="mt-2" @click="load">重新加载</Button>
    </template>
  </Modal>
  <Modal
    v-else
    open title="确认创建并计费" ok-text="确认创建并计费" cancel-text="返回修改"
    :mask-closable="false" :closable="!submitting" :confirm-loading="submitting"
    :cancel-button-props="{ disabled: submitting }"
    @cancel="!submitting && (reviewed = undefined)" @ok="submit"
  >
    <div class="mb-4 grid gap-2 break-all rounded-md bg-muted px-4 py-3">
      <strong>{{ reviewed.name }}</strong>
      <span>AWS 账号　{{ account.name }} · {{ account.accountId }}</span>
      <span>区域及可用区　{{ reviewed.region }} · {{ reviewed.zone }}</span>
      <span>项目及渠道　{{ projectOptions.find((item) => item.value === reviewed?.project)?.label }} · {{ reviewed.channel }}</span>
      <span>镜像　{{ blueprintOptions?.find((item) => item.value === reviewed?.blueprint)?.label }}</span>
      <span>套餐　{{ bundleOptions?.find((item) => item.value === reviewed?.bundle)?.label }}</span>
    </div>
    <p>Fuwu 将自动配置专属 SSH 凭证与制品接收器。服务器就绪后，可导入为部署目标并选择发行版本。</p>
    <Alert type="warning" show-icon
      :message="`套餐月费 ${reviewed.price} 美元。创建后 AWS 将持续计费，移除部署目标不会删除服务器或停止计费。`" />
  </Modal>
</template>
