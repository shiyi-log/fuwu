<script setup lang="ts">
import type { AccountRecord, ProjectRecord, RoleRecord } from '#/api/platform';
import { computed, onMounted, reactive, ref, watch } from 'vue';
import { Page } from '@vben/common-ui';
import { useUserStore } from '@vben/stores';
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Form,
  Input,
  message,
  Modal,
  Select,
  Space,
  Switch,
  Table,
  Tag,
} from 'ant-design-vue';
import {
  createAccountApi,
  listAccountsApi,
  listProjectsApi,
  listRolesApi,
  resetAccountPasswordApi,
  updateAccountApi,
} from '#/api';

import { definitionByCode } from '../permissions';

const userStore = useUserStore();
const records = ref<AccountRecord[]>([]);
const projects = ref<ProjectRecord[]>([]);
const roles = ref<RoleRecord[]>([]);
const loading = ref(false);
const saving = ref(false);
const error = ref('');
const open = ref(false);
const editing = ref<AccountRecord>();
const resetTarget = ref<AccountRecord>();
const resetOpen = ref(false);
const resetPassword = ref('');
const model = reactive({
  username: '',
  displayName: '',
  password: '',
  active: true,
  roles: ['viewer'],
  permissions: [] as string[],
  project_ids: [] as string[],
  allProjects: false,
});
const permissionName = (code: string) =>
  definitionByCode.get(code)?.label || code;
// 可额外授予的选项与账号资料中的有效权限目录分开维护。
const permissions = [
  'release.storage.read',
  'release.storage.publish',
  'release.storage.deploy',
  'aws.accounts.manage',
  'release.storage.rollback',
  'projects.manage',
  'users.manage',
  'logs.read',
  'settings.manage',
].map((value) => ({ value, label: permissionName(value) }));
const canGrantFullScope = computed(
  () =>
    model.roles.includes('superadmin') &&
    userStore.userInfo?.roles?.some((role) =>
      ['super', 'superadmin'].includes(role),
    ),
);
const inherited = computed(() => [
  ...new Set(
    roles.value
      .filter((role) => model.roles.includes(role.id))
      .flatMap((role) => role.permissions),
  ),
]);
const columns = [
  { title: '账号', key: 'identity' },
  { title: '角色与额外授权', key: 'roles' },
  { title: '项目范围', key: 'projects' },
  { title: '状态', key: 'active', width: 88 },
  { title: '操作', key: 'actions', width: 165 },
];
const roleName = (id: string) =>
  roles.value.find((role) => role.id === id)?.name || id;
const projectName = (id: string) =>
  projects.value.find((project) => project.id === id)?.name || id;
async function load() {
  if (loading.value) return;
  loading.value = true;
  error.value = '';
  try {
    const data = await Promise.all([
      listAccountsApi(),
      listProjectsApi(),
      listRolesApi(),
    ]);
    [records.value, projects.value, roles.value] = data;
  } catch {
    error.value = '账号信息加载失败，请检查账号管理权限。';
  } finally {
    loading.value = false;
  }
}
function show(value?: unknown) {
  const record = value as AccountRecord | undefined;
  editing.value = record;
  Object.assign(model, {
    username: record?.username || '',
    displayName: record?.displayName || '',
    password: '',
    active: record?.active ?? true,
    roles: [...(record?.roles || ['viewer'])],
    permissions: [...(record?.directPermissions || [])],
    project_ids: [...(record?.project_ids || [])],
    allProjects: record?.project_ids === null,
  });
  open.value = true;
}
async function save() {
  if (saving.value) return;
  if (
    !model.username.trim() ||
    !model.displayName.trim() ||
    !model.roles.length
  ) {
    message.warning('请填写邮箱或用户名、显示名称并至少选择一个角色');
    return;
  }
  if (
    model.username.trim().length > 254 ||
    /[\s\u0000-\u001f]/.test(model.username.trim())
  ) {
    message.warning('邮箱或用户名格式不正确');
    return;
  }
  if (
    !editing.value &&
    (model.password.length < 12 ||
      model.password.length > 256 ||
      !model.password.trim())
  ) {
    message.warning('初始密码需为 12–256 个字符');
    return;
  }
  saving.value = true;
  try {
    const fields = {
      displayName: model.displayName.trim(),
      active: model.active,
      roles: [...model.roles],
      permissions: [...model.permissions],
      project_ids:
        model.allProjects && canGrantFullScope.value
          ? null
          : [...model.project_ids],
    };
    if (editing.value)
      await updateAccountApi(editing.value.id, {
        ...fields,
        username: model.username.trim(),
      });
    else
      await createAccountApi({
        ...fields,
        username: model.username.trim(),
        password: model.password,
      });
    model.password = '';
    open.value = false;
    message.success('账号已保存；角色、权限或范围变更会撤销该账号的已有会话');
    await load();
  } catch {
    /* 含密码的请求不进入日志。 */
  } finally {
    model.password = '';
    saving.value = false;
  }
}
function showReset(value: unknown) {
  resetTarget.value = value as AccountRecord;
  resetPassword.value = '';
  resetOpen.value = true;
}
async function reset() {
  if (!resetTarget.value || saving.value) return;
  if (
    resetPassword.value.length < 12 ||
    resetPassword.value.length > 256 ||
    !resetPassword.value.trim()
  ) {
    message.warning('新密码需为 12–256 个字符');
    return;
  }
  saving.value = true;
  try {
    await resetAccountPasswordApi(resetTarget.value.id, resetPassword.value);
    resetOpen.value = false;
    message.success('密码已重置，已有会话已撤销');
  } catch {
    /* 客户端统一显示安全错误。 */
  } finally {
    resetPassword.value = '';
    saving.value = false;
  }
}
watch(canGrantFullScope, (allowed) => {
  if (!allowed) model.allProjects = false;
});
onMounted(load);
</script>

