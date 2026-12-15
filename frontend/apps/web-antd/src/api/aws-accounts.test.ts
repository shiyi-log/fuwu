import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  getAwsAccountsApi,
  getLightsailInstancesApi,
  removeAwsAccountApi,
  saveAwsAccountApi,
  verifyAwsAccountApi,
} from './aws-accounts';
import { awsErrorText } from './aws-errors';
import { sanitizeRequestError } from './request-errors';

const client = vi.hoisted(() => ({
  get: vi.fn(), post: vi.fn(), request: vi.fn(), delete: vi.fn(),
}));
vi.mock('#/api/request', () => ({ requestClient: client }));

describe('AWS 账号接口', () => {
  beforeEach(() => vi.resetAllMocks());

  it('仅提交白名单字段，编辑留空时省略整组凭据', async () => {
    const fields = { name: '演示', region: 'us-east-1' };
    const keys = { accessKeyId: 'fake-access', secretAccessKey: 'fake-secret', sessionToken: 'fake-token' };
    const options = { responseReturn: 'body', timeout: 20_000 };
    await saveAwsAccountApi({ ...fields, ...keys }, { ...keys, ...fields });
    expect(client.post).toHaveBeenCalledExactlyOnceWith('/aws-accounts', { ...fields, ...keys }, options);
    await saveAwsAccountApi({ ...fields, ...keys }, undefined, '123');
    expect(client.request).toHaveBeenCalledExactlyOnceWith('/aws-accounts/123', {
      ...options, method: 'PATCH', data: fields,
    });
    await verifyAwsAccountApi('123');
    expect(client.post).toHaveBeenLastCalledWith('/aws-accounts/123/verify', {}, options);
    await removeAwsAccountApi('123');
    expect(client.delete).toHaveBeenCalledExactlyOnceWith('/aws-accounts/123', options);
  });

  it('按账号及区域查询实例，空列表与异常响应分开处理', async () => {
    client.get.mockResolvedValueOnce({ items: [], regions: ['us-east-1'] })
      .mockResolvedValueOnce({ items: [] }).mockResolvedValueOnce({});
    expect((await getAwsAccountsApi()).regions).toEqual(['us-east-1']);
    await expect(getLightsailInstancesApi('123', 'us-east-1')).resolves.toEqual([]);
    expect(client.get).toHaveBeenLastCalledWith('/aws-accounts/123/instances', {
      responseReturn: 'body', timeout: 30_000, params: { region: 'us-east-1' },
    });
    await expect(getLightsailInstancesApi('123', 'us-east-1')).rejects.toThrow('aws_response_invalid');
  });

  it('凭据错误仅保留约定错误码，不回显服务端原文或请求参数', () => {
    const error = sanitizeRequestError({
      config: { data: 'secret-test' },
      response: { status: 422, data: { code: 'aws_credentials_invalid', message: 'secret-test' } },
    });
    expect(awsErrorText(error, '')).toContain('身份验证失败');
    expect(JSON.stringify(error)).not.toContain('secret-test');
    expect(awsErrorText({ serverCode: 'secret-test' }, '未知错误')).toBe('未知错误');
  });
});
