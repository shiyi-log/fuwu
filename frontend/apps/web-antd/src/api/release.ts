import { requestClient } from '#/api/request';

export type ReleaseChannel = 'beta' | 'stable' | string;

export interface ReleaseProject {
  id?: string;
  key?: string;
  slug?: string;
  name: string;
  repository?: string;
}

export interface ReleaseArtifact {
  name: string;
  key: string;
  size: number;
  sha256: string;
}

export interface ReleaseRecord {
  id?: string;
  project_id?: string;
  project?: string;
  version: string;
  channel: ReleaseChannel;
  repository?: string;
  tag?: string;
  revision: string;
  release_id?: string;
  published_at?: string;
  digest?: string;
  manifest_key?: string;
  status?: string;
  latest?: boolean;
  objectHeadStatus?: string;
  head_status?: string;
  size?: number;
  artifacts?: ReleaseArtifact[];
}

export interface ReleaseJobStatus {
  status: string;
  progress: number;
  jobId: null | string;
  requestId: null | string;
  updatedAt: null | string;
}

export interface ReleaseStorageStatus {
  provider?: string;
  prefix?: string;
  bucket?: string;
  region?: string;
  reachable?: boolean | null;
  connectivityCheckedAt?: null | string;
  read_mode?: string;
  checked_at?: string;
  message?: string;
  projects?: number;
  releases?: number;
  jobs?: Partial<Record<'publish' | 'rollback' | 'validation', ReleaseJobStatus>>;
}

export interface ReleaseAuditDetails {
  status?: string;
  progress?: number;
  before?: Record<string, unknown> | string;
  after?: Record<string, unknown> | string;
  reason?: string;
  digest?: string;
}

export interface ReleaseAuditRecord {
  id?: string;
  action?: string;
  event_type?: string;
  operation?: string;
  status?: string;
  project_id?: string;
  project?: string;
  channel?: ReleaseChannel;
  version?: string;
  object_key?: string;
  digest?: string;
  actor?: string;
  request_id?: string;
  reason?: string;
  progress?: number;
  before?: Record<string, unknown> | string;
  after?: Record<string, unknown> | string;
  created_at?: string;
  message?: string;
  details?: ReleaseAuditDetails;
}

export interface ReleaseCollection<T> {
  items?: T[];
  data?: T[];
  results?: T[];
}

function asList<T>(value: ReleaseCollection<T> | T[] | undefined): T[] {
  if (Array.isArray(value)) return value;
  return value?.items ?? value?.data ?? value?.results ?? [];
}

export async function getReleaseProjectsApi() {
  const response = await requestClient.get<ReleaseCollection<ReleaseProject> | ReleaseProject[]>(
    '/projects',
    { responseReturn: 'body' },
  );
  return asList(response);
}

export async function getReleaseListApi(project: string, channel: string, verifyObjects = true) {
  const response = await requestClient.get<ReleaseCollection<ReleaseRecord> | ReleaseRecord[]>(
    '/releases',
    {
      params: verifyObjects ? { project, channel } : { project, channel, verifyObjects: 'false' },
      responseReturn: 'body',
    },
  );
  return asList(response).map((release) => ({
    ...release,
    head_status: release.objectHeadStatus ?? release.head_status,
  }));
}

export async function getReleaseStorageStatusApi(project: string, channel: string) {
  return requestClient.get<ReleaseStorageStatus>('/release-storage/status', {
    params: { project, channel },
    responseReturn: 'body',
  });
}

export async function getReleaseAuditApi(project: string, channel: string) {
  const response = await requestClient.get<ReleaseAuditRecord[] | ReleaseCollection<ReleaseAuditRecord>>(
    '/release-storage/audit',
    {
      params: { project, channel },
      responseReturn: 'body',
    },
  );
  return asList(response).map((event) => ({
    ...event,
    action: event.event_type ?? event.action ?? event.operation,
    status: event.details?.status ?? event.status,
    progress: event.details?.progress ?? event.progress,
    before: event.details?.before ?? event.before,
    after: event.details?.after ?? event.after,
    reason: event.details?.reason ?? event.reason,
    digest: event.details?.digest ?? event.digest,
  }));
}

