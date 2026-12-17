import { afterEach, describe, expect, it, vi } from 'vitest';

const notifyError = vi.hoisted(() => vi.fn());
const handleSessionExpired = vi.hoisted(() => vi.fn());

vi.mock('ant-design-vue', () => ({ message: { error: notifyError } }));
vi.mock('#/store', () => ({ useAuthStore: () => ({ handleSessionExpired }) }));
vi.mock('@vben/stores', () => ({ useAccessStore: () => ({ accessToken: 'test-token' }) }));

import { getLatestGitHubReleaseApi, getReleaseSyncJobApi, syncLatestGitHubReleaseApi } from './release';
import { requestClient } from './request';

const adapter = requestClient.instance.defaults.adapter;

function rejectRequest(status: number, code: string) {
  requestClient.instance.defaults.adapter = async (config) => {
    throw { config, response: { status, data: { code }, headers: {} } };
  };
}

afterEach(() => {
  requestClient.instance.defaults.adapter = adapter;
  vi.clearAllMocks();
  vi.restoreAllMocks();
});

describe('发行请求的错误提示', () => {
  it.each([
    () => getLatestGitHubReleaseApi('shop'),
    () => syncLatestGitHubReleaseApi('shop', 'stable'),
    () => getReleaseSyncJobApi('job-1', 'shop', 'stable'),
  ])('交给页面提示缺少清单，不触发全局弹窗', async (check) => {
    rejectRequest(422, 'remote_manifest_missing');

    await expect(check()).rejects.toMatchObject({
      status: 422,
      serverCode: 'remote_manifest_missing',
    });
    expect(notifyError).not.toHaveBeenCalled();
  });

  it('其他发行请求仍显示全局提示', async () => {
    rejectRequest(500, 'internal_error');

    await expect(requestClient.get('/releases')).rejects.toMatchObject({ status: 500 });
    expect(notifyError).toHaveBeenCalledOnce();
  });

  it('后台检查仍走统一会话过期流程', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    rejectRequest(401, 'authentication_required');

    await expect(getLatestGitHubReleaseApi('shop')).rejects.toMatchObject({ status: 401 });
    expect(handleSessionExpired).toHaveBeenCalledOnce();
    expect(notifyError).not.toHaveBeenCalled();
  });
});

describe('一键安装请求的错误提示', () => {
  it('轮询失败交给对应项目展示，避免重复弹窗', async () => {
    rejectRequest(409, 'install_plan_changed');
    await expect(requestClient.get('/installations')).rejects.toMatchObject({
      serverCode: 'install_plan_changed',
      status: 409,
    });
    expect(notifyError).not.toHaveBeenCalled();
  });
});
