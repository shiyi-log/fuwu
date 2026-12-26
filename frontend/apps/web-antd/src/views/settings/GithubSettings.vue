<script setup lang="ts">
import type { GithubAuthorization } from '#/api/platform';

import { onBeforeUnmount, onDeactivated, onMounted, ref, shallowRef, watch } from 'vue';

import { Alert, Button, Card, Form, Input, message, Tag } from 'ant-design-vue';

import {
  authorizeGithubApi,
  checkGithubAuthorizationApi,
  getGithubAuthorizationApi,
  revokeGithubAuthorizationApi,
} from '#/api';

const props = defineProps<{ active: boolean; secure: boolean }>();
const authorization = ref<GithubAuthorization>();
const token = shallowRef('');
const confirming = shallowRef(false);
const busy = shallowRef<'authorize' | 'check' | 'load' | 'revoke'>();

function resetDraft() {
  token.value = '';
  confirming.value = false;
}

async function loadAuthorization() {
  if (busy.value) return;
  busy.value = 'load';
  try {
    authorization.value = await getGithubAuthorizationApi();
  } catch {
    // 读取失败与未授权分别展示，且不阻塞对象存储配置。
    authorization.value = undefined;
  } finally {
    busy.value = undefined;
  }
}

async function submit(action: 'authorize' | 'check' | 'revoke') {
  if (busy.value || !props.active || !props.secure) return;
  if (action === 'authorize' && !token.value.trim()) {
    message.warning('请输入 GitHub 访问令牌');
    return;
  }
  if (action !== 'authorize' && !authorization.value?.authorized) return;
  if (action === 'revoke' && !confirming.value) return;
  busy.value = action;
  try {
    if (action === 'authorize') {
      authorization.value = await authorizeGithubApi(token.value.trim());
      message.success('GitHub 账号已授权');
    } else if (action === 'check') {
      // 检查仓库权限不改写授权记录，响应也不包含原授权时间。
      const result = await checkGithubAuthorizationApi();
      authorization.value = { authorizedAt: authorization.value?.authorizedAt, ...result };
      message.success('GitHub 仓库读取权限检查完成');
    } else {
      authorization.value = await revokeGithubAuthorizationApi();
      message.success('GitHub 授权已撤销');
    }
  } catch {
    // 使用请求层的安全提示，不展示原始响应或请求内容。
  } finally {
    if (action !== 'check') resetDraft();
    busy.value = undefined;
  }
}

watch(() => props.active, (active) => { if (!active) resetDraft(); });
onMounted(loadAuthorization);
onDeactivated(resetDraft);
onBeforeUnmount(resetDraft);
</script>

<template>
  <Card title="GitHub 授权">
    <div class="fw-stack">
      <p class="fw-muted">所有项目共用此账号下载私有仓库的发行文件。令牌由服务端保存在受保护的文件中，提交后清空输入框。</p>
      <div v-if="busy === 'load'" role="status">正在读取 GitHub 授权状态…</div>
      <div v-else-if="!authorization" class="fw-toolbar">
        <Alert message="GitHub 授权状态读取失败，仍可管理对象存储。" type="warning" show-icon />
        <Button :disabled="!!busy" @click="loadAuthorization">重新读取授权</Button>
      </div>
      <div v-else class="github-row" aria-live="polite">
        <Tag :color="authorization.authorized ? 'green' : 'default'">
          {{ authorization.authorized ? '已授权 ' + (authorization.login || 'GitHub 账号') : '尚未授权' }}
        </Tag>
        <span>{{ authorization.authorized ? 'Token 已配置（掩码）' : 'Token 未配置' }}</span>
        <span v-if="authorization.authorizedAt" class="fw-muted">授权时间 {{ authorization.authorizedAt }}</span>
      </div>
      <Alert v-if="!secure" message="请通过 HTTPS 或 localhost 页面管理 GitHub 授权。" type="warning" show-icon />
      <div v-if="authorization?.authorized" class="github-row">
        <template v-if="authorization.permissionCheck">
          <span class="break-all">可读取 {{ authorization.permissionCheck.repository }}</span>
          <Tag :color="authorization.permissionCheck.readOnly ? 'blue' : 'orange'">
            {{ authorization.permissionCheck.readOnly ? '账号仓库权限为只读' : '账号对仓库有写入权限（读取已验证）' }}
          </Tag>
        </template>
        <Button :loading="busy === 'check'" :disabled="!secure || !!busy || confirming" @click="submit('check')">
          {{ authorization.permissionCheck ? '重新检查仓库权限' : '检查仓库权限' }}
        </Button>
      </div>
      <Form layout="vertical">
        <Form.Item label="GitHub Personal Access Token">
          <Input.Password v-model:value="token" :maxlength="512" :disabled="!secure || !!busy || confirming"
            aria-label="GitHub Personal Access Token" autocomplete="new-password" placeholder="输入新令牌，已保存的令牌不会回显" />
        </Form.Item>
        <div class="github-row">
          <Button type="primary" :loading="busy === 'authorize'" :disabled="!secure || !!busy || confirming" @click="submit('authorize')">
            {{ authorization?.authorized ? '替换授权令牌' : '授权账号' }}
          </Button>
          <Button type="link" href="https://github.com/settings/personal-access-tokens/new" target="_blank" rel="noopener noreferrer">
            获取 GitHub Token
          </Button>
          <Button v-if="authorization?.authorized && !confirming" danger :disabled="!secure || !!busy" @click="confirming = true">撤销授权</Button>
        </div>
      </Form>
      <template v-if="confirming">
        <Alert type="warning" show-icon message="撤销全局 GitHub 授权后，所有依赖此账号的私有仓库下载都将受到影响。" />
        <div class="github-row">
          <Button :disabled="!!busy" @click="confirming = false">取消</Button>
          <Button type="primary" danger :loading="busy === 'revoke'" :disabled="!secure || !!busy" @click="submit('revoke')">确认撤销授权</Button>
        </div>
      </template>
    </div>
  </Card>
</template>

<style scoped>
.github-row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
</style>
