<script setup lang="ts">
import type { ObjectStorageSettings, SystemSettings } from '#/api/platform';

import { computed, ref, shallowRef, watch } from 'vue';
import { useRouter } from 'vue-router';

import { useAccess } from '@vben/access';
import { Page } from '@vben/common-ui';
import { useUserStore } from '@vben/stores';
import { Alert, Button, Spin } from 'ant-design-vue';

import { getSystemSettingsApi } from '#/api';

import GeneralSettings from './GeneralSettings.vue';
import GithubSettings from './GithubSettings.vue';
import StorageSettings from './StorageSettings.vue';

const { hasAccessByCodes } = useAccess();
const user = useUserStore();
const router = useRouter();
const canManage = computed(() => hasAccessByCodes(['settings.manage']));
const canManageStorage = computed(() => canManage.value && !!user.userInfo?.roles?.some(
  (role) => role === 'superadmin' || role === 'super',
));
const secure = window.location.protocol === 'https:' ||
  ['localhost', '127.0.0.1', '[::1]'].includes(window.location.hostname);
const settings = ref<SystemSettings>();
const section = shallowRef<'general' | 'github' | 'storage'>('general');
const loading = shallowRef(false);
const retry = shallowRef(0);

// 身份或权限变化时重新读取。先卸载旧表单，避免显示上一账号的草稿或授权信息。
watch([() => user.userInfo?.userId, canManage, canManageStorage, retry], async (_, __, onCleanup) => {
  let current = true;
  onCleanup(() => { current = false; });
  settings.value = undefined;
  section.value = 'general';
  loading.value = true;
  try {
    const data = await getSystemSettingsApi();
    if (current) settings.value = data;
  } catch {
    // 错误时不展示未读取的默认配置。
  } finally {
    if (current) loading.value = false;
  }
}, { immediate: true });

function updateStorage(data: ObjectStorageSettings) {
  if (!settings.value) return;
  // 保存接口只返回目标和凭据状态，保留读取接口单独提供的锁定标记。
  settings.value.storage = { destinationLocked: settings.value.storage.destinationLocked, ...data };
  const { bucket, region, prefix } = data;
  Object.assign(settings.value.readOnly, { bucket, region, prefix, provider: 'S3ObjectStore' });
}
</script>

<template>
  <Page title="系统设置" description="管理所有项目共享的服务配置、仓库授权与发行制品存储。">
    <div class="fw-stack">
      <div class="fw-toolbar settings-bar">
        <div role="group" aria-label="设置分区" class="settings-sections">
          <button type="button" :aria-pressed="section === 'general'" @click="section = 'general'">通用配置</button>
          <button v-if="canManage" type="button" :aria-pressed="section === 'github'" @click="section = 'github'">GitHub 授权</button>
          <button type="button" :aria-pressed="section === 'storage'" @click="section = 'storage'">对象存储</button>
        </div>
        <Button v-if="hasAccessByCodes(['aws.accounts.manage'])" @click="router.push({ name: 'AwsAccounts' })">
          管理 AWS 账号
        </Button>
      </div>
      <Spin v-if="loading" aria-label="正在读取系统设置" />
      <template v-else-if="settings">
        <GeneralSettings v-show="section === 'general'" :settings="settings" :can-manage="canManage" />
        <GithubSettings v-if="canManage" v-show="section === 'github'" :active="section === 'github'" :secure="secure" />
        <StorageSettings v-show="section === 'storage'" :active="section === 'storage'" :secure="secure"
          :settings="settings.storage" :provider="settings.readOnly.provider" :can-manage="canManage"
          :can-edit="canManageStorage" @saved="updateStorage" />
      </template>
      <div v-else class="fw-stack">
        <Alert message="系统设置加载失败，请重新读取或检查登录状态。" type="error" show-icon />
        <div><Button @click="retry++">重新读取</Button></div>
      </div>
    </div>
  </Page>
</template>

<style scoped>
.settings-bar {
  padding: 8px 16px;
  border: 1px solid hsl(var(--border));
  border-radius: 8px;
  background: hsl(var(--card));
}
.settings-sections { display: flex; flex-wrap: wrap; gap: 4px; }
.settings-sections button {
  padding: 9px 12px;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: hsl(var(--foreground));
  border-bottom: 2px solid transparent;
}
.settings-sections button[aria-pressed='true'] {
  border-color: hsl(var(--primary) / 45%);
  border-bottom-color: hsl(var(--primary));
  background: hsl(var(--primary) / 8%);
  font-weight: 600;
}
.settings-sections button:hover { background: hsl(var(--muted)); }
.settings-sections button:focus-visible { outline: 2px solid hsl(var(--ring)); outline-offset: 2px; }
@media (max-width: 480px) {
  .settings-bar { padding: 8px; }
  .settings-sections button { padding-inline: 6px; }
}
</style>
