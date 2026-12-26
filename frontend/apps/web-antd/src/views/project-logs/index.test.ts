// @vitest-environment happy-dom
import { createApp, defineComponent, h, nextTick, reactive, ref, type App } from 'vue';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
  listLogsApi: vi.fn(),
  getReleaseStorageStatusApi: vi.fn(),
}));
const route = reactive({ meta: { projectId: 'bot', projectName: 'Bot' } });
const permissions = ref<string[]>(['logs.read', 'release.storage.read']);

vi.mock('vue-router', () => ({ useRoute: () => route }));
vi.mock('@vben/access', () => ({
  useAccess: () => ({ hasAccessByCodes: (codes: string[]) => codes.some((code) => permissions.value.includes(code)) }),
}));
vi.mock('#/api', () => api);
vi.mock('#/views/projects/ProjectPage.vue', () => ({
  default: defineComponent({
    props: ['title', 'description'],
    setup: (props, { slots }) => () => h('main', [h('h1', props.title), slots.default?.()]),
  }),
}));
vi.mock('ant-design-vue', async () => {
  const { defineComponent, h } = await import('vue');
  const container = defineComponent({ inheritAttrs: false, setup: (_, { slots }) => () => h('div', slots.default?.()) });
  const select = defineComponent({
    props: ['value', 'options'],
    emits: ['update:value'],
    setup: (props, { emit }) => () => h('select', {
      value: props.value,
      onChange: (event: Event) => emit('update:value', (event.target as HTMLSelectElement).value),
    }, (props.options || []).map((item: { value: string; label: string }) => h('option', { value: item.value }, item.label))),
  });
  return {
    Alert: defineComponent({ props: ['message'], setup: (props) => () => h('div', { role: 'alert' }, props.message) }),
    Button: defineComponent({ props: ['loading'], emits: ['click'], setup: (_, { emit, slots }) => () => h('button', { onClick: () => emit('click') }, slots.default?.()) }),
    Card: container,
    Progress: container,
    Select: select,
    Space: container,
    Table: defineComponent({ props: ['dataSource'], setup: (props) => () => h('pre', JSON.stringify(props.dataSource)) }),
    Tag: container,
  };
});

import ProjectLogsPage from './index.vue';

let app: App | undefined;
let host: HTMLDivElement;

async function flush() {
  await nextTick();
  await Promise.resolve();
  await nextTick();
}

beforeEach(() => {
  vi.clearAllMocks();
  permissions.value = ['logs.read', 'release.storage.read'];
  route.meta.projectId = 'bot';
  route.meta.projectName = 'Bot';
  api.listLogsApi.mockReset().mockResolvedValue([]);
  api.getReleaseStorageStatusApi.mockReset().mockResolvedValue({ jobs: {} });
  host = document.createElement('div');
  document.body.append(host);
});

async function mount() {
  app = createApp(ProjectLogsPage);
  app.mount(host);
  await flush();
}

async function changeFilter(label: string, value: string) {
  const field = host.querySelector<HTMLSelectElement>('select[aria-label="' + label + '"]')!;
  field.value = value;
  field.dispatchEvent(new Event('change'));
  await flush();
}

afterEach(() => {
  app?.unmount();
  app = undefined;
  host.remove();
});

