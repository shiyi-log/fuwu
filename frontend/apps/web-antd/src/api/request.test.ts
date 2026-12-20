import { afterEach, describe, expect, it, vi } from 'vitest';

const notifyError = vi.hoisted(() => vi.fn());
const handleSessionExpired = vi.hoisted(() => vi.fn());
const loginState = vi.hoisted(() => ({ loginLoading: false }));

vi.mock('ant-design-vue', () => ({ message: { error: notifyError } }));
vi.mock('#/store', () => ({ useAuthStore: () => ({ ...loginState, handleSessionExpired }) }));
vi.mock('@vben/stores', () => ({ useAccessStore: () => ({ accessToken: 'test-token' }) }));

import { getLatestGitHubReleaseApi, getReleaseSyncJobApi, syncLatestGitHubReleaseApi } from './release';
import { requestClient } from './request';
import { getAccessCodesApi, loginApi } from './core/auth';
import { getUserInfoApi } from './core/user';
import { listProjectsApi } from './platform';

const adapter = requestClient.instance.defaults.adapter;

function rejectRequest(status: number, code: string) {
  requestClient.instance.defaults.adapter = async (config) => {
    throw { config, response: { status, data: { code }, headers: {} } };
  };
}

afterEach(() => {
  loginState.loginLoading = false;
  requestClient.instance.defaults.adapter = adapter;
  vi.clearAllMocks();
  vi.restoreAllMocks();
});

describe('系统更新查询', () => {
  it.each(['/system-update', '/system-update/jobs/job-1'])('保留 %s 的 502，交给页面恢复', async (path) => {
    rejectRequest(502, 'bad_gateway');
    await expect(requestClient.get(path, { responseReturn: 'body' })).rejects.toMatchObject({ status: 502 });
    expect(notifyError).not.toHaveBeenCalled();
    expect(handleSessionExpired).not.toHaveBeenCalled();
  });

  it('状态查询 401 仍触发会话过期处理', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    rejectRequest(401, 'unauthorized');
    await expect(requestClient.get('/system-update/jobs/job-1')).rejects.toMatchObject({ status: 401 });
    expect(handleSessionExpired).toHaveBeenCalledOnce();
  });
});

describe('登录请求', () => {
  it.each([undefined, 'invalid'])('错误缺少有效请求配置时仍保留安全的状态码（%s）', async (config) => {
    requestClient.instance.defaults.adapter = async () => {
      throw { config, response: { status: 503, data: {}, headers: {} } };
    };
    await expect(requestClient.get('/projects')).rejects.toMatchObject({ status: 503 });
    expect(notifyError).toHaveBeenCalledOnce();
  });

  it('旧版登录的第二个请求较晚失败时仍由表单统一提示', async () => {
    loginState.loginLoading = true;
    let rejectLater!: () => void;
    requestClient.instance.defaults.adapter = (config) => {
      const error = { config, response: { status: 503, data: {}, headers: {} } };
      if (config.url === '/user/info') return Promise.reject(error);
      return new Promise((_resolve, reject) => {
        rejectLater = () => reject(error);
      });
    };
    const profile = getUserInfoApi('login');
    const codes = getAccessCodesApi('login');
    await expect(profile).rejects.toMatchObject({ status: 503 });
    loginState.loginLoading = false;
    rejectLater();
    await expect(codes).rejects.toMatchObject({ status: 503 });
    expect(notifyError).not.toHaveBeenCalled();
  });

  it.each([listProjectsApi, getAccessCodesApi, getUserInfoApi])('初始化与普通查询并发失败时只提示普通查询的错误', async (query) => {
    rejectRequest(503, 'unavailable');
    loginState.loginLoading = true;
    await Promise.all([
      expect(query('login')).rejects.toMatchObject({ status: 503 }),
      expect(query()).rejects.toMatchObject({ status: 503 }),
    ]);
    expect(notifyError).toHaveBeenCalledOnce();
  });

  it('登录时普通项目请求的 401 仍会触发会话过期处理', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    rejectRequest(401, 'authentication_required');
    loginState.loginLoading = true;
    await expect(listProjectsApi('login')).rejects.toMatchObject({ status: 401 });
    expect(handleSessionExpired).not.toHaveBeenCalled();
    await expect(listProjectsApi()).rejects.toMatchObject({ status: 401 });
    expect(handleSessionExpired).toHaveBeenCalledOnce();
  });

  it.each([401, 503])('失败时只交给登录表单提示（%s）', async (status) => {
    const submit = vi.fn(async (config) => {
      throw { config, response: { status, data: {}, headers: {} } };
    });
    requestClient.instance.defaults.adapter = submit;
    await expect(loginApi({ username: 'tester', password: 'fixture' }))
      .rejects.toMatchObject({ status });
    expect(submit).toHaveBeenCalledOnce();
    expect(submit.mock.calls[0]![0].headers.has('Authorization')).toBe(false);
    expect(handleSessionExpired).not.toHaveBeenCalled();
    expect(notifyError).not.toHaveBeenCalled();
  });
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
