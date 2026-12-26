// @vitest-environment happy-dom

import type { AccountRecord } from '#/api/platform';
import type { App } from 'vue';

import { createApp, nextTick } from 'vue';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import ProfilePage from './index.vue';

const changePassword = vi.hoisted(() => vi.fn());
const logout = vi.hoisted(() => vi.fn());
const currentUser: Partial<AccountRecord> & { realName: string } = {
  username: 'admin@example.com',
  realName: 'Fuwu 管理员',
  roles: ['superadmin', 'super'],
  permissions: [
    'release.storage.read',
    'release.storage.publish',
    'projects.manage',
    'fuwu.update.manage',
    'unknown.permission',
  ],
  directPermissions: ['fuwu.update.manage', 'unknown.permission'],
};

vi.mock('@vben/stores', () => ({ useUserStore: () => ({ userInfo: currentUser }) }));
vi.mock('#/store', () => ({ useAuthStore: () => ({ logout }) }));
vi.mock('#/api', () => ({ changePasswordApi: changePassword }));
vi.mock('@vben/common-ui', () => ({ Page: { template: '<main><slot /></main>' } }));
vi.mock('ant-design-vue', () => {
  const container = { template: '<div><slot /></div>' };
  const password = {
    props: ['value'],
    emits: ['update:value'],
    template: '<input type="password" :value="value" @input="$emit(\'update:value\', $event.target.value)" />',
  };
  return {
    Alert: { props: ['message'], template: '<p>{{ message }}</p>' },
    Button: { template: '<button type="button"><slot /></button>' },
    Card: container,
    Descriptions: { ...container, Item: container },
    Form: { ...container, Item: container },
    Input: { Password: password },
    message: { success: vi.fn(), warning: vi.fn() },
    Tag: container,
  };
});

let app: App;
let host: HTMLDivElement;

beforeEach(() => {
  currentUser.project_ids = ['alpha', 'beta'];
  changePassword.mockReset();
  logout.mockReset();
  host = document.createElement('div');
  document.body.append(host);
  app = createApp(ProfilePage);
});
afterEach(() => {
  app.unmount();
  host.remove();
});

function fillForm(password: string, confirmation = password) {
  const values = ['sample-current', password, confirmation];
  const inputs = [...host.querySelectorAll('input')];
  expect(inputs).toHaveLength(3);
  inputs.forEach((input, index) => {
    input.value = values[index]!;
    input.dispatchEvent(new Event('input'));
  });
  return inputs;
}

async function flush() {
  for (let index = 0; index < 8; index += 1) await Promise.resolve();
  await nextTick();
}

describe('个人资料', () => {
  it('按有效权限分组，合并超级管理员别名并保留未知码', () => {
    app.mount(host);
    expect(host.textContent?.match(/超级管理员/g)).toHaveLength(1);
    expect(host.textContent).toContain('发行与部署');
    expect(host.textContent).toContain('发行发布');
    expect(host.textContent).toContain('系统更新管理');
    expect(host.textContent).not.toContain('发行回滚');
    expect(host.textContent).toContain('unknown.permission');
    expect(host.textContent).toContain('指定项目');
    expect(host.textContent).toContain('alpha');
    expect(host.textContent).toContain('beta');
    const items = [...host.querySelectorAll('.permission-item')];
    expect(items).toHaveLength(currentUser.permissions!.length);
    expect(items.filter((item) => item.textContent?.includes('直接授权'))
      .map((item) => item.querySelector('code')?.textContent)).toEqual(currentUser.directPermissions);
  });

  it.each([
    { scope: null, text: '全部项目' },
    { scope: [], text: '无项目授权' },
    { scope: undefined, text: '未返回项目范围' },
  ])('区分 $text', ({ scope, text }) => {
    if (scope === undefined) delete currentUser.project_ids;
    else currentUser.project_ids = scope;
    app.mount(host);
    expect(host.textContent).toContain(text);
  });

  it('校验、阻止重复改密，成功后退出并清空输入', async () => {
    app.mount(host);
    expect(host.textContent).toContain('全部会话');
    const button = host.querySelector('button')!;
    fillForm('short');
    button.click();
    fillForm('sample-password', 'mismatch');
    button.click();
    expect(changePassword).not.toHaveBeenCalled();
    const fields = fillForm('sample-password');
    await flush();
    button.click();
    button.click();
    await flush();
    expect(changePassword).toHaveBeenCalledExactlyOnceWith('sample-current', 'sample-password');
    expect(logout).toHaveBeenCalledExactlyOnceWith(false);
    expect(fields.every((field) => field.value === '')).toBe(true);
  });

  it('改密失败后清空输入并保留会话', async () => {
    changePassword.mockRejectedValueOnce(new Error('internal error'));
    app.mount(host);
    const fields = fillForm('sample-password');
    await flush();
    host.querySelector('button')!.click();
    await flush();
    expect(changePassword).toHaveBeenCalledOnce();
    expect(logout).not.toHaveBeenCalled();
    expect(fields.every((field) => field.value === '')).toBe(true);
    expect(host.textContent).not.toContain('internal error');
  });
});
