// @vitest-environment happy-dom
import type { App } from 'vue';

import { createApp, nextTick, reactive, shallowRef } from 'vue';

import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import SettingsPage from './index.vue';

const push = vi.fn();
const permissions = shallowRef(['settings.manage']);
const user = reactive({ userInfo: { userId: 'first', roles: ['superadmin'] } });
const api = vi.hoisted(() => ({
  authorizeGithubApi: vi.fn(),
  checkGithubAuthorizationApi: vi.fn(),
  getGithubAuthorizationApi: vi.fn(),
  getSystemSettingsApi: vi.fn(),
  revokeGithubAuthorizationApi: vi.fn(),
  updateObjectStorageSettingsApi: vi.fn(),
  updateSystemSettingsApi: vi.fn(),
}));
vi.mock('#/api', () => api);
vi.mock('vue-router', () => ({ useRouter: () => ({ push }) }));
vi.mock('@vben/stores', () => ({ useUserStore: () => user }));
vi.mock('@vben/access', () => ({ useAccess: () => ({
  hasAccessByCodes: (codes: string[]) => codes.some((code) => permissions.value.includes(code)),
}) }));
vi.mock('@vben/common-ui', () => ({ Page: { template: '<main><slot /></main>' } }));
vi.mock('ant-design-vue', () => {
  const container = { template: '<div><slot /></div>' };
  const input = {
    props: ['value'],
    emits: ['update:value'],
    template: '<input :value="value" @input="$emit(\'update:value\', $event.target.value)" />',
  };
  return {
    Alert: { props: ['message'], template: '<div role="alert">{{ message }}</div>' },
    Button: { props: ['disabled', 'loading'], template: '<button :disabled="disabled || loading"><slot /></button>' },
    Card: { props: ['title'], template: '<section><h2>{{ title }}</h2><slot /></section>' },
    Descriptions: { ...container, Item: container },
    Form: { ...container, Item: container },
    Input: { ...input, Password: input },
    InputNumber: input,
    Select: container,
    Spin: container,
    Tag: container,
    message: { success: vi.fn(), warning: vi.fn() },
  };
});

let app: App;
let host: HTMLElement;
const tokenLabel = 'GitHub Personal Access Token';
const config = { appName: 'fuwu', timezone: 'Asia/Shanghai', defaultChannel: 'beta', logRetentionDays: 90 };
const authorized = { authorized: true, login: 'sample', authorizedAt: '2025-05-12T02:45:00Z' };

function button(label: string) {
  return [...host.querySelectorAll('button')].find((element) => element.textContent?.trim() === label)!;
}
function input(label: string) {
  return host.querySelector<HTMLInputElement>('input[aria-label="' + label + '"]')!;
}
async function fill(label: string, value: string) {
  input(label).value = value;
  input(label).dispatchEvent(new Event('input'));
  await nextTick();
}
async function flush() {
  await new Promise((resolve) => setTimeout(resolve, 0));
  await nextTick();
}
async function mount() {
  host = document.createElement('div');
  app = createApp(SettingsPage);
  app.mount(host);
  await flush();
}
async function click(label: string) {
  button(label).click();
  await flush();
}

beforeEach(() => {
  vi.resetAllMocks();
  permissions.value = ['settings.manage'];
  user.userInfo.userId = 'first';
  api.getSystemSettingsApi.mockResolvedValue({
    ...config,
    version: 'test-version',
    readOnly: { provider: 'MemoryObjectStore', version: 'hidden-duplicate', repository: 'SQLite', singleInstance: true },
    storage: {
      bucket: '', region: '', endpoint: '', prefix: 'releases',
      credentialsConfigured: false, credentialSource: 'unavailable',
    },
  });
  api.getGithubAuthorizationApi.mockResolvedValue({ authorized: false });
});
afterEach(() => app.unmount());

it('系统设置管理权限与 AWS 账号权限独立，账号入口跳转到专用页面', async () => {
  await mount();
  expect(button('管理 AWS 账号')).toBeUndefined();
  permissions.value = ['aws.accounts.manage'];
  await flush();
  await click('管理 AWS 账号');
  expect(push).toHaveBeenCalledExactlyOnceWith({ name: 'AwsAccounts' });
  expect(button('GitHub 授权')).toBeUndefined();
});

