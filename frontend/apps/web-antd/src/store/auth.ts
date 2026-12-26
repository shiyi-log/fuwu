import type { AuthApi, FuwuUserInfo } from '#/api';

import { ref } from 'vue';
import { useRouter } from 'vue-router';

import { LOGIN_PATH } from '@vben/constants';
import { preferences } from '@vben/preferences';
import { resetAllStores, useAccessStore, useTabbarStore, useUserStore } from '@vben/stores';

import { notification } from 'ant-design-vue';
import { defineStore } from 'pinia';

import { getAccessCodesApi, getUserInfoApi, loginApi, logoutApi } from '#/api';
import { $t } from '#/locales';
import { sanitizeRedirectPath } from '#/router/redirect';

type LoginProfile = FuwuUserInfo & { permissions: string[] };

function hasText(value: unknown): value is string {
  return typeof value === 'string' && value.trim().length > 0;
}

function isCodeList(value: unknown): value is string[] {
  return Array.isArray(value) && value.every(hasText);
}

async function resolveLoginProfile(user: AuthApi.LoginResult['user']): Promise<LoginProfile> {
  if (
    user &&
    hasText(user.id) &&
    hasText(user.username) &&
    typeof user.displayName === 'string' &&
    typeof user.homePath === 'string' &&
    isCodeList(user.roles) &&
    isCodeList(user.permissions)
  ) {
    // 与 /user/info 的字段和角色映射保持一致，避免进入项目列表前重复请求。
    return {
      ...user,
      avatar: '',
      desc: '项目范围与权限由服务端账号配置授予',
      realName: user.displayName,
      roles: user.roles.includes('superadmin') ? [...user.roles, 'super'] : user.roles,
      userId: user.id,
    };
  }

  // 兼容只返回会话或用户字段不完整的旧服务。
  const [profile, permissions] = await Promise.all([
    getUserInfoApi('login'),
    getAccessCodesApi('login'),
  ]);
  if (
    !hasText(profile?.userId) ||
    !hasText(profile.username) ||
    (profile.roles !== undefined && !isCodeList(profile.roles)) ||
    !isCodeList(permissions)
  ) {
    throw new Error('用户资料或权限不完整');
  }
  return { ...profile, permissions };
}

export const useAuthStore = defineStore('auth', () => {
  const accessStore = useAccessStore();
  const userStore = useUserStore();
  const router = useRouter();

  const loginLoading = ref(false);

  /**
   * 异步处理登录操作
   * Asynchronously handle the login process
   * @param params 登录表单数据
   */
  async function authLogin(
    params: AuthApi.LoginParams,
    onSuccess?: () => Promise<void> | void,
  ) {
    // 回车和按钮点击可能在同一次渲染前连续触发。
    if (loginLoading.value) return { userInfo: null };

    let userInfo: LoginProfile | null = null;
    let initializing = false;
    loginLoading.value = true;
    try {
      const { accessToken, user } = await loginApi(params);
      if (!hasText(accessToken)) {
        throw new Error('登录响应缺少会话');
      }
      initializing = true;
      accessStore.setAccessToken(accessToken);
      userInfo = await resolveLoginProfile(user);
      userStore.setUserInfo(userInfo);
      accessStore.setAccessCodes(userInfo.permissions);

      if (accessStore.loginExpired) {
        // 重新认证时项目授权可能改变。即使仍停留在原页面，也要让守卫重建导航。
        const { path, query, hash } = router.currentRoute.value;
        accessStore.setIsAccessChecked(false);
        const failure = await router.replace({ path, query, hash, force: true });
        // 恢复到同一地址是预期行为。导航未被拦截且守卫已重建权限才算成功。
        if (failure || !accessStore.isAccessChecked) {
          throw new Error('重新认证后未能恢复项目导航');
        }
        accessStore.setLoginExpired(false);
      } else if (onSuccess) {
        await onSuccess();
      } else {
        // 登录前的 /projects 访问会在动态路由生成前留下一个旧标签。
        // 清除它，避免登录后与项目说明同时保留一个过期的项目列表视图。
        useTabbarStore().$reset();
        const redirectPath =
          sanitizeRedirectPath(router.currentRoute.value.query.redirect) ??
          sanitizeRedirectPath(userInfo.homePath) ??
          sanitizeRedirectPath(preferences.app.defaultHomePath) ??
          '/';
        const failure = await router.push(redirectPath);
        if (failure && router.currentRoute.value.path === LOGIN_PATH) {
          throw new Error('登录后未能进入目标页面');
        }
      }

      if (userInfo.realName) {
        notification.success({
          description: `${$t('authentication.loginSuccessDesc')}：${userInfo.realName}`,
          duration: 3,
          message: $t('authentication.loginSuccess'),
        });
      }
    } catch (error) {
      // 登录或项目范围初始化失败时，清除本次登录状态并使用统一的提示。
      const code = (error as { code?: string } | null)?.code;
      const timedOut = code === 'ECONNABORTED' || code === 'ETIMEDOUT';
      userInfo = null;
      accessStore.setIsAccessChecked(false);
      accessStore.setAccessMenus([]);
      accessStore.setAccessRoutes([]);
      accessStore.setAccessToken(null);
      accessStore.setRefreshToken(null);
      accessStore.setAccessCodes([]);
      userStore.setUserInfo(null);
      const description = initializing
        ? '用户资料或项目加载失败，请稍后重新登录。'
        : '登录失败，请检查账号密码或服务连接。';
      notification.error({
        description: timedOut ? '服务器响应超时，请稍后重试。' : description,
        duration: 3,
        message: '登录失败',
      });
    } finally {
      loginLoading.value = false;
    }

    return {
      userInfo,
    };
  }

  async function logout(redirect: boolean = true) {
    try {
      await logoutApi();
    } catch {
      // 不做任何处理
    }
    resetAllStores();
    accessStore.setLoginExpired(false);

    const redirectPath = sanitizeRedirectPath(router.currentRoute.value.fullPath);
    const defaultPath = sanitizeRedirectPath(preferences.app.defaultHomePath);
    await router.replace({
      path: LOGIN_PATH,
      query: redirect
        && redirectPath && redirectPath !== defaultPath
        ? { redirect: redirectPath }
        : {},
    });
  }

  async function handleSessionExpired() {
    if (router.currentRoute.value.path === LOGIN_PATH) {
      resetAllStores();
      accessStore.setLoginExpired(false);
      return;
    }

    accessStore.setAccessToken(null);
    if (
      preferences.app.loginExpiredMode === 'modal' &&
      accessStore.isAccessChecked
    ) {
      accessStore.setLoginExpired(true);
      return;
    }

    await logout();
  }

  async function fetchUserInfo() {
    const userInfo = await getUserInfoApi();
    userStore.setUserInfo(userInfo);
    return userInfo;
  }

  function $reset() {
    loginLoading.value = false;
  }

  return {
    $reset,
    authLogin,
    fetchUserInfo,
    handleSessionExpired,
    loginLoading,
    logout,
  };
});
