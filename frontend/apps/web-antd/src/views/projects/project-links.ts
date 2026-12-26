import { computed } from 'vue';
import { useAccess } from '@vben/access';

// 列表快捷入口和项目页导航必须接受相同的权限筛选。
export function useProjectLinks() {
  const { hasAccessByCodes } = useAccess();
  const pages = [
    { key: 'documentation', label: '项目说明' },
    { key: 'releases', label: '发行版本', permission: 'release.storage.read' },
    { key: 'logs', label: '任务与日志', permission: 'logs.read' },
    { key: 'settings', label: '项目设置' },
  ];
  return computed(() => pages.filter(({ permission }) => !permission || hasAccessByCodes([permission])));
}

export function projectLink(id: string, page: string) {
  return `/projects/${encodeURIComponent(id)}/${page}`;
}
