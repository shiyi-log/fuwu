import type { Router } from 'vue-router';

import { LOGIN_PATH } from '@vben/constants';
import { preferences } from '@vben/preferences';
import { useAccessStore, useUserStore } from '@vben/stores';
import { startProgress, stopProgress } from '@vben/utils';

import { accessRoutes, coreRouteNames } from '#/router/routes';
import { useAuthStore } from '#/store';

import { generateAccess } from './access';
import { sanitizeRedirectPath } from './redirect';

/**
 * 通用守卫配置
 * @param router
 */
function setupCommonGuard(router: Router) {
  // 记录已经加载的页面
  const loadedPaths = new Set<string>();

  router.beforeEach((to) => {
    to.meta.loaded = loadedPaths.has(to.path);

    // 页面加载进度条
    if (!to.meta.loaded && preferences.transition.progress) {
      startProgress();
    }
    return true;
  });

  function finishProgress() {
    if (preferences.transition.progress) {
      stopProgress();
    }
  }

  // 权限或项目初始化抛错时，Vue Router 不会执行 afterEach。
  router.onError(finishProgress);
  router.afterEach((to, _from, failure) => {
    if (!failure) loadedPaths.add(to.path);
    finishProgress();
  });
}

/**
 * 权限访问守卫配置
 * @param router
 */
function setupAccessGuard(router: Router) {
  router.beforeEach(async (to, from) => {
    const accessStore = useAccessStore();
    const userStore = useUserStore();
    const authStore = useAuthStore();

    // 基本路由，这些路由不需要进入权限拦截
    if (coreRouteNames.includes(to.name as string)) {
      if (to.path === LOGIN_PATH) {
        const redirectPath =
          sanitizeRedirectPath(to.query?.redirect) ??
          sanitizeRedirectPath(userStore.userInfo?.homePath) ??
          sanitizeRedirectPath(preferences.app.defaultHomePath) ??
          '/';

        if (accessStore.accessToken) {
          return redirectPath;
        }

        if (to.query?.redirect && !sanitizeRedirectPath(to.query.redirect)) {
          return { path: LOGIN_PATH, replace: true };
        }
      }
      return true;
    }

    // accessToken 检查
    if (!accessStore.accessToken) {
      // 明确声明忽略权限访问权限，则可以访问
      if (to.meta.ignoreAccess) {
        return true;
      }

      // 没有访问权限，跳转登录页面
      if (to.path !== LOGIN_PATH) {
        const redirectPath = sanitizeRedirectPath(to.fullPath);
        return {
          path: LOGIN_PATH,
          // 如不需要，直接删除 query
          query:
            redirectPath &&
            redirectPath !== preferences.app.defaultHomePath
              ? { redirect: redirectPath }
              : {},
          // 携带当前跳转的页面，登录后重新跳转该页面
          replace: true,
        };
      }
      return to;
    }

    // 是否已经生成过动态路由
    if (accessStore.isAccessChecked) {
      return true;
    }

    // 生成路由表
    // 当前登录用户拥有的角色标识列表
    const userInfo = userStore.userInfo || (await authStore.fetchUserInfo());
    const userRoles = userInfo.roles ?? [];
    const permissions: unknown = userInfo.permissions;
    const accessCodes = Array.isArray(permissions) &&
      permissions.every((code) => typeof code === 'string')
      ? permissions
      : undefined;

    // 生成菜单和路由
    const { accessibleMenus, accessibleRoutes } = await generateAccess({
      roles: userRoles,
      router,
      // 则会在菜单中显示，但是访问会被重定向到403
      routes: accessRoutes,
    }, accessCodes, authStore.loginLoading ? 'login' : undefined);

    // 保存菜单信息和路由信息
    accessStore.setAccessMenus(accessibleMenus);
    accessStore.setAccessRoutes(accessibleRoutes);
    accessStore.setIsAccessChecked(true);
    // 会话过期后恢复原页面，避免首页重定向丢失查询参数和锚点。
    const redirectPath =
      (accessStore.loginExpired ? sanitizeRedirectPath(to.fullPath) : undefined) ??
      sanitizeRedirectPath(from.query.redirect) ??
      sanitizeRedirectPath(
        to.path === preferences.app.defaultHomePath
          ? userInfo.homePath || preferences.app.defaultHomePath
          : to.fullPath,
      ) ??
      sanitizeRedirectPath(preferences.app.defaultHomePath) ??
      '/';

    return { ...router.resolve(redirectPath), replace: true };
  });
}

/**
 * 项目守卫配置
 * @param router
 */
function createRouterGuard(router: Router) {
  /** 通用 */
  setupCommonGuard(router);
  /** 权限访问 */
  setupAccessGuard(router);
}

export { createRouterGuard };
