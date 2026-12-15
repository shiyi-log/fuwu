import type { SafeRequestError } from './request-errors';

// 仅根据约定的错误码展示固定文案，避免把 AWS 返回内容或凭据带到页面。
export const awsErrors = new Map([
  ['aws_account_invalid', '请检查账号名称、区域和凭据格式。'],
  ['aws_account_name_conflict', '账号名称已使用，请选择其他名称。'],
  ['aws_account_not_found', '账号已移除，请刷新账号列表。'],
  ['aws_account_conflict', '账号信息已变更，请刷新账号列表后重试。'],
  ['aws_account_mismatch', '新凭据属于其他 AWS 账号。请检查凭据或另行添加账号。'],
  ['aws_accounts_unavailable', 'AWS 账号配置暂时无法读写，请检查服务端存储。'],
  ['aws_credentials_invalid', '身份验证失败，请核对访问密钥和临时凭据。'],
  ['aws_credentials_expired', '凭据已过期，请编辑账号并更新凭据。'],
  ['aws_region_invalid', '请选择支持 Lightsail 的区域。'],
  ['aws_access_denied', 'AWS 拒绝了请求。查看实例需要 lightsail:GetInstances 权限。'],
  ['aws_throttled', 'AWS 请求过于频繁，请稍后再试。'],
  ['aws_timeout', 'AWS 响应超时，请稍后重试。'],
  ['aws_unavailable', '暂时无法连接 AWS，请稍后重试。'],
  ['aws_response_invalid', 'AWS 响应异常，请稍后重试。'],
  ['aws_pagination_limit', '实例分页查询超出限制，无法展示完整列表。'],
  ['secure_transport_required', '请通过 HTTPS 或本机连接管理 AWS 账号。'],
]);

export function awsErrorText(error: unknown, fallback: string) {
  const safe = error as SafeRequestError | null;
  if (safe?.serverCode && awsErrors.has(safe.serverCode)) return awsErrors.get(safe.serverCode)!;
  if (safe?.status === 403) return '缺少 AWS 账号管理权限。';
  return fallback;
}
