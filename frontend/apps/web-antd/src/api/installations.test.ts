import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  createInstallationApi, getInstallationApi, getInstallationsApi, planInstallationApi,
  type InstallationJob, type InstallationPlan, type InstallationRequest,
} from './installations';

const client = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('#/api/request', () => ({ requestClient: client }));

const release = {
  project: 'tron', version: '1.0.0', channel: 'stable', artifact: 'tron.tar.gz', region: 'ap-southeast-1',
};
const selection = { ...release, accountKey: 'b'.repeat(32) };
const server = { action: 'reuse', serverName: 'sg-01' } as const;
const plan: InstallationPlan = {
  ...server, planId: 'a'.repeat(64), instanceRef: 'a'.repeat(64), profileName: 'Tron', healthPath: '/health', port: 8080,
};
const reuse: InstallationRequest = {
  ...selection, ...server, planId: plan.planId, requestId: '1'.repeat(32), instanceRef: plan.instanceRef,
};
const create: InstallationRequest = {
  ...selection, planId: 'b'.repeat(64), requestId: '2'.repeat(32), action: 'create', instanceRef: '', serverName: 'sg-02',
  blueprint: 'ubuntu_24_04', bundle: 'mini', zone: 'ap-southeast-1a', price: 5, confirmBilling: true,
};
const job: InstallationJob = {
  ...release, ...server, jobId: '3'.repeat(32), status: 'running', progress: 40,
  message: '安装中', errorCode: null, createdAt: '2026-12-17T01:00:00Z', updatedAt: '2026-12-17T01:00:01Z',
};
const options = { responseReturn: 'body', timeout: 65_000 };

describe('一键安装接口', () => {
  beforeEach(() => vi.resetAllMocks());

  it('规划只传选中的账号、区域和发行，复用计划不会带入旧的计费确认或命令', async () => {
    client.post.mockResolvedValueOnce(plan).mockResolvedValueOnce({ job });
    const input = { ...create, ...reuse, command: 'unused' };
    await expect(planInstallationApi(input)).resolves.toEqual(plan);
    expect(client.post).toHaveBeenNthCalledWith(1, '/installations/plan', selection, options);
    await expect(createInstallationApi(input)).resolves.toEqual(job);
    expect(client.post).toHaveBeenNthCalledWith(2, '/installations', reuse, options);
  });

  it('新机显式确认后提交套餐和价格，保持幂等标识并过滤额外字段', async () => {
    client.post.mockResolvedValueOnce({ ...plan, action: 'create', planId: create.planId, instanceRef: '', serverName: create.serverName })
      .mockResolvedValueOnce({ job: { ...job, action: 'create', serverName: create.serverName } });
    await expect(planInstallationApi(selection)).resolves.toMatchObject({ action: 'create' });
    const input = { ...create, command: 'unused', port: 1000 };
    await expect(createInstallationApi(input)).resolves.toMatchObject({ action: 'create' });
    expect(client.post).toHaveBeenLastCalledWith('/installations', create, options);
  });

  it('无有效计划编号时拒绝展示和提交，避免缺少已核对的计划', async () => {
    client.post.mockResolvedValueOnce({ ...plan, planId: undefined });
    await expect(planInstallationApi(selection)).rejects.toThrow('installation_plan_invalid');
    for (const payload of [create, reuse]) {
      await expect(createInstallationApi({ ...payload, planId: ' ' })).rejects.toThrow('installation_request_invalid');
    }
    expect(client.post).toHaveBeenCalledOnce();
  });

  it('拒绝无计费确认、无幂等标识和缺少复用实例标识的请求', async () => {
    const invalid = { ...create, confirmBilling: false } as unknown as InstallationRequest;
    await expect(createInstallationApi(invalid)).rejects.toThrow('installation_billing_invalid');
    await expect(createInstallationApi({ ...create, blueprint: 'ubuntu_22_04' })).rejects.toThrow('installation_billing_invalid');
    await expect(createInstallationApi({ ...reuse, requestId: '' })).rejects.toThrow('installation_request_invalid');
    await expect(createInstallationApi({ ...reuse, instanceRef: '' })).rejects.toThrow('installation_request_invalid');
    expect(client.post).not.toHaveBeenCalled();
  });

  it('拒绝缺少实例标识、方案类型异常或健康检查配置不完整的计划', async () => {
    for (const change of [{ action: 'create' }, { instanceRef: '' }, { action: 'new' }, { port: 0 }, { healthPath: '' }]) {
      client.post.mockResolvedValueOnce({ ...plan, ...change });
      await expect(planInstallationApi(selection)).rejects.toThrow('installation_plan_invalid');
    }
  });

  it('拒绝被替换的目标、安装方式和发行版本', async () => {
    for (const change of [{ serverName: 'other' }, { action: 'create' }, { project: 'other' }, { version: '2.0.0' }]) {
      client.post.mockResolvedValueOnce({ job: { ...job, ...change } });
      await expect(createInstallationApi(reuse)).rejects.toThrow('installation_job_invalid');
    }
  });

  it('查询历史和单个任务均要求项目与任务匹配', async () => {
    const finished = { ...job, status: 'succeeded', accessUrl: 'https://example.com/', progress: 100 };
    const config = { params: { project: 'tron' }, responseReturn: 'body' };
    client.get.mockResolvedValueOnce({ items: [job] }).mockResolvedValueOnce({ job: finished })
      .mockResolvedValueOnce({ items: [job] }).mockResolvedValueOnce({ job });
    await expect(getInstallationsApi('tron')).resolves.toEqual([job]);
    expect(client.get).toHaveBeenNthCalledWith(1, '/installations', config);
    await expect(getInstallationApi(job.jobId, 'tron')).resolves.toEqual(finished);
    expect(client.get).toHaveBeenNthCalledWith(2, `/installations/${job.jobId}`, config);
    await expect(getInstallationsApi('heyue')).rejects.toThrow('installation_jobs_invalid');
    await expect(getInstallationApi('4'.repeat(32), 'tron')).rejects.toThrow('installation_job_invalid');
  });

  it('拒绝非法进度及包含凭证或非 HTTP 协议的访问地址', async () => {
    for (const change of [
      { progress: -1 }, { progress: 101 }, { accessUrl: 'javascript:void(0)' },
      { accessUrl: 'https://user@example.com' }, { accessUrl: '//example.com' },
    ]) {
      client.get.mockResolvedValueOnce({ items: [{ ...job, ...change }] });
      await expect(getInstallationsApi(release.project)).rejects.toThrow('installation_jobs_invalid');
    }
  });
});
