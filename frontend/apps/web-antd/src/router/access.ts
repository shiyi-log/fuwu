import type { GenerateMenuAndRoutesOptions } from '@vben/types';
import type { MenuRecordRaw } from '@vben/types';
import type { Router, RouteRecordRaw } from 'vue-router';

import { generateAccessible } from '@vben/access';
import { BookOpenText, Inbox, List, Settings } from '@vben/icons';
import { useAccessStore, useUserStore } from '@vben/stores';

import { getAccessCodesApi, listProjectsApi } from '#/api';
import { accessRoutes } from '#/router/routes';

/**
 * 保留 `/projects` 直达路由，并把项目工作区收拢到同一个可折叠菜单。
 * 合成父级只负责菜单分组，历史入口仍由原路由承载。
 */
function buildProjectMenu(
  projectRoutes: RouteRecordRaw[],
  projectsEntry: RouteRecordRaw,
): MenuRecordRaw {
  return {
    name: '项目列表',
    // 复用原项目列表路由作为分组入口，搜索命中父项时不会导航到虚构地址。
    path: '/projects',
    children: [
      {
        name: '全部项目',
        path: '/projects',
        parent: '/projects',
        parents: ['/projects'],
        children: [],
      },
      ...projectRoutes.map((route) => ({
        name: String(route.meta?.title || route.name),
        path: String(route.redirect || route.path),
        parent: '/projects',
        parents: ['/projects'],
        children: [],
      })),
    ],
    icon: projectsEntry.meta?.icon,
    order: projectsEntry.meta?.order,
  };
}

async function generateAccess(
  options: GenerateMenuAndRoutesOptions,
  accessCodes?: string[],
  context?: 'login',
) {
  const [projects, codes] = await Promise.all([
    listProjectsApi(context),
    accessCodes ?? getAccessCodesApi(context),
  ]);
  useAccessStore().setAccessCodes(codes);
  const projectNameCounts = new Map<string, number>();
  for (const project of projects) {
    projectNameCounts.set(
      project.name,
      (projectNameCounts.get(project.name) ?? 0) + 1,
    );
  }
  const projectRoutes: RouteRecordRaw[] = projects.map((project, index) => {
    const projectPath = encodeURIComponent(project.id);
    const path = `/projects/${projectPath}`;
    const documentationPath = `${path}/documentation`;
    const displayName = (projectNameCounts.get(project.name) ?? 0) > 1
      ? `${project.name}（${project.id}）`
      : project.name;
    const children: RouteRecordRaw[] = [];
    // 工作区内切换页面时，侧栏始终高亮同一项目。
    const meta = {
      activePath: documentationPath,
      projectId: project.id,
      projectName: project.name,
    };
    children.push({
      name: `ProjectDocumentation_${project.id}`, path: documentationPath,
      component: () => import('#/views/projects/documentation.vue'),
      meta: { ...meta, title: `${displayName} · 项目说明`, icon: BookOpenText },
    });
    if (codes.includes('release.storage.read')) children.push({
      name: `ProjectReleases_${project.id}`, path: `${path}/releases`,
      component: () => import('#/views/release-management/index.vue'),
      meta: { ...meta, title: `${displayName} · 发行版本`, icon: Inbox },
    });
    if (codes.includes('logs.read')) children.push({
      name: `ProjectLogs_${project.id}`, path: `${path}/logs`,
      component: () => import('#/views/project-logs/index.vue'),
      meta: { ...meta, title: `${displayName} · 任务与日志`, icon: List },
    });
    children.push({
      name: `ProjectSettings_${project.id}`, path: `${path}/settings`,
      component: () => import('#/views/projects/settings.vue'),
      meta: { ...meta, title: `${displayName} · 项目设置`, icon: Settings },
    });
    return {
      name: `Project_${project.id}`,
      path,
      redirect: documentationPath,
      children,
      meta: {
        title: displayName,
        icon: Inbox,
        order: index,
        hideChildrenInMenu: true,
      },
    };
  });
  const projectsEntry = options.routes.find((route) => route.name === 'Projects');
  const baseRoutes = options.routes.filter((route) => route.name !== 'Projects');
  // 重新生成前先清理 Root，避免已撤销的项目残留在菜单或客户端路由中。
  const root = options.router.getRoutes().find((route) => route.name === 'Root');
  if (root) root.children.length = 0;
  const routes = baseRoutes.filter((route) =>
    (route.name !== 'AwsAccounts' || codes.includes('aws.accounts.manage')) &&
    (route.name !== 'Deployments' || (codes.includes('release.storage.read') && codes.includes('release.storage.deploy'))) &&
    (route.name !== 'Users' || codes.includes('users.manage')) &&
    (route.name !== 'SystemUpdate' || codes.includes('fuwu.update.manage')) &&
    (route.name !== 'RuntimeStatus' || codes.includes('settings.manage')),
  );
  if (projectsEntry) {
    routes.unshift({
      ...projectsEntry,
      meta: {
        ...projectsEntry.meta,
        title: String(projectsEntry.meta?.title ?? projectsEntry.name ?? ''),
        hideInMenu: true,
      },
    });
    routes.unshift(...projectRoutes.map((route) => ({
      ...route,
      meta: {
        ...route.meta,
        title: String(route.meta?.title ?? route.name ?? ''),
        hideInMenu: true,
      },
      children: route.children?.map((child) => ({
        ...child,
        meta: {
          ...child.meta,
          title: String(child.meta?.title ?? child.name ?? ''),
          hideInMenu: true,
        },
      })),
    } as RouteRecordRaw)));
  }
  const generated = await generateAccessible('frontend', {
    ...options, routes,
    forbiddenComponent: () => import('#/views/_core/fallback/forbidden.vue'),
  });
  const projectMenu = projectsEntry ? buildProjectMenu(projectRoutes, projectsEntry) : undefined;
  return {
    ...generated,
    accessibleMenus: [
      ...(projectMenu ? [projectMenu] : []),
      ...generated.accessibleMenus,
    ],
  };
}

async function refreshProjectNavigation(router: Router) {
  const access = useAccessStore();
  const result = await generateAccess({ router, routes: accessRoutes, roles: useUserStore().userInfo?.roles ?? [] });
  access.setAccessMenus(result.accessibleMenus);
  access.setAccessRoutes(result.accessibleRoutes);
  access.setIsAccessChecked(true);
}

export { generateAccess, refreshProjectNavigation };
