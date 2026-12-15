import { createApp, nextTick, shallowRef } from 'vue';

import { expect, it, vi } from 'vitest';

import SettingsPage from './index.vue';

const push = vi.fn();
const permissions = shallowRef(['settings.manage']);
vi.mock('vue-router', () => ({ useRouter: () => ({ push }) }));
vi.mock('@vben/access', () => ({ useAccess: () => ({
  hasAccessByCodes: (codes: string[]) => codes.some((code) => permissions.value.includes(code)),
}) }));
vi.mock('#/api', () => ({
  getSystemSettingsApi: async () => ({}),
  getGithubAuthorizationApi: async () => ({}),
}));
vi.mock('@vben/common-ui', () => ({ Page: { template: '<main><slot /></main>' } }));
vi.mock('ant-design-vue', () => {
  const container = { template: '<div><slot /></div>' };
  const stub = { template: '<span />' };
  return {
    Alert: stub,
    Button: { template: '<button><slot /></button>' },
    Card: container,
    Descriptions: stub,
    Form: stub,
    Spin: container,
    Tag: container,
  };
});

it('系统设置管理权限与 AWS 账号权限独立，账号入口跳转到专用页面', async () => {
  const host = document.createElement('div');
  const app = createApp(SettingsPage);
  app.mount(host);
  try {
    expect(host.textContent).not.toContain('管理 AWS 账号');
    permissions.value = ['aws.accounts.manage'];
    await nextTick();
    const shortcut = [...host.querySelectorAll('button')].find((b) => b.textContent === '管理 AWS 账号');
    expect(shortcut).toBeDefined();
    shortcut?.click();
    expect(push).toHaveBeenCalledExactlyOnceWith({ name: 'AwsAccounts' });
  } finally {
    app.unmount();
  }
});
