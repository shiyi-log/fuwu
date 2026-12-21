<script setup lang="ts">
import type { DeploymentRecord, ManualDeploymentRequest } from '#/api/deployments';

import { computed, reactive, shallowRef } from 'vue';

import { Alert, Button, Form, Input, Modal, Select } from 'ant-design-vue';

import { registerManualDeploymentApi } from '#/api';

import { deploymentRequestId, localDeploymentTime, secure } from './deployment-options';

const props = defineProps<{
  channel: 'beta' | 'stable';
  project?: string;
  projects: { label: string; value: string }[];
}>();
const emit = defineEmits<{ saved: [record: DeploymentRecord] }>();

const open = shallowRef(false);
const saving = shallowRef(false);
const error = shallowRef('');
const form = reactive({
  project: '', channel: props.channel, version: '', targetName: '', time: '', artifact: '', sha256: '',
});
const pending = new Map<string, string>();
const ready = computed(() => secure && props.projects.some((p) => p.value === form.project) &&
  /^(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)$/.test(form.version.trim()) &&
  !!form.targetName.trim() && !!form.time && Number.isFinite(Date.parse(form.time)) &&
  (!form.sha256.trim() || /^[a-f0-9]{64}$/i.test(form.sha256.trim())));

function show() {
  if (saving.value) return;
  Object.assign(form, { project: props.project || '', channel: props.channel, version: '',
    targetName: '', time: '', artifact: '', sha256: '' });
  error.value = '';
  open.value = true;
}

async function save() {
  if (!open.value || saving.value || !ready.value) return;
  const date = localDeploymentTime(form.time);
  if (!date) {
    error.value = '此本地时间不存在，请核对时区和实际部署时间。';
    return;
  }
  if (date.getTime() > Date.now()) {
    error.value = '实际部署时间不能晚于现在。';
    return;
  }
  const values = {
    project: form.project, channel: form.channel, version: form.version.trim(), targetName: form.targetName.trim(),
    deployedAt: date.toISOString(), artifact: form.artifact.trim(), sha256: form.sha256.trim().toLowerCase(),
  };
  const key = JSON.stringify(values);
  const requestId = pending.get(key) || deploymentRequestId();
  pending.set(key, requestId);
  const payload: ManualDeploymentRequest = { ...values, requestId };
  saving.value = true;
  error.value = '';
  try {
    const record = await registerManualDeploymentApi(payload);
    pending.delete(key);
    open.value = false;
    emit('saved', record);
  } catch (cause) {
    const status = (cause as { status?: number })?.status;
    error.value = status === 409 ? '已有相同登记，请核对项目、时间和服务器。'
      : status === 422 ? '请检查版本、服务器、部署时间和制品信息。'
        : '未确认保存结果。可先核对记录，再用原内容重试。';
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <Button type="primary" :disabled="!secure || !projects.length" @click="show">手工补登记</Button>
  <Modal
    :open="open" title="手工补登记" ok-text="保存登记" cancel-text="取消"
    :confirm-loading="saving" :ok-button-props="{ disabled: !ready || saving }"
    :closable="!saving" :keyboard="!saving" :mask-closable="false"
    @ok="save" @cancel="!saving && (open = false)"
  >
    <Alert class="mb-4" show-icon type="info" message="仅记录已完成的手工部署，不会连接服务器或执行发布。请勿填写密码或密钥。" />
    <Form layout="vertical" :disabled="saving">
      <Form.Item label="项目" required>
        <Select v-model:value="form.project" aria-label="补登记项目" :options="projects" placeholder="选择已注册项目" />
      </Form.Item>
      <div class="grid grid-cols-2 gap-3">
        <Form.Item label="渠道" required>
          <Select v-model:value="form.channel" aria-label="补登记渠道" :options="[{ label: '正式版', value: 'stable' }, { label: '测试版', value: 'beta' }]" />
        </Form.Item>
        <Form.Item label="已部署版本" required>
          <Input v-model:value="form.version" aria-label="已部署版本" placeholder="例如 1.2.3" :maxlength="64" />
        </Form.Item>
      </div>
      <Form.Item label="目标服务器" required>
        <Input v-model:value="form.targetName" aria-label="补登记服务器" placeholder="服务器名称、域名或 IP" :maxlength="128" />
      </Form.Item>
      <Form.Item label="实际部署时间（本地时间）" required>
        <Input v-model:value="form.time" aria-label="实际部署时间" type="datetime-local" />
      </Form.Item>
      <Form.Item label="制品文件名（选填）">
        <Input v-model:value="form.artifact" aria-label="补登记制品" placeholder="例如 service.tar.gz" :maxlength="255" />
      </Form.Item>
      <Form.Item label="SHA-256（选填）">
        <Input v-model:value="form.sha256" aria-label="补登记摘要" placeholder="64 位十六进制摘要" :maxlength="64" />
      </Form.Item>
    </Form>
    <Alert v-if="error" type="error" show-icon :message="error" />
  </Modal>
</template>
