<script setup lang="ts">
import type { GithubAuthorization, ObjectStorageSettings, SystemSettingsUpdate } from '#/api/platform';
import { computed, onBeforeUnmount, onMounted, reactive, ref, shallowRef } from 'vue';
import { useRouter } from 'vue-router';
import { useAccess } from '@vben/access';
import { Page } from '@vben/common-ui';
import { Alert, Button, Card, Descriptions, Form, Input, InputNumber, message, Select, Space, Spin, Tag } from 'ant-design-vue';
import { authorizeGithubApi, checkGithubAuthorizationApi, getGithubAuthorizationApi, getSystemSettingsApi, revokeGithubAuthorizationApi, updateObjectStorageSettingsApi, updateSystemSettingsApi } from '#/api';
import { storageErrorText } from '#/api/storage-errors';

const { hasAccessByCodes } = useAccess();
const router = useRouter();
const canManage = computed(() => hasAccessByCodes(['settings.manage']));
const loading = ref(false); const saving = ref(false); const error = ref('');
const settingsReady = ref(false);
const storageSaving = ref(false);
const storageError = shallowRef('');
const model = reactive<SystemSettingsUpdate>({
  appName: 'fuwu',
  defaultChannel: 'stable',
  logRetentionDays: 90,
  timezone: 'Asia/Shanghai',
});
const version = ref('unknown');
const metadata = ref<Record<string, boolean | null | number | string>>({});
const storage = reactive<ObjectStorageSettings>({ bucket: '', region: '', endpoint: '', prefix: '', credentialsConfigured: false, credentialSource: '' });
const credentials = reactive({ accessKeyId: '', secretAccessKey: '', sessionToken: '' });
const github = ref<GithubAuthorization>(); const githubToken = ref(''); const githubSaving = ref(false); const githubCheckSaving = ref(false);
const labels: Record<string, string> = { version: '服务版本', provider: '对象存储 Provider', publicReadMode: '公共读取方式', repository: '数据 Repository', singleInstance: '单实例模式' };
const canSubmitCredentials = computed(() => {
  if (typeof window === 'undefined') return false;
  return window.location.protocol === 'https:' || ['localhost', '127.0.0.1'].includes(window.location.hostname);
});
const hasCredentialInput = computed(() => Object.values(credentials).some(Boolean));
const requiresMigration = computed(() => storage.destinationLocked && metadata.value.provider === 'MemoryObjectStore');
const unsupportedAwsTarget = computed(() => {
  if (storage.region.trim().toLowerCase().startsWith('cn-')) return true;
  const endpoint = storage.endpoint.trim();
  if (!endpoint) return false;
  try {
    // 只检查主机名，兼容服务的路径和桶名前缀不代表区域。
    const host = new URL(endpoint.includes('://') ? endpoint : `https://${endpoint}`).hostname.toLowerCase().replace(/\.+$/, '');
    return /(?:^|\.)(?:amazonaws|amazonwebservices)\.com\.cn$/.test(host)
      || /(?:^|[.-])cn-[\da-z-]+\.(?:amazonaws\.com|api\.aws)$/.test(host);
  } catch {
    return false;
  }
});
const formDisabled = computed(() => !canManage.value || !settingsReady.value || !canSubmitCredentials.value || storageSaving.value || requiresMigration.value);
const destinationDisabled = computed(() => formDisabled.value || storage.destinationLocked);
const storageDisabled = computed(() => formDisabled.value || unsupportedAwsTarget.value);
const endpointError = computed(() => {
  const endpoint = storage.endpoint.trim().toLowerCase();
  if (!endpoint || storage.destinationLocked) return '';
  const host = endpoint.replace(/^https:\/\//, '').replace(/\/+$/, '');
  if (host === `${storage.bucket.trim()}.s3.${storage.region.trim()}.amazonaws.com`) {
    return '请清空 Endpoint，Bucket 已单独填写，AWS S3 地址将按区域生成。';
  }
  return endpoint.startsWith('https://') ? '' : '请将 AWS S3 的 Endpoint 留空，或填写管理员允许的完整 HTTPS 地址。';
});

function applyStorage(data: ObjectStorageSettings) {
  Object.assign(storage, data);
  // 保留已锁定的目标原值。未锁定时用空值代表默认地址，避免切换区域后仍提交旧域名。
  if (!storage.destinationLocked && storage.endpoint === `https://s3.${storage.region}.amazonaws.com`) {
    storage.endpoint = '';
  }
}

function clearCredentials() {
  credentials.accessKeyId = '';
  credentials.secretAccessKey = '';
  credentials.sessionToken = '';
}

async function load() {
  loading.value = true;
  settingsReady.value = false;
  github.value = undefined;
  error.value = '';
  try {
    const data = await getSystemSettingsApi();
    Object.assign(model, { appName: data.appName, timezone: data.timezone, defaultChannel: data.defaultChannel, logRetentionDays: data.logRetentionDays });
    version.value = data.version;
    metadata.value = { ...data.readOnly };
    delete metadata.value.version;
    applyStorage(data.storage);
    storageError.value = '';
    if (requiresMigration.value) clearCredentials();
    settingsReady.value = true;
    if (canManage.value) github.value = await getGithubAuthorizationApi();
  }
  catch {
    error.value = settingsReady.value
      ? 'GitHub 授权状态读取失败，仍可管理对象存储。'
      : '系统设置加载失败，请重新登录后重试。';
  }
  finally { loading.value = false; }
}
async function save() {
  if (!model.appName.trim() || !model.timezone.trim() || model.logRetentionDays < 7 || model.logRetentionDays > 3650) { message.warning('请填写名称、有效时区和 7–3650 天的日志保留期'); return; }
  saving.value = true;
  try { await updateSystemSettingsApi({ ...model, appName: model.appName.trim(), timezone: model.timezone.trim() }); message.success('系统设置已保存'); await load(); }
  catch { /* Shared client handles safe errors. */ }
  finally { saving.value = false; }
}

async function saveStorage() {
  if (storageDisabled.value || endpointError.value) return;
  storageError.value = '';
  if (!storage.bucket.trim() || !storage.region.trim() || !storage.prefix.trim()) {
    storageError.value = '请填写 Bucket、区域和对象前缀。';
    return;
  }
  if (hasCredentialInput.value && (!credentials.accessKeyId.trim() || !credentials.secretAccessKey)) {
    storageError.value = '更新凭据时，Access Key ID 和 Secret Access Key 必须同时填写。';
    return;
  }
  storageSaving.value = true;
  try {
    const result = await updateObjectStorageSettingsApi({
      bucket: storage.bucket.trim(),
      region: storage.region.trim(),
      endpoint: storage.endpoint.trim(),
      prefix: storage.prefix.trim(),
      accessKeyId: credentials.accessKeyId,
      secretAccessKey: credentials.secretAccessKey,
      sessionToken: credentials.sessionToken,
    });
    metadata.value.provider = 'S3ObjectStore';
    applyStorage(result);
    message.success('对象存储设置已保存；凭据不会回显。');
  } catch (cause) {
    storageError.value = storageErrorText(cause);
  } finally {
    clearCredentials();
    storageSaving.value = false;
  }
}

async function saveGithub() {
  if (!githubToken.value.trim()) { message.warning('请输入 GitHub 访问令牌'); return; }
  githubSaving.value = true;
  try { github.value = await authorizeGithubApi(githubToken.value.trim()); githubToken.value = ''; message.success('GitHub 账号已授权，令牌仅保存在服务端受保护文件中'); }
  catch { /* Shared client displays safe server errors. */ }
  finally { githubSaving.value = false; }
}
async function revokeGithub() {
  githubSaving.value = true;
  try { github.value = await revokeGithubAuthorizationApi(); message.success('GitHub 授权已撤销'); }
  catch { /* Shared client displays safe server errors. */ }
  finally { githubSaving.value = false; }
}
async function checkGithub() {
  githubCheckSaving.value = true;
  try { github.value = await checkGithubAuthorizationApi(); message.success('GitHub 仓库读取权限检查完成'); }
  catch { /* Shared client reports only the server's fixed safe error. */ }
  finally { githubCheckSaving.value = false; }
}

onMounted(load);
onBeforeUnmount(clearCredentials);
</script>
<template>
  <Page title="系统设置" description="管理服务通用配置与只读运行信息">
    <Card v-if="hasAccessByCodes(['aws.accounts.manage'])" class="mb-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div class="font-medium">AWS 账号</div>
          <div class="mt-1 text-sm text-gray-500">验证 AWS 身份并按区域查看 Lightsail 实例。账号凭据与下方的 S3 存储配置相互独立。</div>
        </div>
        <Button @click="router.push({ name: 'AwsAccounts' })">管理 AWS 账号</Button>
      </div>
    </Card>
    <Alert v-if="error" :message="error" type="error" show-icon class="mb-4" />
    <Spin :spinning="loading"><div class="grid grid-cols-1 gap-4 xl:grid-cols-2"><Card title="通用配置"><Form layout="vertical"><Form.Item label="服务名称" required><Input v-model:value="model.appName" :disabled="!canManage" :maxlength="64" /></Form.Item><Form.Item label="时区" required><Input v-model:value="model.timezone" :disabled="!canManage" placeholder="Asia/Shanghai" /></Form.Item><Form.Item label="默认发行频道"><Select v-model:value="model.defaultChannel" :disabled="!canManage" :options="[{ value: 'stable', label: 'stable' }, { value: 'beta', label: 'beta' }]" /></Form.Item><Form.Item label="运营日志保留天数"><InputNumber v-model:value="model.logRetentionDays" :disabled="!canManage" :min="7" :max="3650" :precision="0" /></Form.Item><Alert message="保留期只应用于运营日志，不会删除不可变的发行审计。" show-icon type="info" class="mb-4" /><Button v-if="canManage" type="primary" :loading="saving" :disabled="!settingsReady" @click="save">保存设置</Button></Form></Card><Card title="只读运行信息"><Descriptions :column="1" bordered><Descriptions.Item label="服务版本">{{ version }}</Descriptions.Item><Descriptions.Item v-for="(value, key) in metadata" :key="key" :label="labels[key] || key">{{ typeof value === 'boolean' ? value ? '是' : '否' : value ?? '—' }}</Descriptions.Item></Descriptions></Card>
      <Card v-if="canManage" title="GitHub 账号授权" class="xl:col-span-2">
        <div class="mb-3 text-sm text-gray-500">授权全局 GitHub 账号后，远端发行下载可以读取 GitHub 仓库的私有 Release。令牌只会发送到服务端并保存在受保护文件中。</div>
        <div class="mb-3 flex flex-wrap items-center gap-2">
          <Tag :color="github?.authorized ? 'green' : 'default'">{{ !github ? '未读取' : github.authorized ? `已授权：${github.login}` : '未授权' }}</Tag>
          <Tag :color="github?.authorized ? 'blue' : 'default'">{{ !github ? '未读取' : github.authorized ? 'Token 已配置（掩码）' : 'Token 未配置' }}</Tag>
          <span v-if="github?.authorizedAt" class="text-xs text-gray-400">{{ github.authorizedAt }}</span>
        </div>
        <div v-if="github?.permissionCheck" class="mb-3 flex flex-wrap items-center gap-2 text-sm">
          <Tag color="green">可读取：{{ github.permissionCheck.repository }}</Tag>
          <Tag :color="github.permissionCheck.readOnly ? 'blue' : 'orange'">{{ github.permissionCheck.readOnly ? '账号仓库权限为只读' : '账号对仓库有写入权限（读取已验证）' }}</Tag>
          <Button type="link" :loading="githubCheckSaving" @click="checkGithub">重新检查仓库权限</Button>
        </div>
        <Form layout="vertical">
          <Form.Item label="GitHub Personal Access Token">
            <Input.Password v-model:value="githubToken" :maxlength="512" autocomplete="new-password" placeholder="仅用于校验和远端下载，不会回显" />
            <div class="mt-1 text-xs text-gray-400">{{ !github ? '尚未读取 GitHub 授权状态。' : github.authorized ? '当前 Token 已配置（掩码）；输入框保持为空。重新输入只用于轮换 Token。' : '当前尚未配置 Token。' }}</div>
          </Form.Item>
          <Space>
            <Button type="primary" :loading="githubSaving" @click="saveGithub">授权账号</Button>
            <Button type="link" href="https://github.com/settings/personal-access-tokens/new" target="_blank" rel="noopener noreferrer">获取 GitHub Token</Button>
            <Button v-if="github?.authorized" type="default" :loading="githubCheckSaving" @click="checkGithub">检查仓库权限</Button>
            <Button v-if="github?.authorized" danger :loading="githubSaving" @click="revokeGithub">撤销授权</Button>
          </Space>
        </Form>
      </Card>
      <Card title="对象存储配置" class="xl:col-span-2">
        <Alert v-if="unsupportedAwsTarget" class="mb-4" message="暂不支持 AWS 中国区对象存储，请检查区域和 Endpoint。" show-icon type="warning" />
        <Alert v-else-if="requiresMigration" class="mb-4" message="当前使用内存存储，已有发行记录，存储目标已锁定。请先迁移并校验已有发行文件，再切换到 S3。" show-icon type="warning" />
        <Alert v-else-if="storage.destinationLocked" class="mb-4" message="已有发行记录，存储目标已锁定。可以更新当前目标的访问凭据。" show-icon type="info" />
        <Alert v-if="!canSubmitCredentials" class="mb-4" message="请通过 HTTPS 或 localhost 页面保存对象存储设置。" show-icon type="warning" />
        <Form layout="vertical">
          <div class="grid grid-cols-1 gap-x-4 md:grid-cols-2 xl:grid-cols-4">
            <Form.Item label="Bucket" required><Input v-model:value="storage.bucket" :disabled="destinationDisabled" autocomplete="off" /></Form.Item>
            <Form.Item label="区域" required><Input v-model:value="storage.region" :disabled="destinationDisabled" autocomplete="off" placeholder="ap-southeast-1" /></Form.Item>
            <Form.Item label="S3 兼容 Endpoint">
              <Input v-model:value="storage.endpoint" :disabled="destinationDisabled" autocomplete="off" placeholder="留空使用 AWS S3 默认地址" />
              <div v-if="!storage.destinationLocked" class="mt-1 text-xs text-gray-500">使用 AWS S3 时留空。自定义服务请填写获准使用的 HTTPS 地址。</div>
            </Form.Item>
            <Form.Item label="对象前缀" required><Input v-model:value="storage.prefix" :disabled="destinationDisabled" autocomplete="off" placeholder="releases" /></Form.Item>
          </div>
          <div class="mb-3 flex flex-wrap items-center gap-2 text-sm">
            <Tag :color="storage.credentialsConfigured ? 'green' : 'default'">{{ !settingsReady ? '未读取' : storage.credentialsConfigured ? '凭据已配置（掩码）' : '凭据未配置' }}</Tag>
            <span v-if="storage.credentialSource" class="text-gray-500">来源：{{ storage.credentialSource }}</span>
            <span v-if="canManage" class="text-gray-500">Access Key ID：{{ !settingsReady ? '未读取' : storage.credentialsConfigured ? '已配置（掩码）' : '未配置' }}</span>
            <span v-if="canManage" class="text-gray-500">Secret Access Key：{{ !settingsReady ? '未读取' : storage.secretAccessKeyConfigured ? '已配置（掩码）' : '未配置' }}</span>
            <span v-if="canManage" class="text-gray-500">Session Token：{{ !settingsReady ? '未读取' : storage.sessionTokenConfigured ? '已配置（掩码）' : '未配置（可选）' }}</span>
            <span class="text-gray-500">已保存的凭据不会回显。提交后输入框将清空。</span>
          </div>
          <div class="grid grid-cols-1 gap-x-4 md:grid-cols-3">
            <Form.Item label="Access Key ID"><Input v-model:value="credentials.accessKeyId" :disabled="storageDisabled" autocomplete="off" /></Form.Item>
            <Form.Item label="Secret Access Key"><Input.Password v-model:value="credentials.secretAccessKey" :disabled="storageDisabled" autocomplete="new-password" /></Form.Item>
            <Form.Item label="Session Token（可选）"><Input.Password v-model:value="credentials.sessionToken" :disabled="storageDisabled" autocomplete="new-password" /></Form.Item>
          </div>
          <Alert v-if="!unsupportedAwsTarget && (endpointError || storageError)" class="mb-3" type="error" show-icon :message="endpointError || storageError" />
          <Button v-if="canManage" type="primary" :loading="storageSaving" :disabled="storageDisabled || !!endpointError" @click="saveStorage">保存对象存储设置</Button>
        </Form>
      </Card>
    </div></Spin>
  </Page>
</template>
