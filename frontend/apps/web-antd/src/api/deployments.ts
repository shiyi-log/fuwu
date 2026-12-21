import { requestClient } from '#/api/request';

export interface DeploymentTarget {
  id: string;
  name: string;
  project: string;
  channel: string;
  source?: 'lightsail';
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

export interface DeploymentRecord extends Omit<DeploymentJob, 'size'> {
  deploymentDate: string;
  deployedAt?: string;
  source?: 'automatic' | 'manual';
  size: null | number;
}

export interface ManualDeploymentRequest {
  project: string;
  channel: 'stable' | 'beta';
  version: string;
  deployedAt: string;
  targetName: string;
  artifact?: string;
  sha256?: string;
  requestId: string;
}

export interface DeploymentRecordQuery {
  includeManual?: boolean;
  project?: string;
  channel?: 'beta' | 'stable';
  dateFrom?: string;
  dateTo?: string;
  status?: DeploymentJob['status'];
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

function validRecord(record: DeploymentRecord, channel: string) {
  return (
    !!record?.project && !!record.jobId &&
    record.channel === channel &&
    /^\d{4}-\d{2}-\d{2}$/.test(record.deploymentDate) &&
    ['queued', 'running', 'succeeded', 'failed'].includes(record.status) &&
    Number.isFinite(record.progress) && record.progress >= 0 && record.progress <= 100 &&
    !!record.targetName && !!record.version &&
    (record.source === 'manual'
      ? /^manual-[a-f0-9]{32}$/.test(record.jobId) && record.status === 'succeeded' &&
        !!record.deployedAt && typeof record.artifact === 'string' && typeof record.sha256 === 'string'
      : !!record.targetId && !!record.artifact)
  );
}

export async function getDeploymentTargetsApi(project: string) {
  const data = await requestClient.get<{ items: DeploymentTarget[]; unavailable?: DeploymentTarget[] }>(
    '/deployments/targets', { timeout: 25_000, params: { project }, responseReturn: 'body' },
  );
  const { items, unavailable = [] } = data ?? {};
  if (!Array.isArray(items) || !Array.isArray(unavailable) ||
    items.some((target) => target?.project !== project) ||
    unavailable.some((target) => target?.project !== project || target.source !== 'lightsail')) {
    throw new Error('deployment_targets_invalid');
  }
  const ids = new Set([...items, ...unavailable].map((target) => target.id));
  if (ids.size !== items.length + unavailable.length) throw new Error('deployment_targets_invalid');
  return { items, unavailable };
}

export async function removeDeploymentTargetApi(project: string, targetId: string) {
  const data = await requestClient.delete<{ deleted: true }>(
    `/deployments/targets/${encodeURIComponent(targetId)}`,
    { params: { project }, responseReturn: 'body' },
  );
  if (data?.deleted !== true) throw new Error('deployment_target_removal_unconfirmed');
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

export async function getDeploymentRecordsApi(
  query: DeploymentRecordQuery = {},
): Promise<DeploymentRecord[]> {
  const data = await requestClient.get<{ items: DeploymentRecord[] }>('/deployment-records', {
    params: { channel: 'beta', ...query },
    responseReturn: 'body',
  });
  const channel = query.channel ?? 'beta';
  if (!Array.isArray(data?.items) || data.items.some((record) => !validRecord(record, channel))) {
    throw new Error('deployment_records_invalid');
  }
  return data.items;
}

export async function registerManualDeploymentApi(payload: ManualDeploymentRequest) {
  const { project, channel, version, targetName, deployedAt, artifact, sha256, requestId } = payload;
  const data = await requestClient.post<{ record: DeploymentRecord }>(
    '/deployment-records',
    { project, channel, version, targetName, deployedAt, artifact, sha256, requestId },
    { responseReturn: 'body' },
  );
  const record = data?.record;
  if (!record || record.source !== 'manual' || !validRecord(record, channel) ||
    record.project !== project || record.version !== version || record.targetName !== targetName ||
    !record.deployedAt || Date.parse(record.deployedAt) !== Math.floor(Date.parse(deployedAt) / 1000) * 1000 ||
    record.artifact !== (artifact || '') || record.sha256 !== (sha256 || '').toLowerCase()) {
    throw new Error('manual_deployment_unconfirmed');
  }
  return record;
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
