import { createApp, defineComponent, h, nextTick, reactive, ref } from 'vue';
import type { App } from 'vue';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
  getLatestGitHubReleaseApi: vi.fn(), getReleaseAuditApi: vi.fn(), getReleaseListApi: vi.fn(),
  getReleaseStorageStatusApi: vi.fn(), publishReleaseApi: vi.fn(), rollbackReleaseApi: vi.fn(),
  stageRemoteReleaseApi: vi.fn(), syncLatestGitHubReleaseApi: vi.fn(),
}));
const messages = vi.hoisted(() => ({ success: vi.fn(), warning: vi.fn(), error: vi.fn() }));
const route = reactive({ meta: { projectId: 'heyue', projectName: 'Heyue' } });
const permissions = ref<string[]>([]);
vi.mock('#/api', () => api);
vi.mock('vue-router', () => ({ useRoute: () => route }));
vi.mock('@vben/access', () => ({ useAccess: () => ({
  hasAccessByCodes: (codes: string[]) => codes.every((code) => permissions.value.includes(code)),
}) }));
vi.mock('@vben/common-ui', () => ({
  Page: defineComponent({ setup: (_, { slots }) => () => h('main', slots.default?.()) }),
}));
vi.mock('ant-design-vue', async () => {
  const { defineComponent, h } = await import('vue');
  const container = defineComponent({ inheritAttrs: false, setup: (_, { slots }) => () => h('div', slots.default?.()) });
  const input = defineComponent({ props: ['value'], emits: ['update:value'],
    setup: (props, { emit }) => () => h('input', { value: props.value,
      onInput: (event: Event) => emit('update:value', (event.target as HTMLInputElement).value) }),
  });
  const select = defineComponent({ props: ['value'], emits: ['update:value'],
    setup: (props, { emit, slots }) => () => h('select', { value: props.value,
      onChange: (event: Event) => emit('update:value', (event.target as HTMLSelectElement).value) }, slots.default?.()),
  });
  const option = defineComponent({ props: ['value'], setup: (props, { slots }) => () => h('option', { value: props.value }, slots.default?.()) });
  return {
    Alert: defineComponent({ props: ['message'], setup: (props) => () => h('div', { role: 'alert' }, props.message) }),
    Button: defineComponent({ inheritAttrs: false, props: ['disabled', 'loading'], emits: ['click'],
      setup: (props, { emit, slots }) => () => h('button', { disabled: props.disabled || props.loading, onClick: () => emit('click') }, slots.default?.()),
    }),
    Card: container, Form: Object.assign(container, { Item: container }), Input: Object.assign(input, { TextArea: input }),
    Modal: defineComponent({ props: ['open'], setup: (props, { slots }) => () => props.open ? h('section', slots.default?.()) : null }),
    Progress: container, Select: Object.assign(select, { Option: option }), Space: container, Spin: container, Tag: container,
    Table: defineComponent({
      props: ['columns', 'dataSource'],
      setup: (props, { slots }) => () => h('div', [
        h('pre', JSON.stringify(props.dataSource)),
        ...(props.columns.some((column: { key: string }) => column.key === 'actions')
          ? props.dataSource.map((record: unknown) => slots.bodyCell?.({ column: { key: 'actions' }, record }))
          : []),
      ]),
    }), message: messages,
  };
});
import ReleasePage from './index.vue';
function latest(project = 'heyue', version = '1.0.14') {
  return { project, repository: `example/${project}`, version, tag: `v${version}`, revision: 'a'.repeat(40),
    assets: ['app.tar.gz'], publishedAt: null, manifest: {}, releaseId: 'release-1' };
}
function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}
async function flush() {
  for (let index = 0; index < 12; index += 1) await Promise.resolve();
  await nextTick();
}
let app: App | undefined;
let host: HTMLDivElement;
async function mount() {
  host = document.createElement('div'); document.body.append(host);
  app = createApp(ReleasePage);
  app.component('RouterLink', defineComponent({
    props: ['to'],
    setup: (props, { slots }) => () => h('a', { 'data-to': JSON.stringify(props.to) }, slots.default?.()),
  }));
  app.mount(host); await flush();
}
function button(text: string) {
  const found = [...host.querySelectorAll('button')].find((element) => element.textContent?.trim() === text);
  if (!found) throw new Error(`Button not found: ${text}`);
  return found;
}
beforeEach(() => {
  vi.useFakeTimers(); vi.clearAllMocks();
  for (const mock of Object.values(api)) mock.mockReset();
  route.meta.projectId = 'heyue'; route.meta.projectName = 'Heyue';
  permissions.value = ['release.storage.read', 'release.storage.publish'];
  api.getReleaseListApi.mockResolvedValue([]); api.getReleaseStorageStatusApi.mockResolvedValue({ reachable: true });
  api.getReleaseAuditApi.mockResolvedValue([]); api.getLatestGitHubReleaseApi.mockResolvedValue(latest());
  api.syncLatestGitHubReleaseApi.mockResolvedValue({ status: 'already_published', latest: latest() });
});
afterEach(() => { app?.unmount(); app = undefined; host?.remove(); vi.useRealTimers(); });

