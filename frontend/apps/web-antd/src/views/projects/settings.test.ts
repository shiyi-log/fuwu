import { createApp, defineComponent, h, nextTick, ref } from 'vue';
import { afterEach, expect, it, vi } from 'vitest';

const project = {
  id: 'alpha', name: 'Alpha', repository: 'example/alpha', active: true,
  description: '示例项目', public_api: '公开接口说明', build_instructions: '示例构建方式',
};
const canManage = ref(false);
const user = { userInfo: { roles: [] as string[], project_ids: null as null | string[] | undefined } };
const update = vi.fn();
const refresh = vi.fn();
vi.mock('vue-router', () => ({
  useRoute: () => ({ meta: { projectId: 'alpha' } }),
  useRouter: () => ({}),
}));
vi.mock('@vben/access', () => ({
  useAccess: () => ({ hasAccessByCodes: (codes: string[]) => canManage.value && codes.includes('projects.manage') }),
}));
vi.mock('@vben/stores', () => ({ useUserStore: () => user }));
vi.mock('@vben/common-ui', () => ({ Page: { template: '<main><slot /></main>' } }));
vi.mock('#/api', () => ({
  listProjectsApi: async () => [project],
  updateProjectApi: (...args: unknown[]) => update(...args),
  createProjectApi: vi.fn(),
}));
vi.mock('#/router/access', () => ({ refreshProjectNavigation: () => refresh() }));
vi.mock('./ProjectPage.vue', () => ({ default: { template: '<main><slot /></main>' } }));
vi.mock('ant-design-vue', () => {
  const container = { template: '<div><slot name="extra"/><slot /></div>' };
  const input = { props: ['value'], template: '<input :value="value" />' };
  return {
    Alert: { props: ['message'], template: '<div>{{ message }}</div>' },
    Card: container, Descriptions: { ...container, Item: container }, Form: { ...container, Item: container },
    Input: { ...input, TextArea: input }, Space: container, Tag: container, Spin: container,
    Pagination: container,
    Table: {
      props: ['dataSource'],
      template: '<div><slot v-for="row in dataSource" name="bodyCell" :record="row" :column="{key:\'actions\'}" /></div>',
    },
    Button: { emits: ['click'], template: '<button @click="$emit(\'click\')"><slot /></button>' },
    Switch: {
      props: ['checked'], emits: ['update:checked'],
      template: '<button role="switch" @click="$emit(\'update:checked\', !checked)"/>',
    },
    Modal: {
      props: ['open', 'okText'], emits: ['ok', 'update:open'],
      template: '<section v-if="open"><slot/><button @click="$emit(\'ok\')">{{ okText }}</button><button @click="$emit(\'update:open\', false)">取消</button></section>',
    },
    message: { success: vi.fn(), warning: vi.fn() },
  };
});

import ProjectList from './index.vue';
import Settings from './settings.vue';

let app: ReturnType<typeof createApp>;
let host: HTMLDivElement;

async function mount(manage: boolean, showList = false) {
  canManage.value = manage;
  host = document.createElement('div');
  app = createApp(showList ? ProjectList : Settings);
  app.component('RouterLink', defineComponent({
    props: ['to'],
    setup: (props, { slots }) => () => h('a', { href: props.to }, slots.default?.()),
  }));
  app.mount(host);
  await Promise.resolve();
  await nextTick();
}

function button(label: string) {
  const element = [...host.querySelectorAll('button')].find((item) => item.textContent === label);
  if (!element) throw new Error('找不到按钮 ' + label);
  return element;
}

afterEach(() => {
  app.unmount();
  user.userInfo.roles = [];
  user.userInfo.project_ids = null;
  vi.clearAllMocks();
});

it('无管理权限时仅显示已保存的项目资料和启停状态', async () => {
  await mount(false);
  for (const text of ['只读', '已启用', 'example/alpha', '公开接口说明', '示例构建方式']) {
    expect(host.textContent).toContain(text);
  }
  expect(host.querySelector('input, button')).toBeNull();
  expect(update).not.toHaveBeenCalled();
});

it('启停变更需确认，取消不写入，确认后提交所有可编辑字段并刷新菜单', async () => {
  await mount(true);
  host.querySelector<HTMLButtonElement>('[role="switch"]')!.click();
  await nextTick();
  button('保存项目设置').click();
  await nextTick();
  expect(host.querySelector('section')?.textContent).toContain('Alpha（alpha）');
  button('取消').click();
  await nextTick();
  expect(host.querySelector('section')).toBeNull();
  expect(update).not.toHaveBeenCalled();
  button('保存项目设置').click();
  await nextTick();
  button('停用并保存').click();
  await nextTick();
  expect(update).toHaveBeenCalledExactlyOnceWith('alpha', {
    name: 'Alpha', active: false, description: '示例项目', public_api: '公开接口说明', build_instructions: '示例构建方式',
  });
  expect(refresh).toHaveBeenCalledOnce();
});

it.each([
  { scope: ['alpha'] },
  { scope: [] },
  { scope: undefined },
])('超级管理员没有明确的全项目范围时隐藏注册入口，项目范围为 $scope', async ({ scope }) => {
  user.userInfo.roles = ['superadmin'];
  user.userInfo.project_ids = scope;
  await mount(true, true);
  expect(host.textContent).not.toContain('注册项目');
});

it.each([
  { role: 'admin', manage: true, allowed: false },
  { role: 'superadmin', manage: false, allowed: false },
  { role: 'superadmin', manage: true, allowed: true },
  { role: 'super', manage: true, allowed: true },
])('项目注册检查角色 $role 与管理许可 $manage，列表保留说明和设置', async ({ role, manage, allowed }) => {
  user.userInfo.roles = [role];
  await mount(manage, true);
  expect(host.textContent?.includes('注册项目')).toBe(allowed);
  expect([...host.querySelectorAll('.project-table nav a')].map((link) => link.getAttribute('href')))
    .toEqual(['/projects/alpha/documentation', '/projects/alpha/settings']);
  expect([...host.querySelectorAll('.project-mobile-list nav a')].map((link) => link.getAttribute('href')))
    .toEqual(['/projects/alpha/documentation', '/projects/alpha/settings']);
});
