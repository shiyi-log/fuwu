<script setup lang="ts">
import type { AwsAccount } from '#/api/aws-accounts';

import { computed, onActivated, onDeactivated, onScopeDispose, ref, shallowRef, watch } from 'vue';

import { useAccess } from '@vben/access';
import { Page } from '@vben/common-ui';
import { useUserStore } from '@vben/stores';

import { Alert, Button, Card, message, Modal, Spin, Tag } from 'ant-design-vue';

import { getAwsAccountsApi, removeAwsAccountApi, verifyAwsAccountApi } from '#/api';
import { awsErrorText } from '#/api/aws-errors';

import AccountEditor from './AccountEditor.vue';
import LightsailInstances from './LightsailInstances.vue';

const { hasAccessByCodes } = useAccess();
const user = useUserStore();
const active = ref(true);
const operator = computed(() =>
  active.value && hasAccessByCodes(['aws.accounts.manage']) ? user.userInfo?.userId : undefined,
);
const canImport = computed(() =>
  hasAccessByCodes(['aws.accounts.manage']) &&
  hasAccessByCodes(['release.storage.read']) &&
  hasAccessByCodes(['release.storage.deploy']),
);
const secure = window.location.protocol === 'https:' ||
  ['localhost', '127.0.0.1', '[::1]'].includes(window.location.hostname);
const accounts = shallowRef<AwsAccount[]>([]);
const regions = shallowRef<string[]>([]);
const editing = shallowRef<AwsAccount>();
const inspecting = shallowRef<AwsAccount>();
const removing = shallowRef<AwsAccount>();
const editorOpen = ref(false);
const loading = ref(false);
const verifying = ref('');
const deleting = ref(false);
const busy = computed(() => loading.value || !!verifying.value || deleting.value);
const error = ref('');
const deleteError = ref('');
let sequence = 0;

function formatTime(time: string) {
  const date = new Date(time);
  return Number.isNaN(date.valueOf()) ? '—' : date.toLocaleString('zh-CN', { hour12: false });
}

async function refresh() {
  if (!operator.value || !secure || busy.value) return;
  const version = ++sequence;
  loading.value = true;
  error.value = '';
  try {
    const data = await getAwsAccountsApi();
    if (version !== sequence) return;
    accounts.value = data.items;
    regions.value = data.regions;
  } catch (cause) {
    if (version !== sequence) return;
    accounts.value = [];
    regions.value = [];
    error.value = awsErrorText(cause, '账号列表加载失败，请刷新重试。');
  } finally {
    if (version === sequence) loading.value = false;
  }
}

function openEditor(account?: AwsAccount) {
  editing.value = account;
  editorOpen.value = true;
}

function saved(account: AwsAccount) {
  editorOpen.value = false;
  error.value = '';
  accounts.value = editing.value
    ? accounts.value.map((item) => item.id === account.id ? account : item)
    : [account, ...accounts.value];
  message.success('AWS 身份验证通过，账号已保存。');
}

async function verify(account: AwsAccount) {
  if (!operator.value || busy.value) return;
  const version = sequence;
  verifying.value = account.id;
  error.value = '';
  try {
    const updated = await verifyAwsAccountApi(account.id);
    if (version !== sequence) return;
    accounts.value = accounts.value.map((item) => item.id === updated.id ? updated : item);
    message.success(`${account.name} 的 AWS 身份验证通过。`);
  } catch (cause) {
    if (version === sequence) error.value = `${account.name} · ${awsErrorText(cause, '验证失败，请稍后重试。')}`;
  } finally {
    if (version === sequence) verifying.value = '';
  }
}

async function remove() {
  const account = removing.value;
  if (!operator.value || !account || busy.value) return;
  const version = sequence;
  deleting.value = true;
  deleteError.value = '';
  try {
    await removeAwsAccountApi(account.id);
    if (version !== sequence) return;
    accounts.value = accounts.value.filter((item) => item.id !== account.id);
    removing.value = undefined;
    error.value = '';
    message.success('已移除 Fuwu 中的 AWS 账号配置。');
  } catch (cause) {
    if (version === sequence) deleteError.value = awsErrorText(cause, '移除失败，请刷新列表确认账号状态。');
  } finally {
    if (version === sequence) deleting.value = false;
  }
}

onDeactivated(() => { active.value = false; });
onActivated(() => { active.value = true; });
onScopeDispose(() => { ++sequence; });
watch(operator, () => {
  // 账号切换或离开缓存页面时清空上一个操作者的配置和弹窗。
  ++sequence;
  loading.value = deleting.value = editorOpen.value = false;
  inspecting.value = editing.value = removing.value = undefined;
  error.value = deleteError.value = verifying.value = '';
  accounts.value = [];
  regions.value = [];
  void refresh();
}, { immediate: true, flush: 'sync' });
</script>

