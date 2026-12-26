export type PermissionDefinition = { code: string; label: string; group: string };

export const permissionDefinitions: readonly PermissionDefinition[] = [
  { code: 'release.storage.read', label: '发行读取', group: '发行与部署' },
  { code: 'release.storage.publish', label: '发行发布', group: '发行与部署' },
  { code: 'release.storage.rollback', label: '发行回滚', group: '发行与部署' },
  { code: 'release.storage.deploy', label: '服务器部署', group: '发行与部署' },
  { code: 'projects.manage', label: '项目管理', group: '项目与日志' },
  { code: 'logs.read', label: '运营日志读取', group: '项目与日志' },
  { code: 'users.manage', label: '账号管理', group: '账号与云资源' },
  { code: 'aws.accounts.manage', label: 'AWS 账号管理', group: '账号与云资源' },
  { code: 'settings.manage', label: '系统设置管理', group: '平台管理' },
  { code: 'fuwu.update.manage', label: '系统更新管理', group: '平台管理' },
];
export const definitionByCode = new Map(permissionDefinitions.map((item) => [item.code, item]));
