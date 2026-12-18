import type { SafeRequestError } from './request-errors';

const invalidSettings = '请核对 Bucket、区域、对象前缀和凭据格式。使用 AWS S3 时请将 Endpoint 留空，自定义地址须经管理员允许。';

// 只使用约定的错误码，避免显示原始响应或表单中的密钥。
export const storageErrors = new Map([
  ['invalid_storage_settings', invalidSettings],
  ['storage_destination_locked', '已有发行记录，存储目标已锁定。请刷新页面核对当前目标，切换存储前需完成迁移和校验。'],
  ['release_mutation_in_progress', '发行操作正在进行，请在完成后重试。'],
  ['credentials_unavailable', '存储凭据不可用，请检查已保存的凭据或重新填写完整的访问密钥。'],
  ['credential_storage_unavailable', '服务器无法读写凭据文件，请联系管理员检查存储目录及权限。'],
  ['secure_transport_required', '请通过 HTTPS 或 localhost 页面保存对象存储设置。'],
]);

export function storageErrorText(error: unknown) {
  const safe = error as SafeRequestError | null;
  if (safe?.serverCode && storageErrors.has(safe.serverCode)) return storageErrors.get(safe.serverCode)!;
  switch (safe?.status) {
    case 401: return '';
    case 403: return '当前账号无权保存对象存储设置，请联系超级管理员。';
    case 409: return '存储设置与当前状态冲突，请刷新页面后核对。';
    case 422: return invalidSettings;
    case 503: return '对象存储服务暂时不可用，请稍后重试。';
    default: return '对象存储设置保存失败，请刷新页面核对保存结果。';
  }
}
