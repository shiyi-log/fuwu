import { requestClient } from '#/api/request';

export interface InstallationSelection {
  project: string;
  channel: string;
  version: string;
  artifact: string;
  accountKey: string;
  region: string;
}

export interface InstallationPlan {
  notice?: string;
  action: 'create' | 'reuse';
  serverName: string;
  instanceRef: string;
  planId: string;
  profileName: string;
  healthPath: string;
  port: number;
}

export type InstallationRequest = InstallationSelection & {
  requestId: string;
  serverName: string;
  instanceRef: string;
  planId: string;
} & (
  | { action: 'reuse' }
  | {
      action: 'create';
      zone: string;
      blueprint: string;
      bundle: string;
      price: number;
      confirmBilling: true;
    }
);

export interface InstallationJob extends Omit<InstallationSelection, 'accountKey'> {
  jobId: string;
  action: InstallationPlan['action'];
  serverName: string;
  status: 'queued' | 'running' | 'failed' | 'succeeded';
  progress: number;
  message: string;
  createdAt: string;
  updatedAt: string;
  errorCode: null | string;
  accessUrl?: string;
  targetId?: string;
}

const collection = '/installations';
// 计划与提交都要重新核对云实例，允许服务端完成分区查询和登录检查。
const options = { responseReturn: 'body', timeout: 65_000 } as const;
const idPattern = /^[a-f0-9]{32}$/;

function selectFields(selection: InstallationSelection) {
  const { project, channel, version, artifact, accountKey, region } = selection;
  return { project, channel, version, artifact, accountKey, region };
}

function hasText(value: unknown): value is string {
  return typeof value === 'string' && value.trim().length > 0;
}

function validServer({ action, serverName, instanceRef, planId }: InstallationRequest | InstallationPlan) {
  return typeof planId === 'string' && /^[a-f0-9]{64}$/.test(planId) && hasText(serverName) && (
    (action === 'create' && instanceRef === '') ||
    (action === 'reuse' && typeof instanceRef === 'string' && /^[a-f0-9]{64}$/.test(instanceRef))
  );
}

function validAddress(value: unknown) {
  if (!hasText(value)) return false;
  try {
    const url = new URL(value);
    return ['https:', 'http:'].includes(url.protocol) && !url.username && !url.password;
  } catch {
    return false;
  }
}

function validJob(job: InstallationJob, project: string) {
  return job?.project === project &&
    typeof job.jobId === 'string' && idPattern.test(job.jobId) &&
    ['create', 'reuse'].includes(job.action) &&
    ['stable', 'beta'].includes(job.channel) &&
    [job.serverName, job.region, job.version, job.artifact, job.createdAt, job.updatedAt].every(hasText) &&
    ['queued', 'running', 'failed', 'succeeded'].includes(job.status) &&
    Number.isFinite(job.progress) && job.progress >= 0 && job.progress <= 100 &&
    typeof job.message === 'string' &&
    (job.errorCode === null || hasText(job.errorCode)) &&
    (job.accessUrl === undefined || job.accessUrl === '' || validAddress(job.accessUrl));
}

export async function planInstallationApi(payload: InstallationSelection) {
  const plan = await requestClient.post<InstallationPlan>(
    `${collection}/plan`, selectFields(payload), options,
  );
  if (!plan || !validServer(plan) || !hasText(plan.profileName) ||
    !hasText(plan.healthPath) || !plan.healthPath.startsWith('/') ||
    !Number.isInteger(plan.port) || plan.port < 1 || plan.port > 65_535) {
    throw new Error('installation_plan_invalid');
  }
  return plan;
}

export async function createInstallationApi(payload: InstallationRequest) {
  const { requestId, action, instanceRef, serverName, planId } = payload;
  if (!idPattern.test(requestId) || !validServer(payload)) {
    throw new Error('installation_request_invalid');
  }
  const selection = selectFields(payload);
  const body = { ...selection, requestId, action, instanceRef, serverName, planId };
  // 复用计划绝不携带新机配置。计费确认必须来自当次明确选择。
  if (payload.action === 'create') {
    const { zone, blueprint, bundle, price, confirmBilling } = payload;
    if (confirmBilling !== true || blueprint !== 'ubuntu_24_04' || ![zone, bundle].every(hasText) ||
      !Number.isFinite(price) || price <= 0) {
      throw new Error('installation_billing_invalid');
    }
    Object.assign(body, { zone, blueprint, bundle, price, confirmBilling });
  }
  const data = await requestClient.post<{ job: InstallationJob }>(collection, body, options);
  const job = data?.job;
  if (!validJob(job, selection.project) || job.channel !== selection.channel ||
    job.version !== selection.version || job.artifact !== selection.artifact ||
    job.region !== selection.region || job.action !== action || job.serverName !== serverName) {
    throw new Error('installation_job_invalid');
  }
  return job;
}

export async function getInstallationsApi(project: string) {
  const data = await requestClient.get<{ items: InstallationJob[] }>(
    collection, { params: { project }, responseReturn: 'body' },
  );
  if (!Array.isArray(data?.items) || data.items.some((job) => !validJob(job, project))) {
    throw new Error('installation_jobs_invalid');
  }
  return data.items;
}

export async function getInstallationApi(jobId: string, project: string) {
  if (!idPattern.test(jobId)) throw new Error('installation_job_invalid');
  const data = await requestClient.get<{ job: InstallationJob }>(
    `${collection}/${jobId}`, { params: { project }, responseReturn: 'body' },
  );
  if (!validJob(data?.job, project) || data.job.jobId !== jobId) {
    throw new Error('installation_job_invalid');
  }
  return data.job;
}
