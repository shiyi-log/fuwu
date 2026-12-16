import { createMemoryHistory, createRouter } from 'vue-router';

import { describe, expect, it, vi } from 'vitest';

import { generateAccess } from './access';
import routes from './routes/modules/business';

const getCodes = vi.hoisted(() => vi.fn());
vi.mock('#/api', () => ({
  getAccessCodesApi: getCodes,
  listProjectsApi: async () => [],
}));
vi.mock('#/router/routes', () => ({ accessRoutes: [] }));
vi.mock('@vben/stores', () => ({
  useAccessStore: () => ({ setAccessCodes: vi.fn() }),
}));

describe('AWS 账号菜单与路由', () => {
  it('独立授权并在收回权限后移除菜单和直达路由', async () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [{ name: 'Root', path: '/', component: {}, children: [] }],
    });
    getCodes.mockResolvedValueOnce(['aws.accounts.manage']);
    const allowed = await generateAccess({ router, routes });
    expect(allowed.accessibleMenus).toContainEqual(
      expect.objectContaining({ name: 'AWS 账号', path: '/aws-accounts' }),
    );
    expect(router.resolve('/aws-accounts').name).toBe('AwsAccounts');
    expect(router.hasRoute('Deployments')).toBe(false);

    getCodes.mockResolvedValueOnce(['settings.manage', 'release.storage.read', 'release.storage.deploy']);
    const denied = await generateAccess({ router, routes });
    expect(denied.accessibleMenus.some((item) => item.path === '/aws-accounts')).toBe(false);
    expect(router.hasRoute('AwsAccounts')).toBe(false);
    expect(router.hasRoute('Deployments')).toBe(true);
  });
});

describe('运行状态菜单与路由', () => {
  it('仅具备系统设置管理权限时可见，撤权后移除菜单和直达路由', async () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [{ name: 'Root', path: '/', component: {}, children: [] }],
    });
    getCodes.mockResolvedValueOnce(['settings.manage']);
    const allowed = await generateAccess({ router, routes });
    expect(allowed.accessibleMenus).toContainEqual(
      expect.objectContaining({ name: '运行状态', path: '/runtime-status' }),
    );
    expect(router.resolve('/runtime-status').name).toBe('RuntimeStatus');

    getCodes.mockResolvedValueOnce(['aws.accounts.manage', 'fuwu.update.manage']);
    const denied = await generateAccess({ router, routes });
    expect(denied.accessibleMenus.some((item) => item.path === '/runtime-status')).toBe(false);
    expect(router.hasRoute('RuntimeStatus')).toBe(false);
  });
});
