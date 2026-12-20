/**
 * 该文件可自行根据业务逻辑进行调整
 */
import type { RequestClientConfig, RequestClientOptions } from '@vben/request';

import { useAppConfig } from '@vben/hooks';
import { preferences } from '@vben/preferences';
import {
  authenticateResponseInterceptor,
  defaultResponseInterceptor,
  errorMessageResponseInterceptor,
  RequestClient,
} from '@vben/request';
import { useAccessStore } from '@vben/stores';

import { message } from 'ant-design-vue';

import { useAuthStore } from '#/store';

import { refreshTokenApi } from './core';
import { rejectWithSanitizedRequestError } from './request-errors';

const { apiURL } = useAppConfig(import.meta.env, import.meta.env.PROD);

// 标记只保存在本次请求配置中，不写入 HTTP 头或查询参数。
export type FuwuRequestConfig = RequestClientConfig & { loginInitialization?: boolean };

function isLoginRequest(config?: FuwuRequestConfig) {
  return config?.url === '/auth/login' || config?.loginInitialization === true;
}

function createRequestClient(baseURL: string, options?: RequestClientOptions) {
  const client = new RequestClient({
    ...options,
    baseURL,
  });

  /**
   * 重新认证逻辑
   */
  async function doReAuthenticate() {
    console.warn('Access token or refresh token is invalid or expired. ');
    const authStore = useAuthStore();
    await authStore.handleSessionExpired();
  }

  /**
   * 刷新token逻辑
   */
  async function doRefreshToken() {
    const accessStore = useAccessStore();
    const resp = await refreshTokenApi();
    const newToken = resp.data;
    accessStore.setAccessToken(newToken);
    return newToken;
  }

  function formatToken(token: null | string) {
    return token ? `Bearer ${token}` : null;
  }

  // 请求头处理
  client.addRequestInterceptor({
    fulfilled: async (config) => {
      const accessStore = useAccessStore();

      if (config.url === '/auth/login') {
        config.headers.delete('Authorization');
      } else {
        config.headers.Authorization = formatToken(accessStore.accessToken);
      }
      config.headers['Accept-Language'] = preferences.app.locale;
      return config;
    },
  });

  // 处理返回的响应数据格式
  client.addResponseInterceptor(
    defaultResponseInterceptor({
      codeField: 'code',
      dataField: 'data',
      successCode: 0,
    }),
  );

  const session = authenticateResponseInterceptor({
    client,
    doReAuthenticate,
    doRefreshToken,
    enableRefreshToken: preferences.app.enableRefreshToken,
    formatToken,
  });
  client.addResponseInterceptor({
    rejected(error) {
      // 登录表单的 401 由表单处理，避免触发会话重置或自动重放登录请求。
      if (isLoginRequest(error?.config) || !session.rejected) throw error;
      return session.rejected(error);
    },
  });

  // 通用的错误处理,如果没有进入上面的错误处理逻辑，就会进入这里
  client.addResponseInterceptor(
    errorMessageResponseInterceptor((msg: string, error) => {
      // The interceptor receives the original Axios error.  Only use its
      // bounded HTTP status here; response bodies and request config may carry
      // credentials or other user data.
      const status = error?.response?.status;
      if (status === 401 || isLoginRequest(error?.config)) {
        // 登录由表单统一提示，其余 401 由会话过期流程处理。
        return;
      }
      const { method, url = '' } = error?.config ?? {};
      // 系统更新页自行展示查询状态，重启期间不要每次重试都弹出全局提示。
      if (method === 'get' && (url === '/system-update' || url.startsWith('/system-update/jobs/'))) return;
      // 对象存储表单就地展示固定提示，避免同一次保存再弹出通用错误。
      if (url === '/settings/storage') return;
      // AWS 与安装页面按当前账号、区域或项目展示错误，避免旧请求干扰新查询。
      if (/^\/(?:aws-accounts|installations)(?:\/|$)/.test(url) ||
        url === '/deployments/profiles' || url.startsWith('/deployments/targets/')) return;
      // 发行页在对应项目卡片内展示错误，轮询重试期间也不重复弹窗。
      if (
        (method === 'get' && (url === '/release-storage/latest' || url.startsWith('/release-storage/sync-jobs/'))) ||
        (method === 'post' && url === '/release-storage/sync-latest')
      ) return;
      if (
        status === 409 &&
        (error?.response?.data?.code === 'release_conflict' ||
          error?.response?.data?.code === 'immutable_object_conflict')
      ) {
        message.error('该版本已存在且摘要不同，不能覆盖 immutable Release。请使用新的版本号。');
        return;
      }
      message.error(msg);
    }),
  );

  // UI handlers and router guards must never receive Axios request config,
  // which can contain an Authorization header or a password form payload.
  client.addResponseInterceptor({
    rejected: rejectWithSanitizedRequestError,
  });

  return client;
}

export const requestClient = createRequestClient(apiURL, {
  responseReturn: 'data',
});

export const baseRequestClient = new RequestClient({ baseURL: apiURL });
