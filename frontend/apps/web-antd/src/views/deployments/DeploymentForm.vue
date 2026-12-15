<script setup lang="ts">
import type { DeploymentJob, DeploymentTarget } from '#/api/deployments';
import type { ReleaseRecord } from '#/api/release';
import type { SafeRequestError } from '#/api/request-errors';

import { computed, onScopeDispose, shallowRef, watch } from 'vue';

import { Alert, Button, Card, Form, Modal, Select, Spin } from 'ant-design-vue';

import {
  createDeploymentApi, getDeploymentTargetsApi, getReleaseListApi, removeDeploymentTargetApi,
} from '#/api';

const props = defineProps<{
  project: string;
  initialChannel: string;
  initialVersion: string;
  initialTargetId: string;
  canManageAws: boolean;
  activeTargets: Set<string>;
  historyReady: boolean;
}>();
const emit = defineEmits<{ submitted: [job: DeploymentJob]; uncertain: [] }>();

const channel = shallowRef(props.initialChannel);
const version = shallowRef(props.initialVersion || undefined);
const artifactName = shallowRef<string>();
const targetId = shallowRef(props.initialTargetId || undefined);
const releases = shallowRef<ReleaseRecord[]>([]);
const targets = shallowRef<DeploymentTarget[]>([]);
const unavailable = shallowRef<DeploymentTarget[]>([]);
const loading = shallowRef(false);
const loadFailed = shallowRef(false);
const submitting = shallowRef(false);
const confirmation = shallowRef<'deploy' | DeploymentTarget>();
const removal = computed(() => confirmation.value === 'deploy' ? undefined : confirmation.value);
const notice = shallowRef('');
const removed = shallowRef('');
const reload = shallowRef(0);
const secure = window.location.protocol === 'https:' ||
  ['localhost', '127.0.0.1', '[::1]'].includes(window.location.hostname);
let disposed = false;
onScopeDispose(() => { disposed = true; });

const versionOptions = computed(() => releases.value.map((item) => ({
  label: item.latest ? `${item.version}（当前渠道版本）` : item.version,
  value: item.version,
})));
const release = computed(() => releases.value.find((item) => item.version === version.value));
const artifacts = computed(() => (release.value?.artifacts ?? []).filter((item) =>
  /^[a-zA-Z0-9][a-zA-Z0-9._+-]{0,254}$/.test(item.name) &&
  !['SHA256SUMS', 'manifest.json'].includes(item.name) &&
  Number.isSafeInteger(item.size) && item.size > 0 && /^[a-f0-9]{64}$/.test(item.sha256),
));
const artifactOptions = computed(() => artifacts.value.map((item) => ({
  label: item.name, value: item.name,
})));
const artifact = computed(() => artifacts.value.find((item) => item.name === artifactName.value));
const targetOptions = computed(() => targets.value
  .filter((item) => item.channel === channel.value)
  .map((item) => ({
    label: `${item.name} · ${item.id}${props.activeTargets.has(item.id) ? '（部署中）' : ''}`,
    value: item.id,
    disabled: props.activeTargets.has(item.id),
  })),
);
const target = computed(() => targets.value.find((item) =>
  item.channel === channel.value && item.id === targetId.value,
));
const busy = computed(() => !!target.value && props.activeTargets.has(target.value.id));
const optionsDisabled = computed(() => submitting.value || loading.value || loadFailed.value);
const actionsEnabled = computed(() => secure && props.historyReady && !optionsDisabled.value);
const ready = computed(() =>
  actionsEnabled.value && !busy.value && !!target.value && !!release.value && !!artifact.value,
);

function canRemove(item?: DeploymentTarget) {
  return actionsEnabled.value && props.canManageAws && item?.source === 'lightsail' &&
    !props.activeTargets.has(item.id);
}

watch([targetId, version, artifactName], () => { confirmation.value = undefined; });
watch(() => props.canManageAws, (allowed) => {
  if (!allowed && removal.value) confirmation.value = undefined;
});

watch([channel, reload], async ([selected], previous, onCleanup) => {
  let current = true;
  onCleanup(() => { current = false; });
  loading.value = true;
  loadFailed.value = false;
  confirmation.value = undefined;
  // 同渠道刷新时保留选择，只有通过新列表校验后才重新开放操作。
  if (previous.length && selected !== previous[0]) {
    version.value = targetId.value = artifactName.value = undefined;
    releases.value = [];
    targets.value = [];
    unavailable.value = [];
  }
  notice.value = '';
  removed.value = '';
  try {
    const [versions, servers] = await Promise.all([
      getReleaseListApi(props.project, selected, false),
      getDeploymentTargetsApi(props.project),
    ]);
    if (!current) return;
    releases.value = versions.filter((item) =>
      (item.project_id ?? item.project) === props.project &&
      item.status === 'published' && item.channel === selected,
    );
    targets.value = servers.items.filter((item) => item.project === props.project);
    unavailable.value = servers.unavailable.filter((item) =>
      item.project === props.project && item.channel === selected,
    );
    if (version.value && !release.value) {
      version.value = undefined;
      notice.value = '指定版本未发布或已不可用，请重新选择。';
    }
    if (targetId.value && !target.value) {
      targetId.value = undefined;
      notice.value += '指定目标在当前项目或渠道不可用，请重新选择。';
    }
  } catch {
    if (current) loadFailed.value = true;
  } finally {
    if (current) loading.value = false;
  }
}, { immediate: true });

