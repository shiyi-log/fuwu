<script setup lang="ts">
import type { AccountRecord } from '#/api/platform';

import { computed, reactive, ref } from 'vue';
import { Page } from '@vben/common-ui';
import { useUserStore } from '@vben/stores';
import { Alert, Button, Card, Descriptions, Form, Input, message, Tag } from 'ant-design-vue';

import { changePasswordApi } from '#/api';
import { useAuthStore } from '#/store';

import { definitionByCode, permissionDefinitions, type PermissionDefinition } from '../../permissions';

type ProfileUser = Partial<AccountRecord> & { realName?: string };

const groupOrder = [...new Set(permissionDefinitions.map(({ group }) => group)), '其他权限'];

const roleLabels: Record<string, string> = {
  superadmin: '超级管理员',
  'release-manager': '发行管理员',
  viewer: '只读用户',
  'release-operator': '发行操作员',
  super: '超级管理员（兼容角色）',
};

const userStore = useUserStore();
const authStore = useAuthStore();
const user = computed<ProfileUser | null>(() => (userStore.userInfo || null) as ProfileUser | null);
const displayName = computed(() => user.value?.displayName || user.value?.realName || '—');
const displayRoles = computed(() => {
  const roles = Array.isArray(user.value?.roles) ? user.value.roles : [];
  // /user/info 为兼容旧访问模型会附加 `super`。两个名称指向同一超级管理员时只显示一次。
  return roles.filter((role) => role !== 'super' || !roles.includes('superadmin'));
});
const roleText = (role: string) => roleLabels[role] || role;

const permissionCodes = computed(() => {
  const values = user.value?.permissions;
  return Array.isArray(values) ? [...new Set(values.filter((value): value is string => typeof value === 'string' && value.length > 0))] : [];
});
const directPermissionCodes = computed(() => new Set(
  Array.isArray(user.value?.directPermissions)
    ? user.value.directPermissions.filter((value): value is string => typeof value === 'string' && value.length > 0)
    : [],
));
const permissionGroups = computed(() => {
  const grouped = new Map<string, Array<PermissionDefinition & { direct: boolean }>>();
  for (const code of permissionCodes.value) {
    const definition = definitionByCode.get(code) || { code, label: '未知权限', group: '其他权限' };
    const items = grouped.get(definition.group) || [];
    items.push({ ...definition, direct: directPermissionCodes.value.has(code) });
    grouped.set(definition.group, items);
  }
  return groupOrder
    .map((name) => ({ name, items: grouped.get(name) || [] }))
    .filter((group) => group.items.length > 0);
});

const scope = computed(() => {
  const value = user.value?.project_ids;
  if (value === null) return { label: '全部项目', detail: '当前账号未限制项目范围', kind: 'all' } as const;
  if (Array.isArray(value) && value.length === 0) return { label: '无项目授权', detail: '当前账号不能访问项目数据', kind: 'none' } as const;
  if (Array.isArray(value)) return { label: '指定项目', detail: value.join('、'), kind: 'specific' } as const;
  return { label: '未返回项目范围', detail: '请重新加载账号资料', kind: 'unknown' } as const;
});

const saving = ref(false);
const model = reactive({ currentPassword: '', newPassword: '', confirmation: '' });
async function save() {
  if (saving.value) return;
  if (!model.currentPassword || model.newPassword.length < 12 || model.newPassword.length > 256 || !model.newPassword.trim()) {
    message.warning('请输入当前密码，新密码需为 12–256 个字符');
    return;
  }
  if (model.newPassword !== model.confirmation) {
    message.warning('两次输入的新密码不一致');
    return;
  }
  saving.value = true;
  try {
    await changePasswordApi(model.currentPassword, model.newPassword);
    message.success('密码已修改，请重新登录');
    await authStore.logout(false);
  } catch {
    // 密码不进入控制台输出或客户端诊断信息。
  } finally {
    Object.assign(model, { currentPassword: '', newPassword: '', confirmation: '' });
    saving.value = false;
  }
}
</script>