<template>
  <Page title="AWS 账号" description="管理 AWS 身份，按区域查看 Lightsail 实例">
    <Alert v-if="!operator" show-icon type="warning" message="需要 AWS 账号管理权限。" />
    <Alert v-else-if="!secure" show-icon type="warning" message="请通过 HTTPS 或本机连接管理 AWS 账号。" />
    <div v-else class="fw-stack">
      <Card>
        <div class="fw-toolbar items-start">
          <div class="min-w-0">
            <div class="text-base font-semibold">身份与区域</div>
            <p class="fw-muted mb-0 mt-1 max-w-3xl text-sm">
              账号保存前会通过 AWS STS 验证身份。账号凭据单独保存，不会更改对象存储设置或 SSH 部署目标。
            </p>
          </div>
          <div class="flex shrink-0 flex-wrap gap-2">
            <Button :loading="loading" :disabled="busy" @click="refresh">刷新列表</Button>
            <Button type="primary" :disabled="busy || !regions.length" @click="openEditor()">添加 AWS 账号</Button>
          </div>
        </div>
        <div class="aws-console__facts fw-muted mt-4 text-xs">
          <span>账号 {{ accounts.length }}</span>
          <span>可用区域 {{ regions.length }}</span>
          <span>导入目标或新建实例需要 AWS 账号管理、发行读取和服务器部署三项权限</span>
        </div>
      </Card>

      <Alert v-if="error" class="mb-3" type="error" show-icon :message="error" />
      <Spin :spinning="loading">
        <div class="fw-stack">
          <Card title="已登记的 AWS 身份">
            <div v-if="!loading && !error && !accounts.length" class="aws-console__empty rounded-lg border border-dashed p-10 text-center">
              <div class="font-medium">还没有添加 AWS 账号</div>
              <div class="fw-muted mt-2 text-sm">
                准备访问密钥和默认区域。读取实例需要 lightsail:GetInstances 权限。
              </div>
            </div>
            <div v-else class="aws-console__list">
              <article v-for="account in accounts" :key="account.id" class="aws-account-row">
                <div class="min-w-0 flex-1 basis-72">
                  <div class="flex flex-wrap items-center gap-2">
                    <strong class="break-all">{{ account.name }}</strong>
                    <Tag color="blue">{{ account.temporary ? '临时凭据' : '长期凭据' }}</Tag>
                  </div>
                  <div class="mt-2 font-mono text-sm">{{ account.accountId }}</div>
                  <div class="fw-muted mt-1 break-all font-mono text-xs">{{ account.arn }}</div>
                </div>
                <div class="min-w-52 text-sm">
                  <div>默认区域 {{ account.region }}</div>
                  <div class="fw-muted mt-1 text-xs">上次验证通过 {{ formatTime(account.verifiedAt) }}</div>
                </div>
                <div class="aws-account-row__actions flex flex-wrap gap-2">
                  <Button :disabled="busy" @click="inspecting = account">查看 Lightsail 实例</Button>
                  <Button :disabled="busy" :loading="verifying === account.id" @click="verify(account)">验证身份</Button>
                  <Button :disabled="busy" @click="openEditor(account)">编辑</Button>
                  <Button danger :disabled="busy" @click="deleteError = ''; removing = account">移除</Button>
                </div>
              </article>
            </div>
          </Card>
          <Alert
            v-if="canImport"
            type="warning"
            show-icon
            message="计费边界"
            description="创建 Lightsail 服务器会向 AWS 提交计费资源。移除 Fuwu 中的账号或部署目标不会删除实例，也不会停止 AWS 计费。结果不明确时先刷新实例并核对 AWS 账号、区域和名称，避免重复创建。"
          />
          <Card title="操作说明">
            <div class="grid grid-cols-1 gap-4 md:grid-cols-3">
              <div>
                <div class="font-medium">1. 验证身份</div>
                <p class="fw-muted mb-0 mt-1 text-sm">添加账号时输入完整凭据。编辑时可全部留空以继续使用原凭据，Fuwu 只在服务端保存并验证，不在页面回显。</p>
              </div>
              <div>
                <div class="font-medium">2. 查看实例</div>
                <p v-if="canImport" class="fw-muted mb-0 mt-1 text-sm">按账号和区域读取 Lightsail 实例。若要导入已有主机，请切换到「全部云实例」。</p>
                <p v-else class="fw-muted mb-0 mt-1 text-sm">按账号和区域查看 Lightsail 实例。当前账号只能查看实例。</p>
              </div>
              <div>
                <div class="font-medium">3. {{ canImport ? '导入后部署' : '权限边界' }}</div>
                <p class="fw-muted mb-0 mt-1 text-sm">{{ canImport ? '导入时验证 SSH 并登记目标，随后选择已发布版本和制品，确认后才请求部署。' : '如需导入目标或新建实例，请向管理员申请发行读取和服务器部署权限。' }}</p>
              </div>
            </div>
          </Card>
        </div>
      </Spin>

      <AccountEditor
        v-if="editorOpen"
        :account="editing"
        :regions="regions"
        @close="editorOpen = false"
        @saved="saved"
      />
      <LightsailInstances
        v-if="inspecting"
        :account="inspecting"
        :accounts="accounts"
        :regions="regions"
        @close="inspecting = undefined"
      />
      <Modal
        v-if="removing"
        open
        title="移除 AWS 账号"
        ok-text="确认移除"
        cancel-text="取消"
        :ok-button-props="{ danger: true }"
        :confirm-loading="deleting"
        :cancel-button-props="{ disabled: deleting }"
        :closable="!deleting"
        :mask-closable="false"
        @ok="remove"
        @cancel="!deleting && (removing = undefined)"
      >
        <p class="break-all">确认移除「{{ removing.name }}」（{{ removing.accountId }}）及其在 Fuwu 保存的凭据？</p>
        <p>AWS 账号、访问密钥和 Lightsail 实例不受影响。</p>
        <Alert v-if="deleteError" :message="deleteError" type="error" show-icon />
      </Modal>
    </div>
  </Page>
</template>

<style scoped>
.aws-console__facts {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 20px;
}

.aws-console__list {
  display: grid;
}

.aws-account-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 18px 0;
  border-top: 1px solid hsl(var(--border));
}

.aws-account-row:first-child {
  padding-top: 0;
  border-top: 0;
}

.aws-account-row__actions {
  justify-content: flex-end;
}

.aws-console__empty {
  border-color: hsl(var(--border));
  background: hsl(var(--muted) / 0.25);
}

@media (max-width: 760px) {
  .aws-account-row__actions {
    justify-content: flex-start;
    width: 100%;
  }
}
</style>
