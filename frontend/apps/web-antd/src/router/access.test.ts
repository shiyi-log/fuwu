import { createMemoryHistory, createRouter } from 'vue-router';

import { afterEach, describe, expect, it, vi } from 'vitest';

import { generateAccess } from './access';
import routes from './routes/modules/business';

const getCodes = vi.hoisted(() => vi.fn());
const projectFixtures = vi.hoisted(() => ({ items: [] as Array<{ id: string; name: string }> }));
vi.mock('#/api', () => ({
  getAccessCodesApi: getCodes,
  listProjectsApi: async () => projectFixtures.items,
}));
vi.mock('#/router/routes', () => ({ accessRoutes: [] }));
vi.mock('@vben/stores', () => ({
  useAccessStore: () => ({ setAccessCodes: vi.fn() }),
}));

afterEach(() => {
  projectFixtures.items = [];
  getCodes.mockReset();
});

describe('AWS 账号菜单与路由', () => {
  it('独立授权并在收回权限后移除菜单和直达路由', async () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [{ name: 'Root', path: '/', component: {}, children: [] }],
    });
    getCodes.mockResolvedValueOnce(['aws.accounts.manage']);
    const allowed = await generateAccess({ router, routes });
    expect(allowed.accessibleMenus).toContainEqual(
      expect.objectContaining({ name: 'AWS 账号', path: '/aws-accounts' }),
    );
    expect(router.resolve('/aws-accounts').name).toBe('AwsAccounts');
    expect(router.hasRoute('Deployments')).toBe(false);

    getCodes.mockResolvedValueOnce(['settings.manage', 'release.storage.read', 'release.storage.deploy']);
    const denied = await generateAccess({ router, routes });
    expect(denied.accessibleMenus.some((item) => item.path === '/aws-accounts')).toBe(false);
    expect(router.hasRoute('AwsAccounts')).toBe(false);
    expect(router.hasRoute('Deployments')).toBe(true);
  });
});

