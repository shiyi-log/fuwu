import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  createLightsailServerApi,
  getAwsAccountsApi,
  getDeploymentProfilesApi,
  getLightsailInstancesApi,
  getLightsailOptionsApi,
  importLightsailTargetApi,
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
      responseReturn: 'body', timeout: 65_000, params: { region: 'us-east-1' },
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

  it('按项目和渠道读取 SSH 配置，导入只提交白名单标识', async () => {
    const params = { project: 'site', channel: 'beta' } as const;
    const profile = { id: 'site-ssh', name: '站点' };
    client.get.mockResolvedValueOnce({ items: [profile] }).mockResolvedValueOnce({ items: [{}] });
    await expect(getDeploymentProfilesApi(params.project, params.channel)).resolves.toEqual([profile]);
    expect(client.get).toHaveBeenCalledWith('/deployments/profiles', {
      responseReturn: 'body', timeout: 20_000, params,
    });
    await expect(getDeploymentProfilesApi(params.project, params.channel)).rejects.toThrow('deployment_profiles_invalid');
    const request = {
      ...params, accountKey: 'key', region: 'us-east-1', instanceRef: 'a'.repeat(64), profileId: profile.id,
    };
    const result = {
      created: false,
      target: { ...params, source: 'lightsail', id: 'target', name: '目标' },
    };
    client.post.mockResolvedValueOnce(result);
    const input = { ...request, publicIpAddress: '1.2.3.4', host: 'example.invalid', secretAccessKey: 'test' };
    await expect(importLightsailTargetApi(input)).resolves.toEqual(result);
    expect(client.post).toHaveBeenCalledExactlyOnceWith('/deployments/targets/lightsail', request, {
      responseReturn: 'body', timeout: 65_000,
    });
    for (const mutation of [{ channel: 'stable' }, { project: 'other' }, { source: 'other' }, { id: '' }]) {
      client.post.mockResolvedValueOnce({ ...result, target: { ...result.target, ...mutation } });
      await expect(importLightsailTargetApi(request)).rejects.toThrow('deployment_import_invalid');
    }
  });

  it.each([
    ['lightsail_instance_changed', '刷新实例'],
    ['deploy_profile_unavailable', '刷新配置'],
    ['deploy_target_conflict', '已有配置冲突'],
    ['invalid_deploy_config', '部署配置无效'],
    ['deploy_login_failed', 'SSH 登录失败'],
  ])('只展示导入错误 %s 的本地提示', (code, text) => {
    const error = sanitizeRequestError({ response: { status: 409, data: { code, message: 'raw-secret' } } });
    expect(awsErrorText(error, '')).toContain(text);
    expect(JSON.stringify(error)).not.toContain('raw-secret');
  });

  it('默认套餐必须是唯一且经验证的 2 核 4 GB 规格', async () => {
    const plan = { id: 'medium_3_0', name: 'Medium', price: 24, cpuCount: 2, ramSizeInGb: 4, isDefault: true };
    const options = { zones: ['us-east-1a'], blueprints: [{ id: 'ubuntu', name: 'Ubuntu' }], bundles: [plan] };
    client.get.mockResolvedValueOnce(options);
    await expect(getLightsailOptionsApi('123', 'us-east-1')).resolves.toEqual(options);
    for (const bundles of [
      [plan, { ...plan, id: 'medium_4_0' }],
      [{ ...plan, ramSizeInGb: 8 }],
      [{ ...plan, cpuCount: '2' }],
      [{ ...plan, isDefault: 'true' }],
    ]) {
      client.get.mockResolvedValueOnce({ ...options, bundles });
      await expect(getLightsailOptionsApi('123', 'us-east-1')).rejects.toThrow('aws_response_invalid');
    }
  });

  it('创建服务器只提交已确认的选项和请求标识，拒绝无效月费和错误的返回身份', async () => {
    const request = {
      region: 'us-east-1', project: 'demo', channel: 'stable', name: 'web',
      zone: 'us-east-1a', blueprint: 'ubuntu', bundle: 'small', price: 5, requestId: 'a'.repeat(32),
    } as const;
    const options = {
      zones: [request.zone], blueprints: [{ id: request.blueprint, name: 'Ubuntu' }],
      bundles: [{ id: request.bundle, name: 'Small', price: request.price }],
    };
    client.get.mockResolvedValueOnce(options)
      .mockResolvedValueOnce({ ...options, bundles: [{ ...options.bundles[0], price: '5' }] });
    await expect(getLightsailOptionsApi('123', request.region)).resolves.toEqual(options);
    expect(client.get).toHaveBeenCalledWith('/aws-accounts/123/lightsail/options', {
      responseReturn: 'body', timeout: 40_000, params: { region: request.region },
    });
    await expect(getLightsailOptionsApi('123', request.region)).rejects.toThrow('aws_response_invalid');
    const result = { name: request.name, region: request.region, status: 'submitted' };
    client.post.mockResolvedValueOnce(result).mockResolvedValueOnce({ ...result, name: 'other' });
    const input = { ...request, userData: 'secret', accessKeyId: 'test' };
    await expect(createLightsailServerApi('123', input)).resolves.toEqual(result);
    await expect(createLightsailServerApi('123', { ...request, requestId: 'bad' })).rejects.toThrow('lightsail_request_id_invalid');
    expect(client.post).toHaveBeenCalledExactlyOnceWith('/aws-accounts/123/lightsail/servers', request, {
      responseReturn: 'body', timeout: 60_000,
    });
    await expect(createLightsailServerApi('123', request)).rejects.toThrow('aws_response_invalid');
  });
});
