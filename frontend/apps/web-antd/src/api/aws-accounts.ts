import { requestClient } from '#/api/request';

export interface AwsAccount {
  id: string;
  name: string;
  region: string;
  accountId: string;
  arn: string;
  verifiedAt: string;
  updatedAt: string;
  temporary: boolean;
}

export interface AwsCredentials {
  accessKeyId: string;
  secretAccessKey: string;
  sessionToken?: string;
}

export interface LightsailInstance {
  instanceRef?: string;
  managed?: boolean;
  loginReady?: boolean;
  project?: string;
  channel?: 'stable' | 'beta';
  name: string;
  state: string;
  publicIpAddress: string;
  privateIpAddress: string;
  availabilityZone: string;
  blueprintName: string;
  bundleId: string;
}

export interface LightsailBundle {
  id: string;
  name: string;
  price: number;
  cpuCount?: number;
  ramSizeInGb?: number;
  isDefault?: boolean;
}

export interface LightsailServerOptions {
  zones: string[];
  blueprints: { id: string; name: string }[];
  bundles: LightsailBundle[];
}

export interface LightsailServerRequest {
  region: string;
  project: string;
  channel: 'stable' | 'beta';
  name: string;
  zone: string;
  blueprint: string;
  bundle: string;
  price: number;
  requestId: string;
}

export interface LightsailDeploymentProfile {
  id: string;
  name: string;
}

export interface LightsailImportRequest {
  project: string;
  channel: 'stable' | 'beta';
  accountKey: string;
  region: string;
  instanceRef: string;
  profileId: string;
}

interface LightsailImportResult {
  created: boolean;
  target: {
    id: string;
    name: string;
    project: string;
    channel: string;
    source: 'lightsail';
  };
}

const collection = '/aws-accounts';
const accountPath = (id: string) => `${collection}/${encodeURIComponent(id)}`;
const options = { responseReturn: 'body', timeout: 20_000 } as const;
// 实例查询和导入都包含 AWS 分页查询及 SSH 就绪检查。
const instanceOptions = { ...options, timeout: 65_000 };

export async function getAwsAccountsApi() {
  const data = await requestClient.get<{ items: AwsAccount[]; regions: string[] }>(
    collection, options,
  );
  if (!Array.isArray(data?.items) || !Array.isArray(data.regions) || !data.regions.length) {
    throw new Error('aws_response_invalid');
  }
  return data;
}

export function saveAwsAccountApi(
  account: Pick<AwsAccount, 'name' | 'region'>,
  credentials: AwsCredentials | undefined,
  id?: string,
) {
  const data = {
    name: account.name,
    region: account.region,
    ...(credentials && {
      accessKeyId: credentials.accessKeyId,
      secretAccessKey: credentials.secretAccessKey,
      ...(credentials.sessionToken && { sessionToken: credentials.sessionToken }),
    }),
  };
  return id
    ? requestClient.request<AwsAccount>(accountPath(id), { ...options, method: 'PATCH', data })
    : requestClient.post<AwsAccount>(collection, data, options);
}

export function verifyAwsAccountApi(id: string) {
  return requestClient.post<AwsAccount>(`${accountPath(id)}/verify`, {}, options);
}

export function removeAwsAccountApi(id: string) {
  return requestClient.delete<{ deleted: true }>(accountPath(id), options);
}

export async function getLightsailInstancesApi(id: string, region: string) {
  const data = await requestClient.get<{ items: LightsailInstance[] }>(
    `${accountPath(id)}/instances`,
    { ...instanceOptions, params: { region } },
  );
  if (!Array.isArray(data?.items)) throw new Error('aws_response_invalid');
  return data.items;
}

export async function getLightsailOptionsApi(id: string, region: string) {
  const data = await requestClient.get<LightsailServerOptions>(
    `${accountPath(id)}/lightsail/options`, { ...options, timeout: 40_000, params: { region } },
  );
  if (
    !Array.isArray(data?.zones) || data.zones.some((zone) => typeof zone !== 'string' || !zone) ||
    !Array.isArray(data.blueprints) || !Array.isArray(data.bundles) ||
    [...data.blueprints, ...data.bundles].some((item) =>
      !item || typeof item.id !== 'string' || !item.id || typeof item.name !== 'string' || !item.name,
    ) ||
    data.bundles.some((item) =>
      !Number.isFinite(item.price) || item.price <= 0 ||
      (item.cpuCount !== undefined && (!Number.isSafeInteger(item.cpuCount) || item.cpuCount <= 0)) ||
      (item.ramSizeInGb !== undefined && (!Number.isFinite(item.ramSizeInGb) || item.ramSizeInGb <= 0)) ||
      (item.isDefault !== undefined && typeof item.isDefault !== 'boolean') ||
      (item.isDefault && (item.cpuCount !== 2 || item.ramSizeInGb !== 4)),
    ) || data.bundles.filter((item) => item.isDefault).length > 1
  ) throw new Error('aws_response_invalid');
  return data;
}

export async function createLightsailServerApi(id: string, request: LightsailServerRequest) {
  const { region, project, channel, name, zone, blueprint, bundle, price, requestId } = request;
  if (!/^[a-f0-9]{32}$/.test(requestId)) throw new Error('lightsail_request_id_invalid');
  const data = await requestClient.post<{ name: string; region: string; status: 'submitted' }>(
    `${accountPath(id)}/lightsail/servers`,
    { region, project, channel, name, zone, blueprint, bundle, price, requestId },
    { ...options, timeout: 60_000 },
  );
  if (data?.status !== 'submitted' || data.name !== name || data.region !== region) {
    throw new Error('aws_response_invalid');
  }
  return data;
}

export async function getDeploymentProfilesApi(project: string, channel: string) {
  const data = await requestClient.get<{ items: LightsailDeploymentProfile[] }>(
    '/deployments/profiles', { ...options, params: { project, channel } },
  );
  if (!Array.isArray(data?.items) || data.items.some((item) =>
    !item || typeof item.id !== 'string' || !item.id || typeof item.name !== 'string' || !item.name,
  )) throw new Error('deployment_profiles_invalid');
  return data.items;
}

export async function importLightsailTargetApi(request: LightsailImportRequest) {
  // 只提交实例快照及配置标识，由服务端重新查询实例并确定 SSH 连接地址。
  const { project, channel, accountKey, region, instanceRef, profileId } = request;
  const data = await requestClient.post<LightsailImportResult>(
    '/deployments/targets/lightsail',
    { project, channel, accountKey, region, instanceRef, profileId },
    instanceOptions,
  );
  const target = data?.target;
  if (
    typeof data?.created !== 'boolean' || target?.source !== 'lightsail' ||
    typeof target.id !== 'string' || !target.id || typeof target.name !== 'string' || !target.name ||
    target.project !== project || target.channel !== channel
  ) throw new Error('deployment_import_invalid');
  return data;
}