describe('项目任务与日志页', () => {
  it('保留项目身份、筛选条件和空日志提示', async () => {
    await mount();
    expect(host.textContent).toContain('任务与日志');
    expect(host.textContent).toContain('当前筛选条件没有运营日志');
    expect(api.listLogsApi).toHaveBeenCalledWith(expect.objectContaining({ project: 'bot', channel: 'stable', limit: 50 }));
    expect(api.getReleaseStorageStatusApi).toHaveBeenCalledWith('bot', 'stable');
  });

  it('频道和刷新更新两项，类别与级别只过滤日志', async () => {
    await mount();
    await changeFilter('发行渠道', 'beta');
    expect(api.listLogsApi).toHaveBeenLastCalledWith(expect.objectContaining({ project: 'bot', channel: 'beta' }));
    expect(api.getReleaseStorageStatusApi).toHaveBeenLastCalledWith('bot', 'beta');
    await changeFilter('日志类别', 'release');
    await changeFilter('日志级别', 'error');
    expect(api.listLogsApi).toHaveBeenLastCalledWith({ project: 'bot', channel: 'beta', category: 'release', level: 'error', limit: 50 });
    expect(api.getReleaseStorageStatusApi).toHaveBeenCalledTimes(2);
    host.querySelector('button')!.click();
    await flush();
    expect(api.listLogsApi).toHaveBeenCalledTimes(5);
    expect(api.getReleaseStorageStatusApi).toHaveBeenCalledTimes(3);
  });

  it('只拥有日志权限时不读取发行任务，撤销日志权限后清空记录', async () => {
    permissions.value = ['logs.read'];
    api.listLogsApi.mockResolvedValue([{ id: 'audit-entry' }]);
    await mount();
    expect(host.textContent).toContain('audit-entry');
    expect(api.getReleaseStorageStatusApi).not.toHaveBeenCalled();
    permissions.value = ['release.storage.read'];
    await flush();
    expect(host.textContent).not.toContain('audit-entry');
    expect(host.textContent).toContain('没有查看项目日志的权限');
    expect(api.listLogsApi).toHaveBeenCalledTimes(1);
    expect(api.getReleaseStorageStatusApi).not.toHaveBeenCalled();
  });

  it('仅有发行读取权限不能通过日志页查任务或日志', async () => {
    permissions.value = ['release.storage.read'];
    await mount();
    expect(api.listLogsApi).not.toHaveBeenCalled();
    expect(api.getReleaseStorageStatusApi).not.toHaveBeenCalled();
  });

  it('发行任务查询失败保留日志，且不误报无任务', async () => {
    api.listLogsApi.mockResolvedValue([{ id: 'audit-entry' }]);
    api.getReleaseStorageStatusApi.mockRejectedValue({ status: 503 });
    await mount();
    expect(host.textContent).toContain('audit-entry');
    expect(host.textContent).toContain('发行任务读取失败');
    expect(host.textContent).not.toContain('尚无任务');
  });

  it('日志读取失败保留任务详情，且不误报空日志', async () => {
    api.listLogsApi.mockRejectedValue({ status: 503 });
    api.getReleaseStorageStatusApi.mockResolvedValue({ jobs: { publish: { status: 'published', requestId: 'publish-job', progress: 100 } } });
    await mount();
    expect(host.textContent).toContain('已发布');
    expect(host.textContent).toContain('publish-job');
    expect(host.textContent).toContain('运营日志读取失败');
    expect(host.textContent).not.toContain('当前筛选条件没有运营日志');
  });

  it('切换项目后忽略上一项目的日志和任务响应', async () => {
    let resolveLogs!: (value: unknown) => void;
    let resolveJobs!: (value: unknown) => void;
    api.listLogsApi.mockReturnValueOnce(new Promise((resolve) => { resolveLogs = resolve; }));
    api.getReleaseStorageStatusApi.mockReturnValueOnce(new Promise((resolve) => { resolveJobs = resolve; }));
    api.listLogsApi.mockResolvedValue([{ id: 'current-entry' }]);
    await mount();
    route.meta.projectId = 'another';
    await flush();
    expect(api.getReleaseStorageStatusApi).toHaveBeenLastCalledWith('another', 'stable');
    resolveLogs([{ id: 'previous-entry' }]);
    resolveJobs({ jobs: { publish: { status: 'published', requestId: 'previous-job' } } });
    await flush();
    expect(host.textContent).toContain('current-entry');
    expect(host.textContent).not.toContain('previous-entry');
    expect(host.textContent).not.toContain('previous-job');
  });
});