function requestId() {
  return typeof crypto !== 'undefined' && 'randomUUID' in crypto
    ? crypto.randomUUID()
    : `fuwu-${Date.now()}`;
}

export interface PublishReleasePayload {
  project: string;
  channel: ReleaseChannel;
  version: string;
  tag?: string;
  revision: string;
  staging_ref: string;
}

export async function publishReleaseApi(payload: PublishReleasePayload) {
  const id = requestId();
  return requestClient.post('/release-storage/publish', payload, {
    headers: { 'Idempotency-Key': id, 'X-Request-ID': id },
    responseReturn: 'body',
  });
}

export interface StageRemoteReleasePayload {
  project: string;
  tag: string;
  staging_ref: string;
  assets: string[];
  manifest: Record<string, unknown>;
}

export interface StageLatestReleasePayload {
  project: string;
  staging_ref: string;
  latest: true;
}

export interface LatestGitHubRelease {
  project: string;
  repository: string;
  tag: string;
  version: string;
  revision: string;
  releaseId: number | string;
  publishedAt?: string | null;
  assets: string[];
  manifest: Record<string, unknown>;
}

export interface SyncLatestGitHubReleaseResult {
  status: 'already_published' | 'current_newer' | 'published';
  latest: LatestGitHubRelease;
  current?: { version: string };
  release?: Partial<ReleaseRecord>;
}

function releaseAssetNames(value: unknown): string[] {
  if (Array.isArray(value)) {
    return value.flatMap((item) => {
      if (typeof item === 'string') return [item];
      if (item && typeof item === 'object') {
        const record = item as Record<string, unknown>;
        const name = record.name ?? record.path;
        return typeof name === 'string' ? [name] : [];
      }
      return [];
    });
  }
  if (!value || typeof value !== 'object') return [];
  return Object.values(value as Record<string, unknown>).flatMap((entry) => {
    if (Array.isArray(entry)) return releaseAssetNames(entry);
    if (entry && typeof entry === 'object') {
      const record = entry as Record<string, unknown>;
      if (typeof record.path === 'string') return [record.path];
      return releaseAssetNames(entry);
    }
    return [];
  });
}

export function normalizeLatestGitHubRelease(response: unknown, project: string): LatestGitHubRelease {
  const payload = (response && typeof response === 'object' && 'release' in response
    ? response.release
    : response) as Partial<LatestGitHubRelease> | undefined;
  const manifest = payload?.manifest;
  if (!payload || typeof payload !== 'object' || !manifest || typeof manifest !== 'object' || Array.isArray(manifest)) {
    throw new Error('latest_release_invalid');
  }
  const manifestAssets = releaseAssetNames((manifest as Record<string, unknown>).assets);
  const assets = manifestAssets.length > 0 ? manifestAssets : releaseAssetNames(payload.assets ?? (payload as Record<string, unknown>).assetNames);
  const projectId = typeof payload.project === 'string' && payload.project ? payload.project : project;
  if (!projectId || !payload.repository || !payload.tag || !payload.version || !payload.revision || payload.releaseId === undefined || assets.length === 0) {
    throw new Error('latest_release_invalid');
  }
  return {
    project: projectId,
    repository: payload.repository,
    tag: payload.tag,
    version: payload.version,
    revision: payload.revision,
    releaseId: payload.releaseId,
    publishedAt: typeof payload.publishedAt === 'string' ? payload.publishedAt : null,
    assets: [...new Set(assets)],
    manifest: manifest as Record<string, unknown>,
  } satisfies LatestGitHubRelease;
}

/**
 * Discover the repository's newest non-draft, non-prerelease GitHub Release.
 * The service resolves GitHub credentials and fetches manifest/checksum
 * metadata server-side; the browser only receives safe release metadata.
 */
export async function getLatestGitHubReleaseApi(project: string) {
  const response = await requestClient.get<unknown>(
    '/release-storage/latest',
    { params: { project }, timeout: 70_000, responseReturn: 'body' },
  );
  return normalizeLatestGitHubRelease(response, project);
}

