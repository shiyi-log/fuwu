import { useAccessStore, useUserStore } from '@vben/stores';

import { createPinia } from 'pinia';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createApp } from 'vue';
import { createMemoryHistory, createRouter } from 'vue-router';

import { refreshProjectNavigation } from '#/router/access';
import { createRouterGuard } from '#/router/guard';

import { useAuthStore } from './auth';

const api = vi.hoisted(() => ({
  getAccessCodesApi: vi.fn(),
  getUserInfoApi: vi.fn(),
  listProjectsApi: vi.fn(),
  loginApi: vi.fn(),
  logoutApi: vi.fn(),
}));

vi.mock('#/api', () => api);
vi.mock('#/locales', () => ({ $t: (key: string) => key }));
vi.mock('#/router/routes', () => ({ accessRoutes: [], coreRouteNames: ['Login'] }));
vi.mock('@vben/access', () => ({
  generateAccessible: async () => ({ accessibleMenus: [], accessibleRoutes: [] }),
}));
vi.mock('@vben/icons', () => ({ BookOpenText: {}, Inbox: {}, List: {}, Settings: {} }));
vi.mock('@vben/utils', () => ({ startProgress: vi.fn(), stopProgress: vi.fn() }));
vi.mock('ant-design-vue', () => ({ notification: { error: vi.fn(), success: vi.fn() } }));

const credentials = { username: 'operator', password: 'fixture-password' };
const session = { accessToken: 'fixture-session', expiresAt: 1 };
const account = {
  active: true,
  displayName: '测试账号',
  homePath: '/projects',
  id: 'fixture-account',
  permissions: ['release.storage.read'],
  project_ids: ['my-app'],
  roles: ['viewer'],
  username: credentials.username,
};

async function createLoginContext() {
  const pinia = createPinia();
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/auth/login', name: 'Login', component: {} },
      { path: '/projects', name: 'Projects', component: {} },
    ],
  });
  router.onError(() => {});
  createRouterGuard(router);
  const app = createApp({});
  app.use(pinia);
  app.use(router);
  await router.push('/auth/login');
  return {
    access: useAccessStore(pinia),
    auth: app.runWithContext(() => useAuthStore(pinia)),
    router,
    user: useUserStore(pinia),
  };
}

beforeEach(() => {
  vi.resetAllMocks();
  api.listProjectsApi.mockResolvedValue([]);
});

describe('管理台登录', () => {
  it('使用登录资料进入项目列表，不再单独查询资料或权限', async () => {
    api.loginApi.mockResolvedValue({ ...session, user: account });
    const { access, auth, router, user } = await createLoginContext();

    await auth.authLogin(credentials);

    expect(router.currentRoute.value.path).toBe('/projects');
    expect(access.accessToken).toBe(session.accessToken);
    expect(access.accessCodes).toEqual(account.permissions);
    expect(user.userInfo).toMatchObject({ realName: account.displayName, userId: account.id });
    expect(api.loginApi).toHaveBeenCalledExactlyOnceWith(credentials);
    expect(api.listProjectsApi).toHaveBeenCalledTimes(1);
    expect(api.getUserInfoApi).not.toHaveBeenCalled();
    expect(api.getAccessCodesApi).not.toHaveBeenCalled();
  });

  it.each([
    ['只有令牌的响应', session],
    ['缺少用户标识的响应', { ...session, user: { ...account, id: undefined } }],
    ['权限格式不完整的响应', { ...session, user: { ...account, permissions: [null] } }],
  ])('兼容%s，并在显式刷新时重新读取权限', async (_label, response) => {
    api.loginApi.mockResolvedValue(response);
    api.getUserInfoApi.mockResolvedValue({
      avatar: '',
      desc: '',
      homePath: account.homePath,
      realName: account.displayName,
      roles: account.roles,
      userId: account.id,
      username: credentials.username,
    });
    api.getAccessCodesApi.mockResolvedValue(account.permissions);
    const { access, auth, router } = await createLoginContext();

    await auth.authLogin(credentials);

    expect(router.currentRoute.value.path).toBe('/projects');
    expect(access.accessCodes).toEqual(account.permissions);
    expect(api.getUserInfoApi).toHaveBeenCalledTimes(1);
    expect(api.getAccessCodesApi).toHaveBeenCalledTimes(1);

    api.getAccessCodesApi.mockResolvedValue([]);
    await refreshProjectNavigation(router);

    expect(access.accessCodes).toEqual([]);
    expect(api.getAccessCodesApi).toHaveBeenCalledTimes(2);
  });

  it('项目范围初始化失败时清除刚加载的登录资料和权限', async () => {
    api.loginApi.mockResolvedValue({ ...session, user: account });
    api.listProjectsApi.mockRejectedValue(new Error('项目范围读取失败'));
    const { access, auth, router, user } = await createLoginContext();

    const result = await auth.authLogin(credentials);

    expect(result.userInfo).toBeNull();
    expect(access.accessToken).toBeNull();
    expect(access.accessCodes).toEqual([]);
    expect(user.userInfo).toBeNull();
    expect(router.currentRoute.value.path).toBe('/auth/login');
  });
});
