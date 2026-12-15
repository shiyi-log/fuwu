import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  createDeploymentApi,
  getDeploymentTargetsApi,
  getDeploymentsApi,
  type DeploymentJob,
} from './deployments';

const client = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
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
    await expect(getDeploymentTargetsApi('demo')).resolves.toEqual([target]);
    await expect(getDeploymentsApi('demo')).resolves.toEqual([job]);
    expect(client.get).toHaveBeenNthCalledWith(1, '/deployments/targets', options);
    expect(client.get).toHaveBeenNthCalledWith(2, '/deployments', options);
  });

  it('拒绝混入其他项目的目标和任务', async () => {
    client.get
      .mockResolvedValueOnce({ items: [target, { ...target, project: 'other' }] })
      .mockResolvedValueOnce({ items: [job, { ...job, project: 'other' }] });
    await expect(getDeploymentTargetsApi('demo')).rejects.toThrow('deployment_targets_invalid');
    await expect(getDeploymentsApi('demo')).rejects.toThrow('deployment_jobs_invalid');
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
