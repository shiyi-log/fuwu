<script setup lang="ts">
import type { AwsAccount, LightsailInstance } from '#/api/aws-accounts';

import { computed, ref, shallowRef, watch } from 'vue';

import { useAccess } from '@vben/access';

import { Alert, Button, Drawer, message, Select, Table, Tag } from 'ant-design-vue';

import { getLightsailInstancesApi } from '#/api';
import { awsErrorText } from '#/api/aws-errors';

import LightsailCreate from './LightsailCreate.vue';
import LightsailImport from './LightsailImport.vue';

const props = defineProps<{ account: AwsAccount; accounts: AwsAccount[]; regions: string[] }>();
defineEmits<{ close: [] }>();

const { hasAccessByCodes } = useAccess();
const canImport = computed(() =>
  hasAccessByCodes(['aws.accounts.manage']) &&
  hasAccessByCodes(['release.storage.read']) &&
  hasAccessByCodes(['release.storage.deploy']),
);
const accountId = ref(props.account.id);
const selectedAccount = computed(() => props.accounts.find((item) => item.id === accountId.value));
const selectedInstance = shallowRef<LightsailInstance>();
const creating = ref(false);
const readyOnly = ref(true);
const region = ref(props.account.region);
const refresh = ref(0);
const loading = ref(false);
const error = ref('');
const instances = shallowRef<LightsailInstance[]>([]);
const rows = computed(() => instances.value
  .filter((item) => !canImport.value || !readyOnly.value || item.loginReady)
  .map((instance) => ({ ...instance, unavailable: unavailableReason(instance) })));
const accountOptions = computed(() => props.accounts.map((account) => ({
  label: `${account.name} · ${account.accountId}`, value: account.id,
})));
const columns = computed(() => [
  { title: '实例名称', key: 'name', width: 180 },
  { title: '状态', key: 'state', width: 100 },
  { title: '可用区', key: 'availabilityZone', width: 148 },
  { title: '公网 IP / 私网 IP', key: 'address', width: 160 },
  { title: '镜像 / 套餐', key: 'image', width: 170 },
  ...(canImport.value ? [{ title: '部署', key: 'deploy', width: 144, fixed: 'right' as const }] : []),
]);
const labels: Record<string, string> = {
  pending: '创建中', running: '运行中', starting: '启动中',
  stopped: '已停止', stopping: '停止中', terminated: '已终止',
};

function selectAccount(id: unknown) {
  const account = props.accounts.find((item) => item.id === id);
  if (account) {
    accountId.value = account.id;
    region.value = account.region;
  }
}

function unavailableReason(instance: LightsailInstance) {
  if (instance.state !== 'running') return '实例未运行';
  if (/windows/i.test(`${instance.blueprintName} ${instance.bundleId}`)) return '仅支持 Linux';
  if (!/^\d{1,3}(\.\d{1,3}){3}$/.test(instance.publicIpAddress)) return '缺少公网 IPv4';
  if (instance.managed && !instance.loginReady) return 'SSH 尚未就绪';
  if (instance.managed && (!instance.project || !['stable', 'beta'].includes(instance.channel ?? ''))) {
    return '项目或渠道不可用';
  }
  if (!/^[a-f0-9]{64}$/.test(instance.instanceRef ?? '')) return '实例信息无效，请刷新';
  return '';
}

function serverCreated() {
  creating.value = false;
  readyOnly.value = false;
  message.success('已提交创建请求。服务器启动和配置需要几分钟，请刷新实例查看状态。');
  refresh.value++;
}

watch([canImport, accountId, region, refresh], () => {
  selectedInstance.value = undefined;
  creating.value = false;
});

watch([accountId, region, refresh], async ([id, selectedRegion], _, onCleanup) => {
  // 只展示当前账号和区域的完整结果，忽略切换前尚未返回的查询。
  let current = true;
  onCleanup(() => { current = false; });
  instances.value = [];
  loading.value = true;
  error.value = '';
  try {
    const result = await getLightsailInstancesApi(id, selectedRegion);
    if (current) instances.value = result;
  } catch (cause) {
    if (current) error.value = awsErrorText(cause, '实例查询失败，请稍后刷新重试。');
  } finally {
    if (current) loading.value = false;
  }
}, { immediate: true });
</script>

