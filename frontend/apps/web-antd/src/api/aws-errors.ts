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
  ['aws_access_denied', 'AWS 拒绝了请求，请检查当前操作所需的 Lightsail 权限。'],
  ['aws_throttled', 'AWS 请求过于频繁，请稍后再试。'],
  ['aws_timeout', 'AWS 响应超时，请稍后重试。'],
  ['aws_unavailable', '暂时无法连接 AWS，请稍后重试。'],
  ['aws_response_invalid', 'AWS 响应异常，请稍后重试。'],
  ['aws_pagination_limit', '实例分页查询超出限制，无法展示完整列表。'],
  ['lightsail_instance_changed', '实例状态或地址已变更，请关闭弹窗并刷新实例后重试。'],
  ['invalid_lightsail_instance', '无法识别实例或部署配置，请刷新后重新选择。'],
  ['lightsail_host_keys_unavailable', '暂时无法获取 SSH 主机公钥，请稍后刷新实例。'],
  ['install_plan_changed', '服务器分配已变化，请重新获取安装计划并确认。'],
  ['install_profile_unavailable', '项目安装配置不可用，请联系管理员检查配置。'],
  ['install_artifact_unsupported', '安装配置不支持该制品，请选择其他制品。'],
  ['install_billing_required', '创建服务器需要重新核对套餐并确认计费。'],
  ['install_probe_failed', '无法确认已有服务器的安装状态，请核对后重新预览。'],
  ['install_target_busy', '该服务器正在执行任务，请稍后重新获取安装计划。'],
  ['install_invalid', '请检查项目、发行版本和服务器配置。'],
  ['idempotency_conflict', '请求编号已用于不同参数，请先核对已有任务。'],
  ['invalid_lightsail_options', '请选择该区域可用的镜像、可用区和套餐。'],
  ['lightsail_create_failed', 'AWS 未能完成创建，请在 AWS 控制台核对结果。'],
  ['lightsail_create_invalid', '请检查服务器名称、区域、镜像和套餐等创建参数。'],
  ['lightsail_options_changed', '可选配置已变化，请重新加载并核对套餐、月费。'],
  ['lightsail_create_uncertain', '暂时无法确认服务器是否已创建。请先刷新实例并在 AWS 核实结果，避免重复计费。'],
  ['lightsail_create_conflict', '服务器名称或创建请求发生冲突，请先刷新实例并核对已有服务器。'],
  ['lightsail_credentials_unavailable', '无法准备专属 SSH 凭证，请联系管理员检查服务端配置和文件权限。'],
  ['deploy_login_failed', 'SSH 登录失败，请核对服务器状态、网络连接、部署账号和 SSH 凭证。'],
  ['deploy_profile_unavailable', 'SSH 配置已不可用，请刷新配置或联系管理员核对专属凭证。'],
  ['deploy_target_conflict', '部署目标与已有配置冲突，请联系管理员核对目标。'],
  ['invalid_deploy_config', '服务端部署配置无效，请联系管理员检查 SSH 配置和文件权限。'],
  ['secure_transport_required', '请通过 HTTPS 或本机连接管理 AWS 账号。'],
]);

export function awsErrorText(error: unknown, fallback: string) {
  const safe = error as SafeRequestError | null;
  if (safe?.serverCode && awsErrors.has(safe.serverCode)) return awsErrors.get(safe.serverCode)!;
  if (safe?.status === 403) return '当前账号无权执行此操作，请联系管理员检查授权。';
  return fallback;
}
