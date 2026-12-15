<script setup lang="ts">
import type { DeploymentJob, DeploymentTarget } from '#/api/deployments';
import type { ReleaseRecord } from '#/api/release';
import type { SafeRequestError } from '#/api/request-errors';

import { computed, onScopeDispose, shallowRef, watch } from 'vue';

import { Alert, Button, Card, Form, Modal, Select, Spin } from 'ant-design-vue';

import { createDeploymentApi, getDeploymentTargetsApi, getReleaseListApi } from '#/api';

const props = defineProps<{
  project: string;
  initialChannel: string;
  initialVersion: string;
  activeTargets: Set<string>;
  historyReady: boolean;
}>();
const emit = defineEmits<{ submitted: [job: DeploymentJob]; uncertain: [] }>();

const channel = shallowRef(props.initialChannel);
const version = shallowRef<string>();
const artifactName = shallowRef<string>();
const targetId = shallowRef<string>();
const releases = shallowRef<ReleaseRecord[]>([]);
const targets = shallowRef<DeploymentTarget[]>([]);
const loading = shallowRef(false);
const loadFailed = shallowRef(false);
const submitting = shallowRef(false);
const confirmOpen = shallowRef(false);
const notice = shallowRef('');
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
const ready = computed(() =>
  secure && props.historyReady && !busy.value && !loading.value &&
  !!release.value && !!artifact.value && !!target.value,
);

watch([channel, reload], async ([selected], previous, onCleanup) => {
  let current = true;
  onCleanup(() => { current = false; });
  const requested = previous.length ? version.value : props.initialVersion;
  loading.value = true;
  loadFailed.value = false;
  confirmOpen.value = false;
  version.value = targetId.value = artifactName.value = undefined;
  releases.value = [];
  targets.value = [];
  notice.value = '';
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
    targets.value = servers.filter((item) => item.project === props.project);
    if (requested && (!previous.length || selected === previous[0])) {
      if (releases.value.some((item) => item.version === requested)) version.value = requested;
      else notice.value = '指定版本未发布或已不可用，请重新选择。';
    }
  } catch {
    if (current) loadFailed.value = true;
  } finally {
    if (current) loading.value = false;
  }
}, { immediate: true });

watch(artifacts, (items) => {
  artifactName.value = items.length === 1 ? items[0]?.name : undefined;
});

function requestId() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
}

// 响应丢失时复用同一次部署的幂等键，重试仍需操作员重新确认。
const pending = new Map<string, string>();

async function submit() {
  if (!confirmOpen.value || !ready.value || submitting.value || disposed ||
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
        ? '部署请求冲突，请刷新部署记录，核对服务器上的任务。'
        : '部署请求未获接受，请检查项目权限、HTTPS 连接和部署目标。';
    } else {
      notice.value = '暂时无法确认提交结果。请先核对部署记录，同一选择再次确认时将复用原请求。';
    }
    emit('uncertain');
  } finally {
    submitting.value = false;
    confirmOpen.value = false;
  }
}
</script>

<template>
  <Card title="手动部署">
    <template #extra>
      <Button :loading="loading" :disabled="submitting" @click="reload++">刷新版本和目标</Button>
    </template>
    <Alert v-if="!secure" class="mb-4" type="warning" show-icon message="提交部署需要 HTTPS 或本机直连。" />
    <Alert v-if="notice" class="mb-4" type="warning" show-icon :message="notice" />
    <Form layout="vertical">
      <div class="grid grid-cols-1 gap-x-4 sm:grid-cols-2 xl:grid-cols-4">
        <Form.Item label="发行渠道">
          <Select v-model:value="channel" aria-label="发行渠道" :disabled="submitting"
            :options="[{ label: '稳定版 · stable', value: 'stable' }, { label: '测试版 · beta', value: 'beta' }]" />
        </Form.Item>
        <Form.Item label="已发布版本">
          <Select v-model:value="version" aria-label="已发布版本" show-search placeholder="选择版本"
            :options="versionOptions" :disabled="submitting || !releases.length" />
        </Form.Item>
        <Form.Item label="部署制品">
          <Select v-model:value="artifactName" aria-label="部署制品" show-search placeholder="选择单个制品"
            :options="artifactOptions" :disabled="submitting || !artifacts.length" />
        </Form.Item>
        <Form.Item label="目标服务器">
          <Select v-model:value="targetId" aria-label="目标服务器" show-search option-filter-prop="label"
            placeholder="选择服务器" :options="targetOptions" :disabled="submitting || !targetOptions.length" />
        </Form.Item>
      </div>
    </Form>
    <Spin :spinning="loading">
      <Alert v-if="loadFailed" type="error" show-icon message="读取版本或部署目标失败，请刷新版本和目标重试。" />
      <template v-else-if="!loading">
        <Alert v-if="!targets.length" show-icon type="info"
          message="此项目尚未配置服务器。请管理员在服务端配置 SSH 部署目标（FUWU_DEPLOY_TARGETS_FILE）。" />
        <Alert v-else-if="!targetOptions.length" show-icon type="info" message="当前渠道未绑定服务器，请切换渠道或联系管理员。" />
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
        <Button type="primary" :disabled="!ready" :loading="submitting" @click="confirmOpen = true">部署到服务器</Button>
      </div>
    </Spin>
    <Modal :open="confirmOpen" title="确认服务器部署" ok-text="确认部署" cancel-text="取消"
      :confirm-loading="submitting" :ok-button-props="{ disabled: !ready }"
      :cancel-button-props="{ disabled: submitting }" :closable="!submitting"
      :mask-closable="false" @ok="submit" @cancel="confirmOpen = false">
      <Alert show-icon type="warning" message="目标服务器将校验制品并执行预置部署脚本，服务可能重启。发行渠道指针保持不变。" />
      <div class="my-4 space-y-2 break-all">
        <p>项目 {{ project }} · {{ channel }} · {{ version }}</p>
        <p>目标服务器 <strong>{{ target?.name }}（{{ target?.id }}）</strong></p>
        <p>制品 {{ artifact?.name }} · {{ artifact?.size.toLocaleString('zh-CN') }} 字节</p>
        <p class="font-mono text-xs">SHA-256 {{ artifact?.sha256 }}</p>
      </div>
      <Alert v-if="busy" type="warning" show-icon message="目标服务器已有任务在执行。" />
    </Modal>
  </Card>
</template>
