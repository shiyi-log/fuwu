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
  name: string;
  state: string;
  publicIpAddress: string;
  privateIpAddress: string;
  availabilityZone: string;
  blueprintName: string;
  bundleId: string;
}

const collection = '/aws-accounts';
const accountPath = (id: string) => `${collection}/${encodeURIComponent(id)}`;
const options = { responseReturn: 'body', timeout: 20_000 } as const;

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
    { ...options, timeout: 30_000, params: { region } },
  );
  if (!Array.isArray(data?.items)) throw new Error('aws_response_invalid');
  return data.items;
}