describe('发行页面查询和手动同步', () => {
  it('部署入口需要读取和部署权限，只携带已发布的项目、渠道、版本', async () => {
    const release = { project_id: 'heyue', version: '1.0.15', channel: 'stable', status: 'published' };
    api.getReleaseListApi.mockResolvedValue([release, { ...release, status: 'draft', version: '1.0.16' }]);
    await mount();
    expect(host.textContent).not.toContain('部署到服务器');
    permissions.value = ['release.storage.read', 'release.storage.deploy'];
    await flush();
    const links = host.querySelectorAll('a[data-to]');
    expect(links).toHaveLength(1);
    expect(links[0]?.textContent).toBe('部署到服务器');
    expect(JSON.parse(links[0]!.getAttribute('data-to')!)).toEqual({
      name: 'Deployments', query: { project: 'heyue', channel: 'stable', version: '1.0.15' },
    });
    permissions.value = ['release.storage.deploy'];
    await flush();
    expect(host.textContent).not.toContain('部署到服务器');
  });

  it.each([
    ['published', '已同步 v1.0.14 到 stable'],
    ['already_published', 'Fuwu 已包含 GitHub 最新正式版 v1.0.14'],
    ['current_newer', '已跳过降级'],
  ])('displays %s and reloads authoritative release records', async (status, label) => {
    api.syncLatestGitHubReleaseApi.mockResolvedValue({ status, latest: latest() });
    api.getReleaseListApi.mockResolvedValue([{ project_id: 'heyue', version: '1.0.15', channel: 'stable', latest: true }]);
    await mount();
    expect(api.syncLatestGitHubReleaseApi).not.toHaveBeenCalled();
    button('立即检查并同步').click();
    await flush();
    expect(api.syncLatestGitHubReleaseApi).toHaveBeenCalledExactlyOnceWith('heyue', 'stable');
    expect(api.getReleaseListApi).toHaveBeenCalledTimes(2); expect(host.textContent).toContain(label);
    expect(messages.success).toHaveBeenCalledTimes(status === 'published' ? 1 : 0);
  });
  it('lets a scoped reader discover metadata without publishing', async () => {
    permissions.value = ['release.storage.read']; await mount();
    expect(api.getLatestGitHubReleaseApi).toHaveBeenCalledExactlyOnceWith('heyue');
    expect(api.syncLatestGitHubReleaseApi).not.toHaveBeenCalled();
    expect(host.textContent).toContain('尚未发布到 stable'); expect(host.textContent).not.toContain('发布版本');
    button('重新读取').click(); await flush();
    expect(api.getLatestGitHubReleaseApi).toHaveBeenCalledTimes(2); expect(api.syncLatestGitHubReleaseApi).not.toHaveBeenCalled();
  });
  it('does not discover or synchronize without release read permission', async () => {
    permissions.value = []; await mount();
    expect(api.getLatestGitHubReleaseApi).not.toHaveBeenCalled(); expect(api.syncLatestGitHubReleaseApi).not.toHaveBeenCalled();
    expect(button('重新读取').disabled).toBe(true);
  });
  it('keeps successful release panels visible when one request times out', async () => {
    api.getReleaseListApi.mockRejectedValue({ code: 'ECONNABORTED' });
    api.getReleaseStorageStatusApi.mockResolvedValue({ provider: 'S3ObjectStore', releases: 16, reachable: true });
    api.getReleaseAuditApi.mockResolvedValue([{ id: 'audit-1', action: 'publish', project: 'heyue' }]);
    await mount();

    expect(host.textContent).toContain('版本清单加载超时');
    expect(host.textContent).toContain('16');
    expect(host.textContent).toContain('publish');
    expect(host.textContent).not.toContain('发行数据加载失败，请确认后端服务和访问权限已配置。');
  });
  it('shows a content conflict without a success message or publication retry', async () => {
    api.syncLatestGitHubReleaseApi.mockRejectedValue({ status: 409, serverCode: 'release_conflict' });
    await mount();
    button('立即检查并同步').click();
    await flush();
    expect(host.textContent).toContain('同一版本在 Fuwu 中存在不同内容，同步已停止');
    expect(messages.success).not.toHaveBeenCalled(); expect(api.publishReleaseApi).not.toHaveBeenCalled();
    expect(api.stageRemoteReleaseApi).not.toHaveBeenCalled();
  });
  it('reconciles a timed out sync with the next already-published result', async () => {
    api.syncLatestGitHubReleaseApi.mockRejectedValueOnce({ status: 504 });
    await mount();
    button('立即检查并同步').click();
    await flush();
    expect(host.textContent).toContain('可刷新页面查看发布状态');
    api.getReleaseListApi.mockResolvedValue([{ project_id: 'heyue', version: '1.0.14', channel: 'stable', latest: true }]);
    button('立即检查并同步').click(); await flush();
    expect(host.textContent).toContain('Fuwu 已包含 GitHub 最新正式版 v1.0.14');
    expect(host.querySelector('pre')?.textContent).toContain('1.0.14'); expect(api.getReleaseListApi).toHaveBeenCalledTimes(2);
  });
  it('reads on entry and refresh and leaves periodic synchronization to the server', async () => {
    await mount();
    expect(api.getLatestGitHubReleaseApi).toHaveBeenCalledExactlyOnceWith('heyue');
    await vi.advanceTimersByTimeAsync(5 * 60 * 1000);
    expect(api.getLatestGitHubReleaseApi).toHaveBeenCalledTimes(1);
    button('刷新').click();
    await flush();
    expect(api.getLatestGitHubReleaseApi).toHaveBeenCalledTimes(2);
    expect(api.syncLatestGitHubReleaseApi).not.toHaveBeenCalled();
  });
  it.each(['project', 'channel'])('discards an old sync response after changing %s and reads the new context', async (context) => {
    const pending = deferred<{ status: string; latest: ReturnType<typeof latest> }>();
    api.syncLatestGitHubReleaseApi.mockReturnValueOnce(pending.promise);
    await mount();
    button('立即检查并同步').click();
    if (context === 'project') {
      route.meta.projectId = 'bark';
      route.meta.projectName = 'Bark';
    } else {
      const select = host.querySelector('select')!;
      select.value = 'beta';
      select.dispatchEvent(new Event('change'));
    }
    await flush();
    pending.resolve({ status: 'published', latest: latest('heyue', '9.9.9') });
    await flush();
    expect(messages.success).not.toHaveBeenCalled();
    expect(host.textContent).not.toContain('9.9.9');
    expect(api.getLatestGitHubReleaseApi).toHaveBeenCalledTimes(2);
    expect(api.getLatestGitHubReleaseApi).toHaveBeenLastCalledWith(context === 'project' ? 'bark' : 'heyue');
    expect(api.syncLatestGitHubReleaseApi).toHaveBeenCalledExactlyOnceWith('heyue', 'stable');
  });
  it('does not announce publication or reload data when a sync completes after unmount', async () => {
    const pending = deferred<{ status: string; latest: ReturnType<typeof latest> }>();
    api.syncLatestGitHubReleaseApi.mockReturnValueOnce(pending.promise);
    await mount();
    button('立即检查并同步').click();
    app?.unmount();
    app = undefined;
    pending.resolve({ status: 'published', latest: latest() }); await flush();
    expect(messages.success).not.toHaveBeenCalled(); expect(api.getReleaseListApi).toHaveBeenCalledTimes(1); expect(vi.getTimerCount()).toBe(0);
  });
});