<template>
  <Page
    title="账号管理"
    description="管理登录账号、角色、额外授权与可访问的项目。"
  >
    <Card>
      <div class="fw-toolbar mb-4">
        <strong>{{
          loading
            ? '正在读取账号'
            : error
              ? '账号列表'
              : '共 ' + records.length + ' 个账号'
        }}</strong>
        <Space wrap>
          <Button :loading="loading" @click="load">刷新</Button>
          <Button type="primary" :disabled="loading || !!error" @click="show()"
            >创建账号</Button
          >
        </Space>
      </div>
      <Alert v-if="error" :message="error" show-icon type="error" />
      <Table
        v-else
        class="account-table"
        :columns="columns"
        :data-source="records"
        :loading="loading"
        row-key="id"
        :pagination="{ pageSize: 20, hideOnSinglePage: true }"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'identity'">
            <strong>{{ record.displayName }}</strong>
            <div class="fw-muted text-sm">{{ record.username }}</div>
          </template>
          <template v-else-if="column.key === 'roles'">
            <div class="account-tags">
              <Tag v-for="role in record.roles" :key="role">{{
                roleName(role)
              }}</Tag>
            </div>
            <div
              v-if="record.directPermissions?.length"
              class="fw-muted mt-1 text-xs"
            >
              额外授权 {{ record.directPermissions.length }} 项
            </div>
          </template>
          <div v-else-if="column.key === 'projects'" class="account-tags">
            <Tag v-if="record.project_ids === null" color="blue">全部项目</Tag>
            <span v-else-if="!record.project_ids" class="fw-muted"
              >未返回项目范围</span
            >
            <span v-else-if="!record.project_ids.length" class="fw-muted"
              >无项目授权</span
            >
            <template v-else>
              <Tag v-for="id in record.project_ids" :key="id" :title="id">{{
                projectName(id)
              }}</Tag>
            </template>
          </div>
          <Tag
            v-else-if="column.key === 'active'"
            :color="record.active ? 'green' : 'default'"
          >
            {{ record.active ? '启用' : '停用' }}
          </Tag>
          <Space v-else-if="column.key === 'actions'" wrap>
            <Button size="small" type="link" @click="show(record)">编辑</Button>
            <Button size="small" type="link" danger @click="showReset(record)"
              >重置密码</Button
            >
          </Space>
        </template>
      </Table>
    </Card>

    <Modal
      v-model:open="open"
      :title="editing ? '编辑账号' : '创建账号'"
      :width="660"
      :confirm-loading="saving"
      ok-text="保存账号"
      @ok="save"
      @after-close="model.password = ''"
    >
      <Form layout="vertical" class="account-editor">
        <div class="account-identity">
          <Form.Item label="邮箱 / 用户名" required>
            <Input
              v-model:value="model.username"
              aria-label="邮箱 / 用户名"
              autocomplete="username"
              :maxlength="254"
              placeholder="建议使用邮箱地址"
            />
          </Form.Item>
          <Form.Item label="显示名称" required>
            <Input
              v-model:value="model.displayName"
              aria-label="显示名称"
              :maxlength="100"
            />
          </Form.Item>
        </div>
        <Form.Item v-if="!editing" label="初始密码" required>
          <Input.Password
            v-model:value="model.password"
            aria-label="初始密码"
            autocomplete="new-password"
            :maxlength="256"
            placeholder="12–256 个字符"
          />
        </Form.Item>
        <Form.Item label="角色" required>
          <Select
            v-model:value="model.roles"
            aria-label="角色"
            mode="multiple"
            :options="
              roles.map((role) => ({ value: role.id, label: role.name }))
            "
          />
        </Form.Item>
        <div class="account-inherited">
          <div class="fw-muted mb-2 text-sm">
            角色自带权限 · {{ inherited.length }} 项
          </div>
          <div class="account-tags">
            <Tag v-for="code in inherited" :key="code" :title="code">{{
              permissionName(code)
            }}</Tag>
          </div>
        </div>
        <Form.Item label="额外授权">
          <Select
            v-model:value="model.permissions"
            aria-label="额外授权"
            mode="multiple"
            :options="permissions"
            placeholder="选择需要单独授予的权限"
          />
          <div class="fw-muted mt-2 text-xs">
            服务器部署还需发行读取权限。两者与全局 AWS
            账号管理权限组合后，可创建计费实例。
          </div>
        </Form.Item>
        <Form.Item label="项目范围">
          <Checkbox
            v-if="canGrantFullScope"
            v-model:checked="model.allProjects"
            class="mb-3"
            >全部项目（仅超级管理员）</Checkbox
          >
          <Select
            v-if="!model.allProjects"
            v-model:value="model.project_ids"
            aria-label="项目范围"
            mode="multiple"
            :options="
              projects.map((item) => ({ value: item.id, label: item.name }))
            "
            placeholder="未选择项目表示没有项目访问权"
          />
        </Form.Item>
        <Form.Item label="启用账号">
          <Switch v-model:checked="model.active" aria-label="启用账号" />
        </Form.Item>
        <Alert
          v-if="editing"
          message="修改邮箱或用户名、角色、额外授权、项目范围或启用状态会撤销该账号的所有现有会话。"
          type="warning"
          show-icon
        />
      </Form>
    </Modal>

    <Modal
      v-model:open="resetOpen"
      title="重置密码"
      :confirm-loading="saving"
      ok-text="确认重置"
      :ok-button-props="{ danger: true }"
      @ok="reset"
      @after-close="resetPassword = ''"
    >
      <Alert
        :message="
          '为 ' +
          (resetTarget?.username || '') +
          ' 设置新密码，保存后撤销其全部会话。'
        "
        show-icon
        type="warning"
        class="mb-4"
      />
      <Input.Password
        v-model:value="resetPassword"
        aria-label="新密码"
        autocomplete="new-password"
        :maxlength="256"
        placeholder="12–256 个字符"
      />
    </Modal>
  </Page>
</template>

<style scoped>
.account-table :deep(.ant-table-cell) {
  overflow-wrap: anywhere;
}
.account-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.account-tags :deep(.ant-tag) {
  margin: 0;
  white-space: normal;
}
.account-editor {
  margin-top: 18px;
}
.account-identity {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 16px;
}
.account-inherited {
  margin: -8px 0 20px;
  padding: 12px 16px;
  border-left: 2px solid hsl(var(--border));
  background: hsl(var(--muted) / 45%);
}
@media (max-width: 760px) {
  .account-identity {
    grid-template-columns: 1fr;
  }
  .account-table :deep(.ant-table-thead),
  .account-table :deep(colgroup) {
    display: none;
  }
  .account-table :deep(.ant-table-row) {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 10px;
    padding: 16px 0;
    border-top: 1px solid hsl(var(--border));
  }
  .account-table :deep(.ant-table-row > td) {
    grid-column: 1 / -1;
    padding: 0;
    border: 0;
  }
  .account-table :deep(.ant-table-row > td:first-child) {
    grid-column: 1;
  }
  .account-table :deep(.ant-table-row > td:nth-child(4)) {
    grid-area: 1 / 2;
  }
}
</style>
