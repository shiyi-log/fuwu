import type { SafeRequestError } from '../request-errors';

import { beforeEach, describe, expect, it, vi } from 'vitest';

import { loginApi } from './auth';

const client = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock('#/api/request', () => ({ requestClient: client }));
vi.mock('@vben/stores', () => ({ useAccessStore: vi.fn() }));

const credentials = { password: 'password-canary', username: 'test-user' };

describe('登录接口', () => {
  beforeEach(() => vi.resetAllMocks());

  it('只提交一次登录请求，超时为 30 秒，并原样返回包含用户信息的结果', async () => {
    const result = {
      accessToken: 'test-token',
      expiresAt: 1_800_000_000,
      user: {
        active: true,
        displayName: '测试账号',
        homePath: '/projects',
        id: 'test-account',
        permissions: ['release.storage.read'],
        project_ids: ['test-project'],
        roles: ['viewer'],
        username: credentials.username,
      },
    };
    client.post.mockResolvedValueOnce(result);

    await expect(loginApi(credentials)).resolves.toBe(result);
    expect(client.post).toHaveBeenCalledExactlyOnceWith(
      '/auth/login',
      credentials,
      expect.objectContaining({ timeout: 30_000 }),
    );
  });

  it.each(['ECONNABORTED', 'ETIMEDOUT', 'unknown-code-canary'])(
    '登录失败时不重试，也不暴露原始请求或响应（%s）',
    async (code) => {
      client.post.mockRejectedValueOnce({
        code,
        config: {
          data: credentials,
          headers: { Authorization: 'Bearer header-canary' },
        },
        message: 'message-canary',
        request: { body: 'request-canary' },
        response: { data: { token: 'response-canary' } },
      });

      let rejected: unknown;
      try {
        await loginApi(credentials);
      } catch (error) {
        rejected = error;
      }

      expect(client.post).toHaveBeenCalledOnce();
      expect(rejected).toBeInstanceOf(Error);
      const error = rejected as SafeRequestError;
      // Error 的消息和原始异常可能不会出现在 JSON 序列化结果中。
      expect(error.message.trim()).not.toBe('');
      expect(error.message).not.toContain('canary');
      expect(JSON.stringify(error)).not.toContain('canary');
      for (const key of ['cause', 'config', 'request', 'response']) {
        expect(error).not.toHaveProperty(key);
      }
      if (error.code !== undefined) {
        expect(['ECONNABORTED', 'ETIMEDOUT']).toContain(error.code);
        expect(error.code).toBe(code);
      }
    },
  );
});
