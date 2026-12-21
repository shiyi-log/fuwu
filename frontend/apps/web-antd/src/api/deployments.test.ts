import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  createDeploymentApi,
  getDeploymentRecordsApi,
  getDeploymentTargetsApi,
  getDeploymentsApi,
  registerManualDeploymentApi,
  removeDeploymentTargetApi,
  type DeploymentJob,
} from './deployments';

const client = vi.hoisted(() => ({ delete: vi.fn(), get: vi.fn(), post: vi.fn() }));
vi.mock('#/api/request', () => ({ requestClient: client }));

const target = { id: 'web-01', name: '网站一号', project: 'demo', channel: 'stable' };
const selection = {
  project: target.project,
  version: '1.0.0',
  channel: target.channel,
  artifact: 'demo.tar.gz',
  targetId: target.id,
};
const payload = { ...selection, requestId: '1'.repeat(32) };
const job: DeploymentJob = {
  ...selection,
  jobId: '2'.repeat(32),
  targetName: target.name,
  sha256: '3'.repeat(64),
  size: 4096,
  status: 'queued',
  progress: 0,
  message: '已排队',
  errorCode: null,
  createdAt: '2026-12-15T09:00:00Z',
  updatedAt: '2026-12-15T09:00:00Z',
  actor: 'operator',
};

describe('服务器部署接口', () => {
  beforeEach(() => vi.resetAllMocks());

  it('按项目读取目标和任务记录', async () => {
    const options = { params: { project: 'demo' }, responseReturn: 'body' };
    client.get.mockResolvedValueOnce({ items: [target] }).mockResolvedValueOnce({ items: [job] });
    await expect(getDeploymentTargetsApi('demo')).resolves.toEqual({ items: [target], unavailable: [] });
    await expect(getDeploymentsApi('demo')).resolves.toEqual([job]);
    expect(client.get).toHaveBeenNthCalledWith(1, '/deployments/targets', { ...options, timeout: 25_000 });
    expect(client.get).toHaveBeenNthCalledWith(2, '/deployments', options);
  });

  it('按日期读取每日测试版部署记录', async () => {
    const record = { ...job, channel: 'beta', deploymentDate: '2026-12-19' };
    client.get.mockResolvedValueOnce({ items: [record] });
    await expect(getDeploymentRecordsApi({ project: 'demo', dateFrom: '2026-12-19' })).resolves.toEqual([record]);
    expect(client.get).toHaveBeenCalledExactlyOnceWith('/deployment-records', {
      params: { channel: 'beta', project: 'demo', dateFrom: '2026-12-19' },
      responseReturn: 'body',
    });
  });

  it('拒绝无效的每日部署记录', async () => {
    client.get.mockResolvedValueOnce({ items: [{ ...job, channel: 'beta', deploymentDate: 'not-a-date' }] });
    await expect(getDeploymentRecordsApi()).rejects.toThrow('deployment_records_invalid');
  });

  it('失效目标单独返回，拒绝跨项目、非导入和重复标识的失效目标', async () => {
    const invalid = { ...target, id: 'ls-broken', source: 'lightsail' };
    const groups = { items: [target], unavailable: [invalid] };
    client.get.mockResolvedValueOnce(groups);
    await expect(getDeploymentTargetsApi('demo')).resolves.toEqual(groups);
    for (const change of [{ project: 'other' }, { source: undefined }, { id: target.id }]) {
      client.get.mockResolvedValueOnce({ items: [target], unavailable: [{ ...invalid, ...change }] });
      await expect(getDeploymentTargetsApi('demo')).rejects.toThrow('deployment_targets_invalid');
    }
  });

  it('拒绝混入其他项目的目标和任务', async () => {
    client.get
      .mockResolvedValueOnce({ items: [target, { ...target, project: 'other' }] })
      .mockResolvedValueOnce({ items: [job, { ...job, project: 'other' }] });
    await expect(getDeploymentTargetsApi('demo')).rejects.toThrow('deployment_targets_invalid');
    await expect(getDeploymentsApi('demo')).rejects.toThrow('deployment_jobs_invalid');
  });

  it('按项目和目标标识移除本地部署目标，响应必须明确确认删除', async () => {
    client.delete.mockResolvedValueOnce({ deleted: true }).mockResolvedValueOnce({ deleted: false });
    await removeDeploymentTargetApi('demo', 'sg/01');
    expect(client.delete).toHaveBeenCalledExactlyOnceWith('/deployments/targets/sg%2F01', {
      params: { project: 'demo' }, responseReturn: 'body',
    });
    await expect(removeDeploymentTargetApi('demo', 'sg')).rejects.toThrow(
      'deployment_target_removal_unconfirmed',
    );
  });

  it('仅提交指定的六个字段并保留重试用的幂等键', async () => {
    client.post.mockResolvedValue({ job });
    const form = { ...payload, address: 'unused.example', command: 'unused' };
    await expect(createDeploymentApi(form)).resolves.toEqual(job);
    expect(client.post).toHaveBeenCalledExactlyOnceWith('/deployments', payload, {
      responseReturn: 'body',
    });
  });

  it('幂等键格式错误时不提交请求', async () => {
    await expect(createDeploymentApi({ ...payload, requestId: '' })).rejects.toThrow(
      'deployment_request_id_invalid',
    );
    expect(client.post).not.toHaveBeenCalled();
  });

  it.each([
    { project: 'other' },
    { version: '1.0.1' },
    { channel: 'beta' },
    { artifact: 'other.tar.gz' },
    { targetId: 'web-02' },
    { status: 'unknown' },
    { progress: 101 },
  ])('拒绝与请求不符或进度无效的任务 %j', async (overrides) => {
    client.post.mockResolvedValue({ job: { ...job, ...overrides } });
    await expect(createDeploymentApi(payload)).rejects.toThrow(/^deployment_job_invalid$/);
  });
});

it('手工补登记允许未知制品，拒绝将自动任务当成登记回执', async () => {
  const record = {
    ...job, source: 'manual', jobId: 'manual-' + 'f'.repeat(32), targetId: '', artifact: '', sha256: '',
    deploymentDate: '2026-01-01', deployedAt: '2026-01-01T00:00:00Z', progress: 100, status: 'succeeded', size: null,
  };
  const body = { project: job.project, targetName: job.targetName, version: job.version, channel: 'stable' as const,
    requestId: 'e'.repeat(32), deployedAt: '2026-01-01T00:00:00.000Z' };
  client.post.mockResolvedValueOnce({ record });
  await expect(registerManualDeploymentApi(body)).resolves.toEqual(record);
  expect(client.post).toHaveBeenLastCalledWith('/deployment-records', expect.objectContaining(body), { responseReturn: 'body' });
  client.get.mockResolvedValueOnce({ items: [record] });
  await expect(getDeploymentRecordsApi({ channel: 'stable', includeManual: true })).resolves.toEqual([record]);
  client.post.mockResolvedValueOnce({ record: { ...record, source: 'automatic' } });
  await expect(registerManualDeploymentApi(body)).rejects.toThrow('manual_deployment_unconfirmed');
});
