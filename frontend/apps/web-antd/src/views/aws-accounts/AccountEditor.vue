<script setup lang="ts">
import type { AwsAccount, AwsCredentials } from '#/api/aws-accounts';

import { onScopeDispose, reactive, ref } from 'vue';

import { Alert, Form, Input, Modal, Select } from 'ant-design-vue';

import { saveAwsAccountApi } from '#/api';
import { awsErrorText } from '#/api/aws-errors';

const props = defineProps<{ account?: AwsAccount; regions: string[] }>();
const emit = defineEmits<{ close: []; saved: [account: AwsAccount] }>();
const name = ref(props.account?.name ?? '');
const region = ref(props.account?.region ?? props.regions[0]);
const credentials = reactive({ accessKeyId: '', secretAccessKey: '', sessionToken: '' });
const saving = ref(false);
const error = ref('');
let disposed = false;

function clearCredentials() {
  credentials.accessKeyId = credentials.secretAccessKey = credentials.sessionToken = '';
}

onScopeDispose(() => {
  disposed = true;
  clearCredentials();
});

async function save() {
  if (saving.value) return;
  error.value = '';
  const alias = name.value.trim();
  if (!alias || [...alias].length > 64 || /\p{Cc}/u.test(alias)) {
    error.value = '请输入 1 至 64 个字符的账号名称。';
    return;
  }
  if (!region.value || !props.regions.includes(region.value)) {
    error.value = '请选择默认区域。';
    return;
  }

  let keys: AwsCredentials | undefined;
  if (!props.account || Object.values(credentials).some(Boolean)) {
    const { accessKeyId, secretAccessKey, sessionToken } = credentials;
    if (!/^[A-Z0-9]{16,128}$/.test(accessKeyId) || !/^[!-~]{16,128}$/.test(secretAccessKey)) {
      error.value = '请同时填写有效的 Access Key ID 和 Secret Access Key，检查是否含有空格。';
      return;
    }
    if (sessionToken && !/^[!-~]{1,16384}$/.test(sessionToken)) {
      error.value = '请检查 Session Token 格式及长度。';
      return;
    }
    keys = { accessKeyId, secretAccessKey, ...(sessionToken && { sessionToken }) };
  }

  saving.value = true;
  try {
    const result = await saveAwsAccountApi({ name: alias, region: region.value }, keys, props.account?.id);
    if (!disposed) emit('saved', result);
  } catch (cause) {
    error.value = awsErrorText(cause, '未能确认保存结果，请刷新账号列表后再试。');
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <Modal
    open
    :title="account ? '编辑 AWS 账号' : '添加 AWS 账号'"
    ok-text="验证并保存"
    cancel-text="取消"
    :confirm-loading="saving"
    :cancel-button-props="{ disabled: saving }"
    :closable="!saving"
    :mask-closable="false"
    @cancel="!saving && emit('close')"
    @ok="save"
  >
    <Form layout="vertical" :disabled="saving" autocomplete="off">
      <div class="grid gap-x-3 sm:grid-cols-2">
        <Form.Item label="账号名称" required>
          <Input v-model:value="name" aria-label="账号名称" :maxlength="64" placeholder="例如 新加坡生产环境" />
        </Form.Item>
        <Form.Item label="默认区域" required>
          <Select
            v-model:value="region"
            aria-label="默认区域"
            show-search
            :options="regions.map((value) => ({ label: value, value }))"
          />
        </Form.Item>
      </div>
      <p v-if="account" class="text-sm text-gray-500">
        AWS 账号 {{ account.accountId }} 的原凭据不会显示。全部留空可继续使用原凭据，重新填写会整组替换。
      </p>
      <Form.Item label="Access Key ID" :required="!account">
        <Input.Password
          v-model:value="credentials.accessKeyId" aria-label="Access Key ID"
          autocomplete="new-password" :visibility-toggle="false" :maxlength="128"
        />
      </Form.Item>
      <Form.Item label="Secret Access Key" :required="!account">
        <Input.Password
          v-model:value="credentials.secretAccessKey" aria-label="Secret Access Key"
          autocomplete="new-password" :visibility-toggle="false" :maxlength="128"
        />
      </Form.Item>
      <Form.Item label="Session Token（临时凭据必填）">
        <Input.Password
          v-model:value="credentials.sessionToken" aria-label="Session Token"
          autocomplete="new-password" :visibility-toggle="false" :maxlength="16384"
        />
      </Form.Item>
      <p class="mb-0 text-sm text-gray-500">
        保存时校验 AWS 身份。仅查看实例需要 lightsail:GetInstances 权限。
        <a href="https://github.com/shiyi-log/fuwu/blob/main/docs/AWS_ACCOUNTS.md"
          target="_blank" rel="noopener noreferrer">查看创建和部署所需权限</a>
      </p>
      <Alert v-if="error" class="mt-3" type="error" :message="error" show-icon />
    </Form>
  </Modal>
</template>
