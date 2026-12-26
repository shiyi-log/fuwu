<script setup lang="ts">
import type { SystemSettings, SystemSettingsUpdate } from '#/api/platform';

import { computed, reactive, shallowRef } from 'vue';
import { useRouter } from 'vue-router';

import { Button, Card, Descriptions, Form, Input, InputNumber, message, Select } from 'ant-design-vue';

import { updateSystemSettingsApi } from '#/api';

const props = defineProps<{ settings: SystemSettings; canManage: boolean }>();
const router = useRouter();
// 父页重新读取配置时会先卸载表单。同账号切换分区只改变可见性，保留未保存的输入。
const { appName, defaultChannel, logRetentionDays, timezone } = props.settings;
const model = reactive<SystemSettingsUpdate>({ appName, timezone, defaultChannel, logRetentionDays });
const saving = shallowRef(false);
const labels: Record<string, string> = {
  provider: '对象存储类型', bucket: 'Bucket', region: '区域', prefix: '对象前缀',
  publicReadMode: '公共读取方式', repository: '数据库', singleInstance: '单实例模式',
};
const metadata = computed(() => Object.entries(props.settings.readOnly).filter(([key]) => key !== 'version'));

async function save() {
  if (!props.canManage || saving.value) return;
  if (!model.appName.trim() || !model.timezone.trim() || !Number.isInteger(model.logRetentionDays) ||
    model.logRetentionDays < 7 || model.logRetentionDays > 3650) {
    message.warning('请填写名称、有效时区和 7–3650 天的日志保留期');
    return;
  }
  saving.value = true;
  const fields = { ...model, appName: model.appName.trim(), timezone: model.timezone.trim() };
  try {
    await updateSystemSettingsApi(fields);
    Object.assign(model, fields);
    message.success('通用配置已保存');
  } catch {
    // 请求层统一显示安全错误，保留可修正的非敏感输入。
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <div class="grid grid-cols-1 items-start gap-4 xl:grid-cols-2">
    <Card :title="canManage ? '通用配置' : '通用配置（只读）'">
      <Form v-if="canManage" layout="vertical" :disabled="saving">
        <Form.Item label="服务名称" required>
          <Input v-model:value="model.appName" aria-label="服务名称" :maxlength="64" />
        </Form.Item>
        <Form.Item label="时区" required>
          <Input v-model:value="model.timezone" aria-label="时区" placeholder="Asia/Shanghai" />
        </Form.Item>
        <Form.Item label="默认发行频道">
          <Select v-model:value="model.defaultChannel" aria-label="默认发行频道"
            :options="[{ value: 'stable', label: '稳定版 · stable' }, { value: 'beta', label: '测试版 · beta' }]" />
        </Form.Item>
        <Form.Item label="运营日志保留天数" extra="7–3650 天，仅影响运营日志，不会删除发行审计。">
          <InputNumber v-model:value="model.logRetentionDays" aria-label="运营日志保留天数" :min="7" :max="3650" :precision="0" />
        </Form.Item>
        <Button type="primary" :loading="saving" @click="save">保存通用配置</Button>
      </Form>
      <Descriptions v-else :column="1">
        <Descriptions.Item label="服务名称">{{ model.appName }}</Descriptions.Item>
        <Descriptions.Item label="时区">{{ model.timezone }}</Descriptions.Item>
        <Descriptions.Item label="默认发行频道">{{ model.defaultChannel }}</Descriptions.Item>
        <Descriptions.Item label="运营日志保留天数">{{ model.logRetentionDays }} 天</Descriptions.Item>
      </Descriptions>
    </Card>
    <Card title="只读运行信息">
      <Descriptions :column="1" size="small" bordered>
        <Descriptions.Item label="服务版本">{{ settings.version || '—' }}</Descriptions.Item>
        <Descriptions.Item v-for="[key, value] in metadata" :key="key" :label="labels[key] || key">
          <span class="break-all">{{ typeof value === 'boolean' ? value ? '是' : '否' : value ?? '—' }}</span>
        </Descriptions.Item>
      </Descriptions>
      <Button v-if="canManage" class="mt-4" @click="router.push({ name: 'RuntimeStatus' })">查看运行状态</Button>
    </Card>
  </div>
</template>