const DEFAULT_STAGE_REMOTE_TIMEOUT_MS = 15 * 60 * 1000;
const MAX_STAGE_REMOTE_TIMEOUT_MS = 60 * 60 * 1000;

/**
 * Remote staging downloads Docker archives on the server and may take several
 * minutes. Keep the timeout configurable for slower deployments while
 * bounding it so a misconfigured Vite variable cannot leave a request open
 * indefinitely.
 */
export function getStageRemoteTimeoutMs(value = import.meta.env.VITE_FUWU_STAGE_REMOTE_TIMEOUT_MS) {
  const parsed = Number(value);
  if (!Number.isFinite(parsed) || parsed < 60_000) {
    return DEFAULT_STAGE_REMOTE_TIMEOUT_MS;
  }
  return Math.min(Math.floor(parsed), MAX_STAGE_REMOTE_TIMEOUT_MS);
}

export async function stageRemoteReleaseApi(payload: StageRemoteReleasePayload) {
  const id = requestId();
  return requestClient.post('/release-storage/stage-remote', payload, {
    headers: { 'Idempotency-Key': id, 'X-Request-ID': id },
    timeout: getStageRemoteTimeoutMs(),
    responseReturn: 'body',
  });
}

/** Discover and stage the newest formal release entirely on the server. */
export async function stageLatestReleaseApi(payload: StageLatestReleasePayload) {
  const id = requestId();
  return requestClient.post('/release-storage/stage-remote', payload, {
    headers: { 'Idempotency-Key': id, 'X-Request-ID': id },
    timeout: getStageRemoteTimeoutMs(),
    responseReturn: 'body',
  });
}

/** 后台任务的状态及终态发行信息。 */
export interface ReleaseSyncJob {
  jobId: string;
  status: 'queued' | 'running' | 'succeeded' | 'failed';
  progress: number;
  message: string;
  errorCode: string | null;
  project: string;
  channel: ReleaseChannel;
  updatedAt: string;
  result: (SyncLatestGitHubReleaseResult & { statusCode: number }) | null;
}

function normalizeSyncJob(
  job: ReleaseSyncJob,
  project: string,
  channel: ReleaseChannel,
  expectedId?: string,
): ReleaseSyncJob {
  if (
    !job || !/^[a-f0-9]{32}$/.test(job.jobId) ||
    (expectedId && job.jobId !== expectedId) ||
    job.project !== project || job.channel !== channel ||
    !['queued', 'running', 'succeeded', 'failed'].includes(job.status)
  ) throw new Error('release_sync_job_invalid');
  if (job.status !== 'succeeded') return job;
  if (!job.result || !['already_published', 'current_newer', 'published'].includes(job.result.status)) {
    throw new Error('release_sync_job_invalid');
  }
  try {
    const latest = normalizeLatestGitHubRelease(job.result.latest, project);
    if (latest.project === project) return { ...job, result: { ...job.result, latest } };
  } catch {
    // 已完成任务的结果损坏时终止查询，避免无限重试。
  }
  throw new Error('release_sync_job_invalid');
}

export async function syncLatestGitHubReleaseApi(project: string, channel: ReleaseChannel) {
  const response = await requestClient.post<{ job: ReleaseSyncJob }>(
    '/release-storage/sync-latest',
    { project, channel },
    { timeout: 30_000, responseReturn: 'body' },
  );
  return normalizeSyncJob(response.job, project, channel);
}

export async function getReleaseSyncJobApi(jobId: string, project: string, channel: ReleaseChannel) {
  const response = await requestClient.get<{ job: ReleaseSyncJob }>(
    `/release-storage/sync-jobs/${encodeURIComponent(jobId)}`,
    { params: { project }, responseReturn: 'body' },
  );
  return normalizeSyncJob(response.job, project, channel, jobId);
}

export interface RollbackReleasePayload {
  project: string;
  channel: ReleaseChannel;
  version?: string;
  release_id?: string;
  confirm: true;
  reason: string;
}

export async function rollbackReleaseApi(payload: RollbackReleasePayload) {
  const id = requestId();
  return requestClient.post('/release-storage/rollback', payload, {
    headers: { 'Idempotency-Key': id, 'X-Request-ID': id },
    responseReturn: 'body',
  });
}
