<script setup lang="ts">
import type { ObjectStorageSettings, ObjectStorageSettingsPayload } from '#/api/platform';

import { computed, onBeforeUnmount, onDeactivated, reactive, ref, watch } from 'vue';

import { Alert, Button, Card, Descriptions, Form, Input, message, Tag } from 'ant-design-vue';

import { updateObjectStorageSettingsApi } from '#/api';
import { storageErrorText } from '#/api/storage-errors';

const props = defineProps<{
  active: boolean;
  secure: boolean;
  settings: ObjectStorageSettings;
  provider?: boolean | null | number | string;
  canManage: boolean;
  canEdit: boolean;
}>();
const emit = defineEmits<{ saved: [ObjectStorageSettings] }>();

const destination = reactive({ bucket: '', region: '', endpoint: '', prefix: '' });
const credentials = reactive({ accessKeyId: '', secretAccessKey: '', sessionToken: '' });
const storageSaving = ref(false);
const storageError = ref('');

const destinationLocked = computed(() => !!props.settings.destinationLocked);
const requiresMigration = computed(() => destinationLocked.value && props.provider === 'MemoryObjectStore');
const unsupportedAwsTarget = computed(() => {
  if (destination.region.trim().toLowerCase().startsWith('cn-')) return true;
  const endpoint = destination.endpoint.trim();
  if (!endpoint) return false;
  try {
    // 只检查主机名，兼容服务的路径和桶名前缀不代表区域。
    const host = new URL(endpoint.includes('://') ? endpoint : `https://${endpoint}`).hostname
      .toLowerCase().replace(/\.+$/, '');
    return /(?:^|\.)(?:amazonaws|amazonwebservices)\.com\.cn$/.test(host)
      || /(?:^|[.-])cn-[\da-z-]+\.(?:amazonaws\.com|api\.aws)$/.test(host);
  } catch {
    return false;
  }
});
const endpointError = computed(() => {
  const endpoint = destination.endpoint.trim().toLowerCase();
  if (!endpoint || destinationLocked.value) return '';
  const host = endpoint.replace(/^https:\/\//, '').replace(/\/+$/, '');
  if (host === `${destination.bucket.trim()}.s3.${destination.region.trim()}.amazonaws.com`) {
    return '请清空 Endpoint，Bucket 已单独填写，AWS S3 地址将按区域生成。';
  }
  return endpoint.startsWith('https://') ? '' : '请将 AWS S3 的 Endpoint 留空，或填写管理员允许的完整 HTTPS 地址。';
});
const formDisabled = computed(() => !props.canEdit || !props.secure || storageSaving.value || requiresMigration.value);
const destinationDisabled = computed(() => formDisabled.value || destinationLocked.value);
const storageDisabled = computed(() => formDisabled.value || unsupportedAwsTarget.value);
const hasCredentialInput = computed(() => Object.values(credentials).some(Boolean));

function clearCredentials() {
  credentials.accessKeyId = '';
  credentials.secretAccessKey = '';
  credentials.sessionToken = '';
}

function syncSettings(data: ObjectStorageSettings) {
  destination.bucket = data.bucket || '';
  destination.region = data.region || '';
  destination.endpoint = data.endpoint || '';
  destination.prefix = data.prefix || '';
  // 未锁定时让默认地址跟随区域变化，已锁定时保留服务端原值。
  if (!data.destinationLocked && destination.endpoint === `https://s3.${destination.region}.amazonaws.com`) {
    destination.endpoint = '';
  }
}

function displayCredentialState(value?: boolean) {
  return value ? '已配置（掩码）' : '未配置';
}

async function saveStorage() {
  if (!props.active || storageDisabled.value || endpointError.value) return;
  storageError.value = '';
  if (!destination.bucket.trim() || !destination.region.trim() || !destination.prefix.trim()) {
    storageError.value = '请填写 Bucket、区域和对象前缀。';
    return;
  }
  if (hasCredentialInput.value && (!credentials.accessKeyId.trim() || !credentials.secretAccessKey)) {
    storageError.value = '更新凭据时，Access Key ID 和 Secret Access Key 必须同时填写。';
    return;
  }
  storageSaving.value = true;
  try {
    const payload: ObjectStorageSettingsPayload = {
      bucket: destination.bucket.trim(),
      region: destination.region.trim(),
      endpoint: destination.endpoint.trim(),
      prefix: destination.prefix.trim(),
      accessKeyId: credentials.accessKeyId,
      secretAccessKey: credentials.secretAccessKey,
      sessionToken: credentials.sessionToken,
    };
    emit('saved', await updateObjectStorageSettingsApi(payload));
    message.success('对象存储设置已保存，凭据不会回显。');
  } catch (cause) {
    storageError.value = storageErrorText(cause);
  } finally {
    clearCredentials();
    storageSaving.value = false;
  }
}

watch(() => props.settings, syncSettings, { immediate: true });
watch(() => props.active, (active) => {
  if (!active) clearCredentials();
});
onDeactivated(clearCredentials);
onBeforeUnmount(clearCredentials);
</script>

<template>
  <Card :title="canEdit ? '对象存储' : '对象存储（只读）'">
    <div class="fw-stack">
      <p class="fw-muted">所有项目共用此存储目标保存发行文件。存储凭据与管理 Lightsail 实例的 AWS 账号相互独立。</p>
      <Alert v-if="canManage && !canEdit" type="info" show-icon message="对象存储修改还需要超级管理员权限。" />
      <Alert v-if="unsupportedAwsTarget" type="warning" show-icon message="暂不支持 AWS 中国区对象存储，请检查区域和 Endpoint。" />
      <Alert v-else-if="requiresMigration" type="warning" show-icon
        message="当前使用内存存储，已有发行记录，存储目标已锁定。请先迁移并校验已有发行文件，再切换到 S3。" />
      <Alert v-else-if="destinationLocked" type="info" show-icon
        message="已有发行记录，存储目标已锁定。超级管理员仍可轮换当前目标的凭据。" />
      <Alert v-if="canEdit && !secure" type="warning" show-icon message="请通过 HTTPS 或 localhost 页面保存对象存储设置。" />

      <Descriptions v-if="!canEdit" :column="1" size="small" bordered>
        <Descriptions.Item label="Bucket">{{ settings.bucket || '—' }}</Descriptions.Item>
        <Descriptions.Item label="区域">{{ settings.region || '—' }}</Descriptions.Item>
        <Descriptions.Item label="S3 兼容 Endpoint"><span class="break-all">{{ settings.endpoint || '—' }}</span></Descriptions.Item>
        <Descriptions.Item label="对象前缀">{{ settings.prefix || '—' }}</Descriptions.Item>
      </Descriptions>
      <Form v-else layout="vertical">
        <h3 class="mb-3 font-medium">存储目标</h3>
        <div class="grid grid-cols-1 gap-x-4 md:grid-cols-2 xl:grid-cols-4">
          <Form.Item label="Bucket" required>
            <Input v-model:value="destination.bucket" aria-label="Bucket" :disabled="destinationDisabled" autocomplete="off" />
          </Form.Item>
          <Form.Item label="区域" required>
            <Input v-model:value="destination.region" aria-label="区域" :disabled="destinationDisabled" autocomplete="off" placeholder="ap-southeast-1" />
          </Form.Item>
          <Form.Item label="S3 兼容 Endpoint">
            <Input v-model:value="destination.endpoint" aria-label="S3 兼容 Endpoint" :disabled="destinationDisabled" autocomplete="off" placeholder="留空使用 AWS S3 默认地址" />
            <div v-if="!destinationLocked" class="fw-muted mt-1">使用 AWS S3 时留空。自定义服务须填写获准使用的 HTTPS 地址。</div>
          </Form.Item>
          <Form.Item label="对象前缀" required>
            <Input v-model:value="destination.prefix" aria-label="对象前缀" :disabled="destinationDisabled" autocomplete="off" placeholder="releases" />
          </Form.Item>
        </div>
      </Form>

      <div class="fw-stack">
        <h3 class="font-medium">访问凭据</h3>
        <div class="flex flex-wrap items-center gap-3" aria-live="polite">
          <Tag :color="settings.credentialsConfigured ? 'green' : 'default'">
            {{ settings.credentialsConfigured ? '凭据已配置（掩码）' : '凭据未配置' }}
          </Tag>
          <span v-if="settings.credentialSource">来源 {{ settings.credentialSource }}</span>
          <template v-if="canManage">
            <span>Access Key ID {{ displayCredentialState(settings.credentialsConfigured) }}</span>
            <span>Secret Access Key {{ displayCredentialState(settings.secretAccessKeyConfigured) }}</span>
            <span>Session Token · {{ settings.sessionTokenConfigured ? '已配置（掩码）' : '未配置（可选）' }}</span>
          </template>
        </div>
        <Form v-if="canEdit" layout="vertical">
          <p class="fw-muted mb-3">凭据不会回显，提交后将清空。留空仅能沿用已保存的凭据文件。轮换时请同时提供 Access Key ID 和 Secret Access Key。</p>
          <div class="grid grid-cols-1 gap-x-4 md:grid-cols-3">
            <Form.Item label="Access Key ID">
              <Input.Password v-model:value="credentials.accessKeyId" aria-label="Access Key ID" :disabled="storageDisabled" autocomplete="new-password" />
            </Form.Item>
            <Form.Item label="Secret Access Key">
              <Input.Password v-model:value="credentials.secretAccessKey" aria-label="Secret Access Key" :disabled="storageDisabled" autocomplete="new-password" />
            </Form.Item>
            <Form.Item label="Session Token（可选）">
              <Input.Password v-model:value="credentials.sessionToken" aria-label="Session Token（可选）" :disabled="storageDisabled" autocomplete="new-password" />
            </Form.Item>
          </div>
          <Alert v-if="!unsupportedAwsTarget && (endpointError || storageError)" :message="endpointError || storageError" type="error" show-icon class="mb-3" />
          <Button type="primary" :loading="storageSaving" :disabled="storageDisabled || !!endpointError" @click="saveStorage">保存对象存储设置</Button>
        </Form>
      </div>
    </div>
  </Card>
</template>
