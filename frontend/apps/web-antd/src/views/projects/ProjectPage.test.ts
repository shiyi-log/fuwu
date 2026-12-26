import { createApp, defineComponent, h, nextTick } from 'vue';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { route, permissionCodes } = vi.hoisted(() => ({
  route: { path: '/projects/alpha/documentation', meta: { projectId: 'alpha', projectName: 'Alpha App' } },
  permissionCodes: new Set<string>(['release.storage.read', 'logs.read']),
}));

vi.mock('vue-router', () => ({ useRoute: () => route }));
vi.mock('@vben/access', () => ({
  useAccess: () => ({ hasAccessByCodes: (codes: string[]) => codes.some((code) => permissionCodes.has(code)) }),
}));
vi.mock('@vben/common-ui', () => ({
  Page: defineComponent({
    setup: (_, { slots }) => () => h('main', [slots.title?.(), slots.description?.(), slots.default?.()]),
  }),
}));

import ProjectPage from './ProjectPage.vue';

let app: ReturnType<typeof createApp> | undefined;
let host: HTMLDivElement | undefined;

beforeEach(() => {
  permissionCodes.clear();
  permissionCodes.add('release.storage.read');
  permissionCodes.add('logs.read');
});

afterEach(() => {
  app?.unmount();
  host?.remove();
  app = undefined;
  host = undefined;
});

function mount() {
  host = document.createElement('div');
  document.body.append(host);
  app = createApp(ProjectPage, { title: '项目说明' });
  app.component('RouterLink', defineComponent({
    props: ['to'],
    setup: (props, { slots }) => () => h('a', { href: props.to as string }, slots.default?.()),
  }));
  app.mount(host);
}

describe('项目工作区导航', () => {
  it('为同名项目页面显示项目身份，并保留有权限的四个入口路径', async () => {
    mount();
    await nextTick();

    expect(host?.querySelector('h1')?.textContent).toContain('Alpha App');
    expect(host?.textContent).toContain('alpha');
    expect([...host!.querySelectorAll('nav a')].map((link) => [link.textContent?.trim(), link.getAttribute('href')])).toEqual([
      ['项目说明', '/projects/alpha/documentation'],
      ['发行版本', '/projects/alpha/releases'],
      ['任务与日志', '/projects/alpha/logs'],
      ['项目设置', '/projects/alpha/settings'],
    ]);
    expect(host?.querySelector('[aria-current="page"]')?.textContent?.trim()).toBe('项目说明');
  });

  it('仅隐藏无权限的发行与日志入口，项目说明和设置保持可访问', async () => {
    permissionCodes.clear();
    mount();
    await nextTick();

    expect([...host!.querySelectorAll('nav a')].map((link) => link.textContent?.trim())).toEqual(['项目说明', '项目设置']);
  });
});