watch([version, artifacts], ([selected, items], [previous]) => {
  if (selected === previous && items.some((item) => item.name === artifactName.value)) return;
  artifactName.value = items.length === 1 ? items[0]?.name : undefined;
});

function requestId() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
}

// 响应丢失时复用同一次部署的幂等键，重试仍需操作员重新确认。
const pending = new Map<string, string>();

async function submit() {
  if (confirmation.value !== 'deploy' || !ready.value || disposed ||
      !artifact.value || !target.value || !release.value) return;
  const selection = {
    project: props.project,
    channel: channel.value,
    version: release.value.version,
    artifact: artifact.value.name,
    targetId: target.value.id,
  };
  const key = JSON.stringify(selection);
  const id = pending.get(key) || requestId();
  pending.set(key, id);
  submitting.value = true;
  notice.value = '';
  removed.value = '';
  try {
    const job = await createDeploymentApi({ ...selection, requestId: id });
    if (disposed) return;
    pending.delete(key);
    targetId.value = undefined;
    emit('submitted', job);
  } catch (error) {
    if (disposed) return;
    const status = (error as SafeRequestError)?.status;
    if (status && status >= 400 && status < 500 && status !== 408) {
      pending.delete(key);
      notice.value = status === 409
        ? '部署请求冲突，请刷新部署记录，核对正在执行的任务、实例运行状态和 SSH 配置。'
        : '部署请求未获接受，请核对项目权限、实例运行状态、部署目标和 SSH 配置。';
    } else {
      notice.value = '暂时无法确认提交结果。请先核对部署记录，同一选择再次确认时将复用原请求。';
    }
    emit('uncertain');
  } finally {
    submitting.value = false;
    confirmation.value = undefined;
  }
}

async function removeTarget() {
  const selected = removal.value;
  if (!selected || !canRemove(selected) || disposed) return;
  submitting.value = true;
  notice.value = '';
  removed.value = '';
  try {
    await removeDeploymentTargetApi(props.project, selected.id);
    if (disposed) return;
    targets.value = targets.value.filter((item) => item.id !== selected.id);
    unavailable.value = unavailable.value.filter((item) => item.id !== selected.id);
    if (targetId.value === selected.id) targetId.value = undefined;
    removed.value = `已移除部署目标「${selected.name}」，Lightsail 实例保持不变。`;
  } catch (error) {
    if (disposed) return;
    if ((error as SafeRequestError)?.status === 409) {
      notice.value = '目标正在部署，请等待任务结束后再移除。';
      emit('uncertain');
    } else {
      notice.value = '未能确认移除结果，请刷新版本和目标并核对项目权限。';
    }
  } finally {
    submitting.value = false;
    confirmation.value = undefined;
  }
}
</script>

