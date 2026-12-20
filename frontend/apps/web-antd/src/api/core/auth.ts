import type { AccountRecord } from '#/api/platform';
import type { FuwuRequestConfig } from '#/api/request';

import { useAccessStore } from '@vben/stores';

import { baseRequestClient, requestClient } from '#/api/request';
import { sanitizeRequestError } from '#/api/request-errors';

export namespace AuthApi {
  /** 登录接口参数 */
  export interface LoginParams {
    username?: string;
    password?: string;
  }

  /** 登录接口返回值 */
  export interface LoginResult {
    accessToken: string;
    expiresAt: number;
    user?: AccountRecord & { homePath: string };
  }

  export interface RefreshTokenResult {
    data: string;
    status: number;
  }

  export interface PasswordResetCodeParams {
    email: string;
  }

  export interface PasswordResetParams extends PasswordResetCodeParams {
    code: string;
    newPassword: string;
  }
}

/**
 * 登录
 */
export async function loginApi(data: AuthApi.LoginParams) {
  try {
    // 高负载时口令校验可能超过默认十秒。仅延长登录请求，不重发口令。
    return await requestClient.post<AuthApi.LoginResult>('/auth/login', data, {
      timeout: 30_000,
    });
  } catch (error) {
    // 只保留经过筛选的错误码，避免将表单、请求头或响应内容传给界面。
    throw sanitizeRequestError(error);
  }
}

/** Send a one-time password reset code to the account email. */
export async function requestPasswordResetCodeApi(data: AuthApi.PasswordResetCodeParams) {
  try {
    return await requestClient.post('/auth/password-reset/code', data);
  } catch {
    throw new Error('验证码发送失败，请稍后重试');
  }
}

/** Reset the account password with a one-time email code. */
export async function resetPasswordWithCodeApi(data: AuthApi.PasswordResetParams) {
  try {
    return await requestClient.post('/auth/password-reset', data);
  } catch {
    throw new Error('密码重置失败，请检查验证码或稍后重试');
  }
}

/**
 * 刷新accessToken
 */
export async function refreshTokenApi() {
  return baseRequestClient.post<AuthApi.RefreshTokenResult>('/auth/refresh', {
    withCredentials: true,
  });
}

/**
 * 退出登录
 */
export async function logoutApi() {
  // Bypass the reauthentication interceptor: an expired session must still be
  // removable locally without recursively triggering another logout request.
  const accessStore = useAccessStore();
  return baseRequestClient.post(
    '/auth/logout',
    {},
    {
      headers: accessStore.accessToken
        ? { Authorization: `Bearer ${accessStore.accessToken}` }
        : undefined,
    },
  );
}

/**
 * 获取用户权限码
 */
export async function getAccessCodesApi(context?: 'login') {
  const config: FuwuRequestConfig = { loginInitialization: context === 'login' };
  return requestClient.get<string[]>('/auth/codes', config);
}
