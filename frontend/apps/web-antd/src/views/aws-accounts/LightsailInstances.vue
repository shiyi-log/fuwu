<script setup lang="ts">
import type { AwsAccount, LightsailInstance } from '#/api/aws-accounts';

import { computed, ref, shallowRef, watch } from 'vue';

import { Alert, Button, Drawer, Select, Table, Tag } from 'ant-design-vue';

import { getLightsailInstancesApi } from '#/api';
import { awsErrorText } from '#/api/aws-errors';

const props = defineProps<{ account: AwsAccount; accounts: AwsAccount[]; regions: string[] }>();
defineEmits<{ close: [] }>();

const accountId = ref(props.account.id);
const region = ref(props.account.region);
const refresh = ref(0);
const loading = ref(false);
const error = ref('');
const instances = shallowRef<LightsailInstance[]>([]);
const accountOptions = computed(() => props.accounts.map((account) => ({
  label: `${account.name} · ${account.accountId}`, value: account.id,
})));
const columns = [
  { title: '实例名称', key: 'name', width: 180 },
  { title: '状态', key: 'state', width: 100 },
  { title: '可用区', key: 'availabilityZone', width: 148 },
  { title: '公网 IP / 私网 IP', key: 'address', width: 160 },
  { title: '镜像 / 套餐', key: 'image' },
];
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
  <Drawer open title="Lightsail 实例" width="min(100vw, 960px)" @close="$emit('close')">
    <div class="mb-3 flex flex-wrap items-end gap-3">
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
    </div>
    <p class="mb-5 text-sm text-gray-500">此处仅查看实例。使用 SSH 部署时，仍需在 Fuwu 服务端登记目标服务器。</p>
    <Alert v-if="error" type="error" :message="error" show-icon />
    <div v-else-if="!loading && !instances.length" class="py-8 text-center text-gray-500">
      该区域暂无 Lightsail 实例
    </div>
    <Table
      v-else row-key="name" size="small" :loading="loading" :columns="columns"
      :data-source="instances" :scroll="{ x: 790 }" :pagination="{ pageSize: 10, hideOnSinglePage: true }"
    >
      <template #bodyCell="{ column, record }">
        <div v-if="column.key === 'name'" class="break-all font-medium">{{ record.name }}</div>
        <Tag v-else-if="column.key === 'state'" :color="record.state === 'running' ? 'green' : 'default'">
          {{ labels[record.state] || record.state || '未知' }}
        </Tag>
        <span v-else-if="column.key === 'availabilityZone'">{{ record.availabilityZone || '—' }}</span>
        <div v-else-if="column.key === 'address'" class="break-all font-mono text-xs">
          <div>{{ record.publicIpAddress || '—' }}</div>
          <div class="mt-1 text-gray-500">{{ record.privateIpAddress || '—' }}</div>
        </div>
        <div v-else-if="column.key === 'image'" class="break-all">
          <div>{{ record.blueprintName || '—' }}</div>
          <div class="mt-1 text-xs text-gray-500">{{ record.bundleId || '—' }}</div>
        </div>
      </template>
    </Table>
  </Drawer>
</template>