<template>
  <Card title="手动部署">
    <template #extra>
      <Button :loading="loading" :disabled="submitting" @click="reload++">刷新版本和目标</Button>
    </template>
    <Alert v-if="!secure" class="mb-4" type="warning" show-icon message="部署和移除目标需要 HTTPS 或本机直连。" />
    <Alert v-if="notice" class="mb-4" type="warning" show-icon :message="notice" />
    <Alert v-if="removed" class="mb-4" type="success" show-icon :message="removed" />
    <Form layout="vertical">
      <div class="grid grid-cols-1 gap-x-4 sm:grid-cols-2 xl:grid-cols-4">
        <Form.Item label="发行渠道">
          <Select v-model:value="channel" aria-label="发行渠道" :disabled="submitting"
            :options="[{ label: '稳定版 · stable', value: 'stable' }, { label: '测试版 · beta', value: 'beta' }]" />
        </Form.Item>
        <Form.Item label="已发布版本">
          <Select v-model:value="version" aria-label="已发布版本" show-search placeholder="选择版本"
            :options="versionOptions" :disabled="optionsDisabled || !releases.length" />
        </Form.Item>
        <Form.Item label="部署制品">
          <Select v-model:value="artifactName" aria-label="部署制品" show-search placeholder="选择单个制品"
            :options="artifactOptions" :disabled="optionsDisabled || !artifacts.length" />
        </Form.Item>
        <Form.Item label="目标服务器">
          <Select v-model:value="targetId" aria-label="目标服务器" show-search option-filter-prop="label"
            placeholder="选择服务器" :options="targetOptions" :disabled="optionsDisabled || !targetOptions.length" />
        </Form.Item>
      </div>
    </Form>
    <Spin :spinning="loading">
      <Alert v-if="loadFailed" type="error" show-icon message="读取版本或部署目标失败，请刷新版本和目标重试。" />
      <template v-else-if="!loading">
        <div v-if="target" class="mb-3 flex flex-wrap items-center justify-between gap-2">
          <span class="break-all">
            已选择{{ target.source === 'lightsail' ? ' Lightsail ' : '' }}目标
            <strong>{{ target.name }}（{{ target.id }}）</strong>
          </span>
          <Button v-if="canManageAws && target.source === 'lightsail'" danger size="small"
            :disabled="!canRemove(target)" @click="confirmation = target">移除部署目标</Button>
        </div>
        <div v-if="unavailable.length" class="mb-3">
          <Alert show-icon type="warning" message="以下 Lightsail 目标的 SSH 登录或绑定不可用。请管理员核对配置后刷新，或重新导入。" />
          <div v-for="item in unavailable" :key="item.id" class="mt-2 flex flex-wrap items-center justify-between gap-2">
            <span class="break-all">{{ item.name }}（{{ item.id }}）</span>
            <Button v-if="canManageAws" danger size="small" :disabled="!canRemove(item)"
              @click="confirmation = item">移除失效目标</Button>
          </div>
        </div>
        <Alert v-if="!targets.length && !unavailable.length" show-icon type="info"
          message="此项目尚未配置服务器。可从 AWS 账号导入 Lightsail 实例，或请管理员配置 SSH 部署目标（FUWU_DEPLOY_TARGETS_FILE）。" />
        <Alert v-else-if="!targetOptions.length && !unavailable.length" show-icon type="info" message="当前渠道未绑定服务器，请切换渠道或联系管理员。" />
        <Alert v-else-if="busy" show-icon type="warning" message="目标服务器正在部署，请等待任务结束。" />
        <Alert v-if="!releases.length" class="mt-2" show-icon type="info" message="当前渠道没有已发布版本。" />
        <Alert v-else-if="release && !artifacts.length" class="mt-2" show-icon type="info" message="此版本没有可部署的制品。" />
      </template>
      <div class="mt-2 flex flex-wrap items-center justify-between gap-4">
        <div class="min-w-0">
          <template v-if="artifact">
            <div class="break-all font-medium">{{ artifact.name }} · {{ artifact.size.toLocaleString('zh-CN') }} 字节</div>
            <div class="mt-1 break-all font-mono text-xs text-gray-500">SHA-256 {{ artifact.sha256 }}</div>
          </template>
          <div v-else class="text-sm text-gray-500">选择版本和制品，核对文件大小与 SHA-256。</div>
        </div>
        <Button type="primary" :disabled="!ready" :loading="submitting && confirmation === 'deploy'"
          @click="confirmation = 'deploy'">部署到服务器</Button>
      </div>
    </Spin>
    <Modal :open="confirmation === 'deploy'" title="确认服务器部署" ok-text="确认部署" cancel-text="取消"
      :confirm-loading="submitting" :ok-button-props="{ disabled: !ready }"
      :cancel-button-props="{ disabled: submitting }" :closable="!submitting"
      :mask-closable="false" @ok="submit" @cancel="confirmation = undefined">
      <Alert show-icon type="warning" message="目标服务器将校验制品并执行预置部署脚本，服务可能重启。发行渠道指针保持不变。" />
      <div class="my-4 space-y-2 break-all">
        <p>项目 {{ project }} · {{ channel }} · {{ version }}</p>
        <p>目标服务器 <strong>{{ target?.name }}（{{ target?.id }}）</strong></p>
        <p>制品 {{ artifact?.name }} · {{ artifact?.size.toLocaleString('zh-CN') }} 字节</p>
        <p class="font-mono text-xs">SHA-256 {{ artifact?.sha256 }}</p>
      </div>
      <Alert v-if="busy" type="warning" show-icon message="目标服务器已有任务在执行。" />
    </Modal>
    <Modal :open="!!removal" title="移除部署目标" ok-text="确认移除" cancel-text="取消"
      :confirm-loading="submitting" :ok-button-props="{ danger: true, disabled: !canRemove(removal) }"
      :cancel-button-props="{ disabled: submitting }" :closable="!submitting"
      :mask-closable="false" @ok="removeTarget" @cancel="confirmation = undefined">
      <p class="my-4 break-all">
        将从 {{ project }} · {{ channel }} 移除 <strong>{{ removal?.name }}（{{ removal?.id }}）</strong>
      </p>
      <Alert show-icon type="warning" message="仅移除 Fuwu 中的部署目标，不会删除 Lightsail 实例或历史部署记录。" />
      <Alert v-if="removal && activeTargets.has(removal.id)" type="warning" show-icon message="目标服务器已有任务在执行。" />
    </Modal>
  </Card>
</template>