<template>
  <Drawer open title="Lightsail 实例与部署目标" :width="canImport ? 'min(100vw, 1024px)' : 'min(100vw, 960px)'" @close="$emit('close')">
    <div class="fw-stack">
      <div class="fw-toolbar items-end">
        <div class="min-w-0 grow basis-60">
          <div class="mb-1">AWS 账号</div>
          <Select
            class="w-full" aria-label="AWS 账号" :value="accountId"
            :options="accountOptions" show-search option-filter-prop="label"
            @update:value="selectAccount"
          />
        </div>
        <div class="grow basis-48">
          <div class="mb-1">区域</div>
          <Select
            v-model:value="region" class="w-full" aria-label="区域" show-search
            :options="regions.map((value) => ({ value, label: value }))"
          />
        </div>
        <Button :loading="loading" @click="refresh++">刷新实例</Button>
        <Button v-if="canImport" type="primary" @click="creating = true">创建服务器</Button>
      </div>
      <Alert
        v-if="!canImport"
        type="info"
        show-icon
        message="当前仅可查看 AWS 云实例"
        description="导入目标或新建实例还需发行读取和服务器部署权限。"
      />
      <div v-if="canImport">
        <div class="mb-2 flex flex-wrap gap-2">
          <Button :type="readyOnly ? 'primary' : 'default'" :aria-pressed="readyOnly" @click="readyOnly = true">可登录服务器</Button>
          <Button :type="!readyOnly ? 'primary' : 'default'" :aria-pressed="!readyOnly" @click="readyOnly = false">全部云实例</Button>
        </div>
        <p class="fw-muted mb-0 text-sm">
          {{ readyOnly ? '查看 SSH 已就绪的服务器。导入已有主机，请切换至「全部云实例」。' :
            '可导入有公网 IPv4 的运行中 Linux 实例。导入后选择发行版本，确认后才会部署。' }}
        </p>
      </div>
      <Alert v-if="error" type="error" :message="error" show-icon />
      <div v-else-if="!loading && !rows.length" class="fw-muted py-8 text-center">
        {{ instances.length ? '该区域暂无可登录服务器' : '该区域暂无 Lightsail 实例' }}
      </div>
      <Table
        v-else row-key="name" size="small" :loading="loading" :columns="columns"
        :data-source="rows" :scroll="{ x: canImport ? 902 : 758 }" :pagination="{ pageSize: 10, hideOnSinglePage: true }"
      >
        <template #bodyCell="{ column, record }">
          <div v-if="column.key === 'name'" class="break-all font-medium">{{ record.name }}</div>
          <div v-else-if="column.key === 'state'" class="flex flex-wrap gap-1">
            <Tag :color="record.state === 'running' ? 'green' : 'default'">
              {{ labels[record.state] || record.state || '未知' }}
            </Tag>
            <Tag v-if="canImport && record.loginReady" color="blue">可登录</Tag>
          </div>
          <span v-else-if="column.key === 'availabilityZone'">{{ record.availabilityZone || '—' }}</span>
          <div v-else-if="column.key === 'address'" class="break-all font-mono text-xs">
            <div>{{ record.publicIpAddress || '—' }}</div>
            <div class="fw-muted mt-1">{{ record.privateIpAddress || '—' }}</div>
          </div>
          <div v-else-if="column.key === 'image'" class="break-all">
            <div>{{ record.blueprintName || '—' }}</div>
            <div class="fw-muted mt-1 text-xs">{{ record.bundleId || '—' }}</div>
          </div>
          <template v-else-if="column.key === 'deploy'">
            <span v-if="record.unavailable" class="fw-muted text-xs">{{ record.unavailable }}</span>
            <Button v-else size="small" @click="selectedInstance = record as LightsailInstance">导入部署目标</Button>
          </template>
        </template>
      </Table>
    </div>
  </Drawer>
  <LightsailCreate
    v-if="canImport && selectedAccount && creating"
    :account="selectedAccount"
    :region="region"
    @close="creating = false"
    @created="serverCreated"
  />
  <LightsailImport
    v-if="canImport && selectedAccount && selectedInstance"
    :account="selectedAccount"
    :instance="selectedInstance"
    :region="region"
    @close="selectedInstance = undefined"
    @imported="$emit('close')"
  />
</template>
