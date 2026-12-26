import type { GenerateMenuAndRoutesOptions } from '@vben/types';

import { useAccessStore, useUserStore } from '@vben/stores';
import { startProgress, stopProgress } from '@vben/utils';

import { notification } from 'ant-design-vue';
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
vi.mock('@vben/preferences', () => ({
  preferences: { app: { defaultHomePath: '/projects' }, transition: { progress: true } },
}));
vi.mock('#/locales', () => ({ $t: (key: string) => key }));
vi.mock('#/router/routes', () => ({
  accessRoutes: [{
    component: {},
    meta: { icon: 'projects', order: -100, title: '项目列表' },
    name: 'Projects',
    path: '/projects',
  }],
  coreRouteNames: ['Login'],
}));
vi.mock('@vben/access', async () => {
  const { generateMenus } = await vi.importActual<typeof import('@vben/utils')>('@vben/utils');
  return {
    generateAccessible: async (_mode: string, { router, routes }: GenerateMenuAndRoutesOptions) => ({
      accessibleMenus: generateMenus(routes, router),
      accessibleRoutes: routes,
    }),
  };
});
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
  it('重新认证时项目初始化失败，保持过期状态并允许重试', async () => {
    const { auth, access, router } = await createLoginContext();
    api.loginApi.mockResolvedValue({ ...session, user: account });
    await auth.authLogin(credentials);
    await router.replace('/projects?tab=active#current');
    access.setAccessToken(null);
    access.setLoginExpired(true);
    vi.mocked(notification.success).mockClear();
    api.listProjectsApi.mockRejectedValueOnce(new Error('暂时无法加载项目'));

    await auth.authLogin(credentials);
    expect(access.loginExpired).toBe(true);
    expect(access.isAccessChecked).toBe(false);
    expect(access.accessToken).toBeNull();
    expect(notification.success).not.toHaveBeenCalled();

    await auth.authLogin(credentials);
    expect(access.isAccessChecked).toBe(true);
    expect(access.loginExpired).toBe(false);
    expect(router.currentRoute.value.fullPath).toBe('/projects?tab=active#current');
    expect(notification.success).toHaveBeenCalledOnce();
  });

  it('会话过期后先失败再成功，恢复当前页面并重新获取项目菜单', async () => {
    const { auth, access, router } = await createLoginContext();
    api.loginApi.mockResolvedValue({ ...session, user: account });
    api.listProjectsApi.mockResolvedValueOnce([{ id: 'first', name: '旧项目' }]);
    await auth.authLogin(credentials);
    await router.replace('/projects?tab=active#current');
    expect(access.getMenuByPath('/projects')).toBeDefined();
    expect(access.getMenuByPath('/projects/first/documentation')).toBeDefined();
    access.setAccessToken(null);
    access.setLoginExpired(true);
    vi.mocked(notification.success).mockClear();

    api.loginApi.mockRejectedValueOnce({ status: 401 });
    await auth.authLogin(credentials);
    expect(access.loginExpired).toBe(true);
    expect(access.isAccessChecked).toBe(false);
    expect(access.accessMenus).toEqual([]);
    expect(notification.success).not.toHaveBeenCalled();

    api.listProjectsApi.mockResolvedValueOnce([{ id: 'second', name: '新项目' }]);
    await auth.authLogin(credentials);
    expect(api.listProjectsApi).toHaveBeenCalledTimes(2);
    expect(access.getMenuByPath('/projects/first/documentation')).toBeUndefined();
    expect(access.getMenuByPath('/projects/second/documentation')).toBeDefined();
    expect(access.isAccessChecked).toBe(true);
    expect(access.loginExpired).toBe(false);
    expect(router.currentRoute.value.fullPath).toBe('/projects?tab=active#current');
    expect(notification.success).toHaveBeenCalledOnce();
  });

  it('重复提交时只发送一次请求，保留第一笔登录的结果', async () => {
    const { auth, router } = await createLoginContext();
    api.loginApi.mockResolvedValue({ ...session, user: account });
    const first = auth.authLogin(credentials);
    const second = auth.authLogin(credentials);
    expect(auth.loginLoading).toBe(true);
    await Promise.all([first, second]);
    expect(api.loginApi).toHaveBeenCalledOnce();
    expect(router.currentRoute.value.path).toBe('/projects');
    expect(notification.success).toHaveBeenCalledOnce();
    expect(auth.loginLoading).toBe(false);
  });

  it('登录超时后只提示一次，允许用户主动重试', async () => {
    const { auth, access, router } = await createLoginContext();
    api.loginApi.mockRejectedValueOnce({ code: 'ECONNABORTED' });
    await auth.authLogin(credentials);
    expect(api.loginApi).toHaveBeenCalledOnce();
    expect(notification.error).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ description: '服务器响应超时，请稍后重试。' }),
    );
    expect(access.accessToken).toBeNull();
    expect(auth.loginLoading).toBe(false);
    expect(router.currentRoute.value.path).toBe('/auth/login');
    api.loginApi.mockResolvedValueOnce({ ...session, user: account });
    await auth.authLogin(credentials);
    expect(router.currentRoute.value.path).toBe('/projects');
  });

  it('缺少有效会话时清除旧权限，不显示成功或进入项目页', async () => {
    const { auth, access, router } = await createLoginContext();
    access.setAccessCodes(['old']);
    access.setIsAccessChecked(true);
    api.loginApi.mockResolvedValue({ accessToken: ' ', user: account });
    expect((await auth.authLogin(credentials)).userInfo).toBeNull();
    expect(access.accessCodes).toEqual([]);
    expect(access.isAccessChecked).toBe(false);
    expect(router.currentRoute.value.path).toBe('/auth/login');
    expect(notification.error).toHaveBeenCalledOnce();
    expect(notification.success).not.toHaveBeenCalled();
    expect(api.listProjectsApi).not.toHaveBeenCalled();
  });

  it('导航被取消仍在登录页时清理会话，不提示登录成功', async () => {
    const { auth, access, router, user } = await createLoginContext();
    router.beforeEach(() => false);
    api.loginApi.mockResolvedValue({ ...session, user: account });
    await auth.authLogin(credentials);
    expect(router.currentRoute.value.path).toBe('/auth/login');
    expect(access.accessToken).toBeNull();
    expect(user.userInfo).toBeNull();
    expect(access.isAccessChecked).toBe(false);
    expect(notification.success).not.toHaveBeenCalled();
  });

  it('登录资料含超级管理员角色时使用与刷新后相同的角色映射', async () => {
    api.loginApi.mockResolvedValue({ ...session, user: { ...account, roles: ['superadmin'] } });
    const { auth, user } = await createLoginContext();
    await auth.authLogin(credentials);
    expect(user.userRoles).toEqual(['superadmin', 'super']);
  });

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
    expect(api.listProjectsApi).toHaveBeenCalledWith('login');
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
    expect(api.getUserInfoApi).toHaveBeenCalledWith('login');
    expect(api.getAccessCodesApi).toHaveBeenCalledWith('login');

    api.getAccessCodesApi.mockResolvedValue([]);
    await refreshProjectNavigation(router);

    expect(access.accessCodes).toEqual([]);
    expect(api.getAccessCodesApi).toHaveBeenCalledTimes(2);
    expect(api.listProjectsApi).toHaveBeenLastCalledWith(undefined);
    expect(api.getAccessCodesApi).toHaveBeenLastCalledWith(undefined);
  });

  it.each([
    ['资料为空', null, []],
    ['缺少用户标识', { username: account.username }, []],
    ['用户名为空', { userId: account.id, username: ' ' }, []],
    ['权限无效', { userId: account.id, username: account.username }, [null]],
  ])('旧版服务返回%s时不能进入项目页', async (_label, profile, codes) => {
    api.loginApi.mockResolvedValue(session);
    api.getUserInfoApi.mockResolvedValue(profile);
    api.getAccessCodesApi.mockResolvedValue(codes);
    const { access, auth, router, user } = await createLoginContext();
    await auth.authLogin(credentials);
    expect(access.accessToken).toBeNull();
    expect(access.isAccessChecked).toBe(false);
    expect(user.userInfo).toBeNull();
    expect(router.currentRoute.value.path).toBe('/auth/login');
    expect(api.listProjectsApi).not.toHaveBeenCalled();
    expect(notification.error).toHaveBeenCalledOnce();
  });

  it('项目范围初始化失败时清除登录资料和进度，允许再次登录', async () => {
    api.loginApi.mockResolvedValue({ ...session, user: account });
    api.listProjectsApi.mockRejectedValueOnce(new Error('项目范围读取失败'));
    const { access, auth, router, user } = await createLoginContext();
    vi.mocked(startProgress).mockClear();
    vi.mocked(stopProgress).mockClear();

    const result = await auth.authLogin(credentials);

    expect(result.userInfo).toBeNull();
    expect(access.accessToken).toBeNull();
    expect(access.accessCodes).toEqual([]);
    expect(user.userInfo).toBeNull();
    expect(router.currentRoute.value.path).toBe('/auth/login');
    expect(startProgress).toHaveBeenCalledOnce();
    expect(stopProgress).toHaveBeenCalledOnce();
    expect(notification.error).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ description: '用户资料或项目加载失败，请稍后重新登录。' }),
    );

    await auth.authLogin(credentials);
    expect(router.currentRoute.value.path).toBe('/projects');
    expect(access.accessCodes).toEqual(account.permissions);
  });
});
