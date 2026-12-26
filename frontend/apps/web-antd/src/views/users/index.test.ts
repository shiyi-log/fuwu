// @vitest-environment happy-dom
import { createApp, nextTick } from 'vue';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import Users from './index.vue';

const api = vi.hoisted(() => ({
  listAccountsApi: vi.fn(),
  listProjectsApi: vi.fn(),
  listRolesApi: vi.fn(),
  updateAccountApi: vi.fn(),
  resetAccountPasswordApi: vi.fn(),
  createAccountApi: vi.fn(),
}));
vi.mock('#/api', () => api);
vi.mock('@vben/stores', () => ({
  useUserStore: () => ({ userInfo: { roles: ['superadmin'] } }),
}));
vi.mock('@vben/common-ui', () => ({
  Page: { template: '<main><slot /></main>' },
}));
vi.mock('ant-design-vue', () => {
  const box = { template: '<div><slot /></div>' };
  const field = {
    props: ['value'],
    emits: ['update:value'],
    template: '<input :value="value" @input="onInput" />',
    methods: {
      onInput(
        this: { $emit: (event: string, value: string) => void },
        event: Event,
      ) {
        this.$emit('update:value', (event.target as HTMLInputElement).value);
      },
    },
  };
  return {
    Alert: { props: ['message'], template: '<p>{{ message }}</p>' },
    Button: { template: '<button><slot /></button>' },
    Card: box,
    Checkbox: box,
    Form: { ...box, Item: box },
    Input: { ...field, Password: field },
    Modal: {
      props: ['open', 'okText'],
      emits: ['ok'],
      template:
        '<div v-if="open"><slot /><button @click="$emit(&quot;ok&quot;)">{{ okText }}</button></div>',
    },
    Select: {
      props: ['options', 'value'],
      template:
        '<select><option v-for="option in options" :key="option.value" :value="option.value">{{ option.label }}</option></select>',
    },
    Space: box,
    Switch: box,
    Table: {
      props: ['columns', 'dataSource'],
      template:
        '<div><div v-for="record in dataSource" :key="record.id"><slot v-for="column in columns" :key="column.key" name="bodyCell" :record="record" :column="column" /></div></div>',
    },
    Tag: box,
    message: { success: vi.fn(), warning: vi.fn() },
  };
});

let host: HTMLDivElement;
let app: ReturnType<typeof createApp>;
const account = {
  id: 'user-1',
  username: 'reader',
  displayName: '值班员',
  active: true,
  roles: ['viewer'],
  permissions: ['release.storage.read', 'logs.read'],
  directPermissions: ['logs.read'],
  project_ids: ['alpha'],
};
async function flush() {
  await new Promise((resolve) => setTimeout(resolve, 0));
  await nextTick();
}
function click(label: string) {
  const button = [...host.querySelectorAll('button')].find(
    (node) => node.textContent === label,
  );
  expect(button).toBeDefined();
  button!.click();
}

beforeEach(async () => {
  vi.resetAllMocks();
  api.listAccountsApi.mockResolvedValue([
    account,
    { ...account, id: 'user-2', roles: ['superadmin'], project_ids: null },
    { ...account, id: 'user-3', project_ids: [] },
  ]);
  api.listProjectsApi.mockResolvedValue([{ id: 'alpha', name: 'Alpha' }]);
  api.listRolesApi.mockResolvedValue([
    { id: 'viewer', name: '只读用户', permissions: ['release.storage.read'] },
  ]);
  host = document.createElement('div');
  app = createApp(Users);
  app.mount(host);
  await flush();
});
afterEach(() => app.unmount());

describe('账号管理', () => {
  it('区分账号范围，编辑保存只提交直接授权，不混入角色权限和密码', async () => {
    expect(host.textContent).toContain('全部项目');
    expect(host.textContent).toContain('无项目授权');
    expect(host.textContent).toContain('Alpha');
    click('编辑');
    await nextTick();
    expect(host.querySelector('.account-inherited')?.textContent).toContain(
      '发行读取',
    );
    expect(host.textContent).toContain('撤销该账号的所有现有会话');
    const options = [
      ...host.querySelectorAll<HTMLOptionElement>(
        '[aria-label="额外授权"] option',
      ),
    ];
    expect(options).toHaveLength(9);
    expect(options.map((option) => option.value)).not.toContain(
      'fuwu.update.manage',
    );
    click('保存账号');
    click('保存账号');
    await flush();
    expect(api.updateAccountApi).toHaveBeenCalledExactlyOnceWith(account.id, {
      username: account.username,
      displayName: account.displayName,
      active: true,
      roles: ['viewer'],
      permissions: ['logs.read'],
      project_ids: ['alpha'],
    });
  });

  it('明确密码重置影响，提交失败后清空输入且不重复提交', async () => {
    api.resetAccountPasswordApi.mockRejectedValueOnce(
      new Error('mock failure'),
    );
    click('重置密码');
    await nextTick();
    expect(host.textContent).toContain('撤销其全部会话');
    const field = host.querySelector<HTMLInputElement>(
      '[aria-label="新密码"]',
    )!;
    field.value = 'fixture-reset-only';
    field.dispatchEvent(new Event('input'));
    await nextTick();
    click('确认重置');
    click('确认重置');
    await flush();
    expect(api.resetAccountPasswordApi).toHaveBeenCalledExactlyOnceWith(
      account.id,
      'fixture-reset-only',
    );
    expect(field.value).toBe('');
    expect(host.textContent).not.toContain('mock failure');
  });
});
