import type { FuwuRequestConfig } from '#/api/request';

import { requestClient } from '#/api/request';

export interface ProjectRecord {
  id: string;
  name: string;
  repository: string;
  description?: string;
  public_api?: string;
  build_instructions?: string;
  active: boolean;
  created_at?: string;
}

export interface ProjectDocumentation {
  project: string;
  repository: string;
  path: string;
  sha?: string | null;
  sourceUrl?: string;
  content: string;
}

export interface GithubAuthorization {
  authorized: boolean;
  login?: string | null;
  node_id?: string | null;
  scopes?: string[];
  authorizedAt?: string | null;
  permissionCheck?: {
    repository: string;
    contents: 'read';
    metadata: 'read';
    readOnly: boolean;
  };
}

export interface AccountRecord {
  id: string;
  username: string;
  displayName: string;
  active: boolean;
  roles: string[];
  permissions: string[];
  directPermissions?: string[];
  project_ids: null | string[];
  createdAt?: string;
}

export interface RoleRecord {
  id: string;
  name: string;
  permissions: string[];
}

export interface OperationLog {
  id: number | string;
  created_at: string;
  level: string;
  category: string;
  action: string;
  actor: string;
  request_id: string;
  project_id?: string;
  channel?: string;
  status_code?: number;
  method?: string;
  route?: string;
  duration_ms?: number;
}

export interface SystemSettings {
  appName: string;
  timezone: string;
  defaultChannel: 'beta' | 'stable';
  logRetentionDays: number;
  readOnly: Record<string, boolean | null | number | string>;
  storage: ObjectStorageSettings;
  version: string;
}

export interface RuntimeStatus {
  status: 'healthy' | 'degraded' | 'unavailable';
  checkedAt: string;
  components: {
    application: { status: 'healthy' | 'unavailable'; version: string };
    database: { status: 'healthy' | 'unavailable'; latencyMs: number; releaseRepositoryLatencyMs: number };
    objectStorage: {
      status: 'healthy' | 'unavailable' | 'not_configured';
      provider: string;
      bucket: string | null;
      region: string | null;
      reachable: boolean | null;
      connectivityCheckedAt: string | null;
    };
  };
}

export interface ObjectStorageSettings {
  destinationLocked?: boolean;
  bucket: string;
  region: string;
  endpoint: string;
  prefix: string;
  credentialsConfigured: boolean;
  credentialSource: string;
  accessKeyHint?: string | null;
  secretAccessKeyConfigured?: boolean;
  sessionTokenConfigured?: boolean;
}

export interface ObjectStorageSettingsPayload {
  bucket: string;
  region: string;
  endpoint: string;
  prefix: string;
  accessKeyId: string;
  secretAccessKey: string;
  sessionToken: string;
}

export async function listProjectsApi(context?: 'login') {
  const config: FuwuRequestConfig = {
    loginInitialization: context === 'login',
    responseReturn: 'body',
  };
  const data = await requestClient.get<{ items: ProjectRecord[] }>('/projects', config);
  return data.items;
}

export function getProjectDocumentationApi(id: string) {
  return requestClient.get<ProjectDocumentation>(`/projects/${encodeURIComponent(id)}/documentation`, { responseReturn: 'body' });
}

export function createProjectApi(data: Pick<ProjectRecord, 'description' | 'id' | 'name' | 'repository'>) {
  return requestClient.post('/projects', data, { responseReturn: 'body' });
}

export function updateProjectApi(id: string, data: Partial<Pick<ProjectRecord, 'active' | 'build_instructions' | 'description' | 'name' | 'public_api'>>) {
  return requestClient.request(`/projects/${encodeURIComponent(id)}`, { data, method: 'PATCH', responseReturn: 'body' });
}

export function getGithubAuthorizationApi() {
  return requestClient.get<GithubAuthorization>('/settings/github-authorization', { responseReturn: 'body' });
}

export function authorizeGithubApi(token: string) {
  return requestClient.post<GithubAuthorization>('/settings/github-authorization', { token }, { responseReturn: 'body' });
}

export function checkGithubAuthorizationApi() {
  return requestClient.post<GithubAuthorization>('/settings/github-authorization/check', {}, { responseReturn: 'body' });
}

export function revokeGithubAuthorizationApi() {
  return requestClient.request<GithubAuthorization>('/settings/github-authorization', { method: 'DELETE', responseReturn: 'body' });
}

export async function listAccountsApi() {
  const data = await requestClient.get<{ items: AccountRecord[] }>('/users', { responseReturn: 'body' });
  return data.items;
}

export function createAccountApi(data: Record<string, unknown>) {
  return requestClient.post('/users', data, { responseReturn: 'body' });
}

export function updateAccountApi(id: string, data: Record<string, unknown>) {
  return requestClient.request(`/users/${encodeURIComponent(id)}`, { data, method: 'PATCH', responseReturn: 'body' });
}

export function resetAccountPasswordApi(id: string, password: string) {
  return requestClient.post(`/users/${encodeURIComponent(id)}/password`, { password }, { responseReturn: 'body' });
}

export function changePasswordApi(currentPassword: string, newPassword: string) {
  return requestClient.post('/auth/password', { currentPassword, newPassword }, { responseReturn: 'body' });
}

export async function listRolesApi() {
  const data = await requestClient.get<{ items: RoleRecord[] }>('/roles', { responseReturn: 'body' });
  return data.items;
}

export async function listLogsApi(params: { category?: string; channel?: string; level?: string; limit?: number; project?: string }) {
  const data = await requestClient.get<{ items: OperationLog[] }>('/logs', { params, responseReturn: 'body' });
  return data.items;
}

export function getSystemSettingsApi() {
  return requestClient.get<SystemSettings>('/settings', { responseReturn: 'body' });
}

export function getRuntimeStatusApi() {
  return requestClient.get<RuntimeStatus>('/runtime-status', { responseReturn: 'body' });
}

export type SystemSettingsUpdate = Pick<
  SystemSettings,
  'appName' | 'defaultChannel' | 'logRetentionDays' | 'timezone'
>;

export function updateSystemSettingsApi(settings: SystemSettingsUpdate) {
  const { appName, defaultChannel, logRetentionDays, timezone } = settings;
  const data = { appName, defaultChannel, logRetentionDays, timezone };
  return requestClient.request('/settings', { data, method: 'PATCH', responseReturn: 'body' });
}

export function updateObjectStorageSettingsApi(data: ObjectStorageSettingsPayload) {
  return requestClient.request<ObjectStorageSettings>('/settings/storage', {
    data,
    method: 'PATCH',
    responseReturn: 'body',
  });
}