it('只读账号可查看设置和存储状态，不请求授权或提供保存入口', async () => {
  permissions.value = [];
  await mount();
  expect(host.textContent).toContain('通用配置（只读）');
  expect(host.textContent).toContain('test-version');
  expect(host.textContent).not.toContain('hidden-duplicate');
  expect(button('查看运行状态')).toBeUndefined();
  expect(button('保存通用配置')).toBeUndefined();
  await click('对象存储');
  expect(host.textContent).toContain('对象存储（只读）');
  expect(host.querySelector('input')).toBeNull();
  expect(api.getGithubAuthorizationApi).not.toHaveBeenCalled();
});

it('通用配置只提交四个可写字段，保留独立的运行状态入口', async () => {
  await mount();
  await fill('服务名称', '  示例服务  ');
  await click('保存通用配置');
  expect(api.updateSystemSettingsApi).toHaveBeenCalledExactlyOnceWith({ ...config, appName: '示例服务' });
  await click('查看运行状态');
  expect(push).toHaveBeenCalledExactlyOnceWith({ name: 'RuntimeStatus' });
});

it('同一账号切换分区保留草稿，切换账号重新读取并只提交新账号的配置', async () => {
  await mount();
  await fill('服务名称', '未保存的草稿');
  await click('对象存储');
  await click('通用配置');
  expect(input('服务名称').value).toBe('未保存的草稿');
  const updated = { ...config, appName: '更新后的服务', logRetentionDays: 180 };
  api.getSystemSettingsApi.mockResolvedValueOnce({
    ...updated, readOnly: { provider: 'MemoryObjectStore' }, storage: {},
  });
  user.userInfo.userId = 'second';
  await flush();
  expect(api.getSystemSettingsApi).toHaveBeenCalledTimes(2);
  expect(input('服务名称').value).toBe(updated.appName);
  await click('保存通用配置');
  expect(api.updateSystemSettingsApi).toHaveBeenCalledExactlyOnceWith(updated);
});

it('读取失败时不显示默认表单，重试后恢复', async () => {
  api.getSystemSettingsApi.mockRejectedValueOnce({ status: 503 });
  await mount();
  expect(host.textContent).toContain('系统设置加载失败');
  expect(host.querySelector('input')).toBeNull();
  expect(api.getGithubAuthorizationApi).not.toHaveBeenCalled();
  await click('重新读取');
  expect(input('服务名称').value).toBe(config.appName);
});

it('授权失败、成功和切换面板后均清空令牌，接口仅收到修剪后的输入', async () => {
  api.authorizeGithubApi.mockRejectedValueOnce(new Error('offline-sensitive')).mockResolvedValueOnce(authorized);
  await mount();
  await click('GitHub 授权');
  await fill(tokenLabel, 'offline-unsent');
  await click('通用配置');
  await click('GitHub 授权');
  expect(input(tokenLabel).value).toBe('');
  for (let i = 0; i < 2; i++) {
    await fill(tokenLabel, '  offline-sample  ');
    await click('授权账号');
    expect(input(tokenLabel).value).toBe('');
    expect(host.textContent).not.toContain('offline-sensitive');
  }
  expect(api.authorizeGithubApi).toHaveBeenCalledTimes(2);
  expect(api.authorizeGithubApi).toHaveBeenCalledWith('offline-sample');
  expect(host.textContent).toContain('已授权 sample');
});

it('检查保留授权时间，撤销可取消且确认后只发送一次', async () => {
  api.getGithubAuthorizationApi.mockResolvedValueOnce(authorized);
  api.checkGithubAuthorizationApi.mockResolvedValueOnce({
    authorized: true, login: 'sample', permissionCheck: { repository: 'sample/repo', readOnly: false },
  });
  api.revokeGithubAuthorizationApi.mockResolvedValueOnce({ authorized: false });
  await mount();
  await click('GitHub 授权');
  await click('检查仓库权限');
  expect(host.textContent).toContain(authorized.authorizedAt);
  expect(host.textContent).toContain('账号对仓库有写入权限');
  expect(button('重新检查仓库权限')).toBeDefined();
  await click('撤销授权');
  await click('取消');
  expect(api.revokeGithubAuthorizationApi).not.toHaveBeenCalled();
  await click('撤销授权');
  button('确认撤销授权').click();
  button('确认撤销授权').click();
  await flush();
  expect(api.revokeGithubAuthorizationApi).toHaveBeenCalledOnce();
  expect(host.textContent).toContain('尚未授权');
  expect(host.textContent).not.toContain(authorized.authorizedAt);
});