<template>
  <Page title="个人资料" description="查看当前账号的资料、授权范围和实际权限，并修改密码">
    <div class="profile-layout fw-stack">
      <Card title="账号资料" class="profile-card">
        <Descriptions :column="1" bordered>
          <Descriptions.Item label="用户名">{{ user?.username || '—' }}</Descriptions.Item>
          <Descriptions.Item label="显示名称">{{ displayName }}</Descriptions.Item>
          <Descriptions.Item label="角色">
            <div class="profile-tags">
              <Tag v-for="role in displayRoles" :key="role" color="blue">{{ roleText(role) }}</Tag>
              <span v-if="!displayRoles.length" class="fw-muted">未返回角色</span>
            </div>
          </Descriptions.Item>
          <Descriptions.Item label="项目范围">
            <div class="profile-scope">
              <Tag :color="scope.kind === 'all' ? 'blue' : scope.kind === 'none' ? 'default' : scope.kind === 'unknown' ? 'orange' : 'cyan'">{{ scope.label }}</Tag>
              <span class="fw-muted">{{ scope.detail }}</span>
            </div>
          </Descriptions.Item>
        </Descriptions>
      </Card>

      <Card title="修改密码" class="profile-card">
        <Alert message="保存后会撤销当前账号的全部会话，需要使用新密码重新登录。" show-icon type="info" class="profile-alert" />
        <Form layout="vertical">
          <Form.Item label="当前密码" required>
            <Input.Password v-model:value="model.currentPassword" aria-label="当前密码" autocomplete="current-password" />
          </Form.Item>
          <Form.Item label="新密码" required>
            <Input.Password v-model:value="model.newPassword" aria-label="新密码" autocomplete="new-password" :maxlength="256" placeholder="12–256 个字符" />
          </Form.Item>
          <Form.Item label="确认新密码" required>
            <Input.Password v-model:value="model.confirmation" aria-label="确认新密码" autocomplete="new-password" :maxlength="256" />
          </Form.Item>
          <Button type="primary" :loading="saving" @click="save">保存新密码</Button>
        </Form>
      </Card>

      <Card title="有效权限" class="profile-card profile-card--wide">
        <p class="profile-help fw-muted">“直接授权”表示单独授予此账号的权限。项目操作还受上方项目范围限制。</p>
        <div v-if="permissionGroups.length" class="permission-groups">
          <section v-for="group in permissionGroups" :key="group.name" class="permission-group">
            <h2>{{ group.name }}</h2>
            <div class="permission-list">
              <div v-for="permission in group.items" :key="permission.code" class="permission-item">
                <div class="permission-item__name">
                  <span>{{ permission.label }}</span>
                  <Tag v-if="permission.direct" color="blue">直接授权</Tag>
                </div>
                <code class="fw-code">{{ permission.code }}</code>
              </div>
            </div>
          </section>
        </div>
        <div v-else class="fw-muted">当前账号没有返回可用权限。</div>
      </Card>
    </div>
  </Page>
</template>

<style scoped>
.profile-layout {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}
.profile-card {
  min-width: 0;
  overflow-wrap: anywhere;
}
.profile-card--wide {
  grid-column: 1 / -1;
}
.profile-tags,
.profile-scope,
.permission-item__name {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.profile-scope {
  align-items: flex-start;
}
.profile-alert {
  margin-bottom: 16px;
}
.profile-help {
  margin: 0 0 18px;
  font-size: 13px;
  line-height: 1.6;
}
.permission-groups {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}
.permission-group {
  min-width: 0;
  padding: 16px;
  border: 1px solid hsl(var(--border));
  border-radius: var(--radius);
  background: hsl(var(--card));
}
.permission-group h2 {
  margin: 0 0 12px;
  color: hsl(var(--foreground));
  font-size: 14px;
  font-weight: 600;
}
.permission-list {
  display: grid;
  gap: 10px;
}
.permission-item {
  min-width: 0;
  padding-bottom: 10px;
  border-bottom: 1px solid hsl(var(--border));
}
.permission-item:last-child {
  padding-bottom: 0;
  border-bottom: 0;
}
.permission-item__name {
  justify-content: space-between;
  color: hsl(var(--foreground));
  font-size: 13px;
  line-height: 1.5;
}
.permission-item code {
  display: block;
  margin-top: 4px;
}
@media (max-width: 820px) {
  .profile-layout,
  .permission-groups {
    grid-template-columns: 1fr;
  }
}
</style>