describe('项目列表折叠菜单与原项目路由', () => {
  function projectRouter() {
    return createRouter({
      history: createMemoryHistory(),
      routes: [{ name: 'Root', path: '/', component: {}, children: [] }],
    });
  }

  it('把全部项目入口和每个授权项目放在同一可展开菜单下', async () => {
    projectFixtures.items = [
      { id: 'bot', name: 'Bot' },
      { id: 'shop', name: 'Shop' },
    ];
    const router = projectRouter();
    const codes = ['release.storage.read', 'logs.read'];
    const result = await generateAccess({ router, routes }, codes);
    const projectMenu = result.accessibleMenus.find((item) => item.name === '项目列表');

    expect(projectMenu?.path).toBe('/projects');
    expect(router.resolve(projectMenu?.path || '').name).toBe('Projects');
    expect(projectMenu?.children?.map((item) => item.name)).toEqual([
      '全部项目', 'Bot', 'Shop',
    ]);
    expect(projectMenu?.children?.[0]).toMatchObject({
      name: '全部项目',
      path: '/projects',
    });
    expect(projectMenu?.children?.[1]).toMatchObject({
      name: 'Bot',
      path: '/projects/bot/documentation',
      parent: '/projects',
      parents: ['/projects'],
      children: [],
    });
    expect(result.accessibleMenus.filter((item) => item.name === '项目列表')).toHaveLength(1);

    expect(result.accessibleMenus.filter((item) => item.path === '/projects')).toHaveLength(1);
    expect(router.resolve('/projects').name).toBe('Projects');
    expect(router.resolve('/projects').matched.at(-1)?.components?.default).toBeDefined();
    for (const { id, name } of projectFixtures.items) {
      const entry = '/projects/' + id + '/documentation';
      expect(router.resolve('/projects/' + id).matched.at(-1)?.redirect).toBe(entry);
      for (const [section, routeName, label] of [
        ['documentation', 'ProjectDocumentation', '项目说明'],
        ['releases', 'ProjectReleases', '发行版本'],
        ['logs', 'ProjectLogs', '任务与日志'],
        ['settings', 'ProjectSettings', '项目设置'],
      ] as const) {
        const resolved = router.resolve('/projects/' + id + '/' + section);
        expect(resolved.name).toBe(routeName + '_' + id);
        expect(resolved.meta).toMatchObject({
          activePath: entry,
          projectId: id,
          title: name + ' · ' + label,
        });
      }
    }
  });

  it('撤销发行和日志权限后仍能访问项目说明和项目设置', async () => {
    projectFixtures.items = [{ id: 'bot', name: 'Bot' }];
    const router = projectRouter();
    await generateAccess({ router, routes }, ['release.storage.read', 'logs.read']);
    const result = await generateAccess({ router, routes }, []);
    const projectMenu = result.accessibleMenus.find((item) => item.name === '项目列表');
    const botMenu = projectMenu?.children?.find((item) => item.name === 'Bot');

    expect(projectMenu?.children?.map((item) => item.name)).toEqual(['全部项目', 'Bot']);
    expect(botMenu).toMatchObject({ path: '/projects/bot/documentation', children: [] });
    expect(router.resolve('/projects').name).toBe('Projects');
    expect(router.resolve('/projects/bot/documentation').name).toBe('ProjectDocumentation_bot');
    expect(router.resolve('/projects/bot/settings').name).toBe('ProjectSettings_bot');
    expect(router.hasRoute('ProjectReleases_bot')).toBe(false);
    expect(router.hasRoute('ProjectLogs_bot')).toBe(false);
  });

  it('撤销整个项目范围后移除原项目菜单和路由，保留项目列表', async () => {
    const router = projectRouter();
    projectFixtures.items = [{ id: 'bot', name: 'Bot' }];
    const codes = ['release.storage.read', 'logs.read'];
    await generateAccess({ router, routes }, codes);
    expect(router.hasRoute('Project_bot')).toBe(true);
    projectFixtures.items = [];
    const result = await generateAccess({ router, routes }, codes);
    const menu = result.accessibleMenus.find((item) => item.name === '项目列表');

    expect(menu?.children?.map((item) => item.path)).toEqual(['/projects']);
    expect(router.resolve('/projects').name).toBe('Projects');
    expect(router.getRoutes().some((item) => item.path.startsWith('/projects/bot'))).toBe(false);
  });

  it('为同名项目在菜单和标签路由中补充项目 ID', async () => {
    projectFixtures.items = [
      { id: 'bot-a', name: 'Bot' },
      { id: 'bot-b', name: 'Bot' },
    ];
    const router = projectRouter();
    const result = await generateAccess({ router, routes }, []);
    const projectMenu = result.accessibleMenus.find((item) => item.name === '项目列表');

    expect(projectMenu?.children?.map((item) => item.name)).toEqual([
      '全部项目', 'Bot（bot-a）', 'Bot（bot-b）',
    ]);
    expect(router.resolve('/projects/bot-a/documentation').meta.title).toBe('Bot（bot-a） · 项目说明');
  });
});

describe('运行状态菜单与路由', () => {
  it('仅具备系统设置管理权限时可见，撤权后移除菜单和直达路由', async () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [{ name: 'Root', path: '/', component: {}, children: [] }],
    });
    getCodes.mockResolvedValueOnce(['settings.manage']);
    const allowed = await generateAccess({ router, routes });
    expect(allowed.accessibleMenus).toContainEqual(
      expect.objectContaining({ name: '运行状态', path: '/runtime-status' }),
    );
    expect(router.resolve('/runtime-status').name).toBe('RuntimeStatus');

    getCodes.mockResolvedValueOnce(['aws.accounts.manage', 'fuwu.update.manage']);
    const denied = await generateAccess({ router, routes });
    expect(denied.accessibleMenus.some((item) => item.path === '/runtime-status')).toBe(false);
    expect(router.hasRoute('RuntimeStatus')).toBe(false);
  });
});
