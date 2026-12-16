import { requestClient } from '#/api/request';

export interface DeploymentTarget {
  id: string;
  name: string;
  project: string;
  channel: string;
}

export interface DeploymentRequest {
  project: string;
  version: string;
  channel: string;
  artifact: string;
  targetId: string;
  requestId: string;
}

export interface DeploymentJob extends Omit<DeploymentRequest, 'requestId'> {
  jobId: string;
  targetName: string;
  sha256: string;
  size: number;
  status: 'queued' | 'running' | 'succeeded' | 'failed';
  progress: number;
  message: string;
  errorCode: string | null;
  createdAt: string;
  updatedAt: string;
  actor: string;
}

function validJob(job: DeploymentJob, project: string) {
  return (
    job?.project === project &&
    !!job.jobId &&
    ['queued', 'running', 'succeeded', 'failed'].includes(job.status) &&
    Number.isFinite(job.progress) &&
    job.progress >= 0 &&
    job.progress <= 100
  );
}

export async function getDeploymentTargetsApi(project: string): Promise<DeploymentTarget[]> {
  const data = await requestClient.get<{ items: DeploymentTarget[] }>('/deployments/targets', {
    params: { project },
    responseReturn: 'body',
  });
  if (!Array.isArray(data?.items) || data.items.some((target) => target?.project !== project)) {
    throw new Error('deployment_targets_invalid');
  }
  return data.items;
}

export async function getDeploymentsApi(project: string): Promise<DeploymentJob[]> {
  const data = await requestClient.get<{ items: DeploymentJob[] }>('/deployments', {
    params: { project },
    responseReturn: 'body',
  });
  if (!Array.isArray(data?.items) || data.items.some((job) => !validJob(job, project))) {
    throw new Error('deployment_jobs_invalid');
  }
  return data.items;
}

export async function createDeploymentApi(payload: DeploymentRequest): Promise<DeploymentJob> {
  const { project, version, channel, artifact, targetId, requestId } = payload;
  if (!/^[a-f0-9]{32}$/.test(requestId)) throw new Error('deployment_request_id_invalid');
  // 仅发送已选的发行和目标标识，连接信息由服务端配置。
  const data = await requestClient.post<{ job: DeploymentJob }>(
    '/deployments',
    { project, version, channel, artifact, targetId, requestId },
    { responseReturn: 'body' },
  );
  const job = data?.job;
  if (
    !validJob(job, project) ||
    job.version !== version ||
    job.channel !== channel ||
    job.artifact !== artifact ||
    job.targetId !== targetId
  ) {
    throw new Error('deployment_job_invalid');
  }
  return job;
}
