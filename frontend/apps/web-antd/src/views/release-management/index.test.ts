// @vitest-environment happy-dom
import { createApp, defineComponent, h, nextTick, reactive, ref } from 'vue';
import type { App } from 'vue';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

if (!globalThis.sessionStorage) {
  const values = new Map<string, string>();
  Object.defineProperty(globalThis, 'sessionStorage', { value: {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => values.set(key, value),
    removeItem: (key: string) => values.delete(key),
    clear: () => values.clear(),
  } });
}

const api = vi.hoisted(() => ({
  getLatestGitHubReleaseApi: vi.fn(), getReleaseAuditApi: vi.fn(), getReleaseListApi: vi.fn(),
  getReleaseStorageStatusApi: vi.fn(), publishReleaseApi: vi.fn(), rollbackReleaseApi: vi.fn(),
  stageRemoteReleaseApi: vi.fn(), syncLatestGitHubReleaseApi: vi.fn(),
  getReleaseSyncJobApi: vi.fn(), getSystemSettingsApi: vi.fn(),
}));
const messages = vi.hoisted(() => ({ success: vi.fn(), warning: vi.fn(), error: vi.fn() }));
const route = reactive({ meta: { projectId: 'heyue', projectName: 'Heyue' } });
const permissions = ref<string[]>([]);
const user = reactive({ userInfo: { userId: 'alice', roles: ['superadmin'] } });
vi.mock('@vben/stores', () => ({ useUserStore: () => user }));
vi.mock('#/api', () => api);
vi.mock('vue-router', () => ({ useRoute: () => route }));
vi.mock('@vben/access', () => ({ useAccess: () => ({
  hasAccessByCodes: (codes: string[]) => codes.every((code) => permissions.value.includes(code)),
}) }));
vi.mock('#/views/projects/ProjectPage.vue', () => ({
  default: defineComponent({ setup: (_, { slots }) => () => h('main', slots.default?.()) }),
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
    Modal: defineComponent({
      props: ['open', 'okText'], emits: ['ok'],
      setup: (props, { slots, emit }) => () => props.open ? h('section', [
        ...(slots.default?.() || []),
        h('button', { onClick: () => emit('ok') }, props.okText),
      ]) : null,
    }),
    Progress: defineComponent({ props: ['percent'], setup: (props) => () => h('progress', { value: props.percent, max: 100 }) }), Select: Object.assign(select, { Option: option }), Space: container, Spin: container, Tag: container,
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
  await vi.advanceTimersByTimeAsync(0);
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
  sessionStorage.clear();
  user.userInfo.userId = 'alice';
  user.userInfo.roles = ['superadmin'];
  for (const mock of Object.values(api)) mock.mockReset();
  route.meta.projectId = 'heyue'; route.meta.projectName = 'Heyue';
  permissions.value = ['release.storage.read', 'release.storage.publish'];
  api.getSystemSettingsApi.mockResolvedValue({ defaultChannel: 'stable' });
  api.getReleaseListApi.mockResolvedValue([]); api.getReleaseStorageStatusApi.mockResolvedValue({ reachable: true });
  api.getReleaseAuditApi.mockResolvedValue([]); api.getLatestGitHubReleaseApi.mockImplementation(async (id: string) => latest(id));
  api.syncLatestGitHubReleaseApi.mockResolvedValue(queuedJob);
  api.getReleaseSyncJobApi.mockResolvedValue(completedJob());
});
afterEach(() => { app?.unmount(); app = undefined; host?.remove(); vi.useRealTimers(); });

const jobId = 'a'.repeat(32);
const savedJobKey = 'fuwu-release-sync-job:alice:heyue:stable';
const queuedJob = { jobId, status: 'queued', progress: 0, project: 'heyue', channel: 'stable', result: null };
const runningJob = { ...queuedJob, status: 'running', progress: 35 };
function completedJob(status = 'already_published', version = '1.0.14') {
  return { ...queuedJob, status: 'succeeded', progress: 100,
    result: { status, latest: latest('heyue', version), statusCode: status === 'published' ? 201 : 200 } };
}
async function switchChannel(channel: string) {
  const select = host.querySelector('select')!;
  select.value = channel;
  select.dispatchEvent(new Event('change'));
  await flush();
}
async function sync() {
  button('立即检查并同步').click();
  await flush();
  button('确认检查并同步').click();
  await flush();
}

describe('发行页面查询和手动同步', () => {
  it('回滚入口需同时满足角色和权限，撤销角色关闭未提交的确认框', async () => {
    api.getReleaseListApi.mockResolvedValue([{ project_id: 'heyue', version: '1.0.13', channel: 'stable', status: 'published' }]);
    await mount();
    expect(host.textContent).not.toContain('回滚到此版本');
    permissions.value.push('release.storage.rollback');
    await flush();
    button('回滚到此版本').click();
    await flush();
    expect(host.textContent).toContain('Heyue（heyue）');
    expect(host.textContent).toContain('stable / 1.0.13');
    button('确认回滚').click();
    await flush();
    expect(messages.warning).toHaveBeenCalledWith('请输入 ROLLBACK，并填写回滚原因。');
    user.userInfo.roles = [];
    await flush();
    expect(host.textContent).not.toContain('回滚到此版本');
    expect(host.textContent).not.toContain('确认回滚');
    expect(api.rollbackReleaseApi).not.toHaveBeenCalled();
  });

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

  it('进入页面、刷新、切换频道和项目、等待十分钟都只发起查询', async () => {
    await mount();
    expect(api.getLatestGitHubReleaseApi).toHaveBeenCalledExactlyOnceWith('heyue');
    button('刷新').click();
    await flush();
    await switchChannel('beta');
    route.meta.projectId = 'bark';
    await flush();
    await vi.advanceTimersByTimeAsync(600_000);
    expect(api.getLatestGitHubReleaseApi).toHaveBeenCalledTimes(4);
    expect(api.getLatestGitHubReleaseApi).toHaveBeenLastCalledWith('bark');
    expect(api.syncLatestGitHubReleaseApi).not.toHaveBeenCalled();
    expect(api.getReleaseSyncJobApi).not.toHaveBeenCalled();
  });

  it('等到默认频道可用才开始读取，并将手动同步提交到 beta', async () => {
    const settings = deferred<{ defaultChannel: string }>();
    api.getSystemSettingsApi.mockReturnValue(settings.promise);
    await mount();
    expect(button('立即检查并同步').disabled).toBe(true);
    expect(api.getReleaseListApi).not.toHaveBeenCalled();
    settings.resolve({ defaultChannel: 'beta' });
    await flush();
    expect(api.getReleaseListApi).toHaveBeenCalledExactlyOnceWith('heyue', 'beta', false);
    expect(api.syncLatestGitHubReleaseApi).not.toHaveBeenCalled();
    await sync();
    expect(api.syncLatestGitHubReleaseApi).toHaveBeenCalledExactlyOnceWith('heyue', 'beta');
  });

  it('首次点击同步只打开确认，确认后才提交后台任务', async () => {
    await mount();
    button('立即检查并同步').click();
    await flush();
    expect(api.syncLatestGitHubReleaseApi).not.toHaveBeenCalled();
    expect(host.textContent).toContain('此操作会提交后台同步任务');
    button('确认检查并同步').click();
    await flush();
    expect(api.syncLatestGitHubReleaseApi).toHaveBeenCalledExactlyOnceWith('heyue', 'stable');
  });

  it.each(['账号', '权限', '频道', '项目'])('确认框打开后切换%s，不会提交旧上下文同步', async (target) => {
    await mount();
    button('立即检查并同步').click();
    await flush();
    const confirm = button('确认检查并同步');
    if (target === '账号') user.userInfo.userId = 'bob';
    if (target === '权限') permissions.value = ['release.storage.read'];
    if (target === '项目') route.meta.projectId = 'bark';
    if (target === '频道') await switchChannel('beta');
    await flush();
    expect(host.textContent).not.toContain('此操作会提交后台同步任务');
    confirm.click();
    await flush();
    expect(api.syncLatestGitHubReleaseApi).not.toHaveBeenCalled();
  });

  it('存储与审计读取失败不误报空任务或空审计，清单仍可读', async () => {
    api.getReleaseStorageStatusApi.mockRejectedValue({ status: 503 });
    api.getReleaseAuditApi.mockRejectedValue({ status: 403 });
    api.getReleaseListApi.mockResolvedValue([{ project_id: 'heyue', version: '1.2.3', channel: 'stable' }]);
    await mount();
    expect(host.textContent).toContain('存储状态加载失败');
    expect(host.textContent).toContain('审计记录加载失败');
    expect(host.textContent).not.toContain('尚无任务');
    expect(host.textContent).not.toContain('没有发行审计记录');
    expect(host.textContent).toContain('发行记录 1 条');
    expect(host.textContent).toContain('1.2.3');
  });

  it('设置读取失败时仅显示 stable，等待用户操作', async () => {
    api.getSystemSettingsApi.mockRejectedValue({ status: 503 });
    await mount();
    expect(api.getReleaseListApi).toHaveBeenCalledExactlyOnceWith('heyue', 'stable', false);
    expect(api.syncLatestGitHubReleaseApi).not.toHaveBeenCalled();
    expect(messages.warning).toHaveBeenCalledOnce();
  });

  it.each([
    ['published', '已同步 v1.0.14 到 stable'],
    ['already_published', 'Fuwu 已包含 GitHub 最新正式版 v1.0.14'],
    ['current_newer', '已跳过降级'],
  ])('手动提交并展示 %s 结果，更新发行清单', async (status, label) => {
    api.getReleaseSyncJobApi.mockResolvedValue(completedJob(status));
    api.getReleaseListApi.mockResolvedValue([{ project_id: 'heyue', version: '1.0.15', channel: 'stable', latest: true }]);
    await mount();
    expect(api.syncLatestGitHubReleaseApi).not.toHaveBeenCalled();
    await sync();
    expect(api.syncLatestGitHubReleaseApi).toHaveBeenCalledExactlyOnceWith('heyue', 'stable');
    await vi.advanceTimersByTimeAsync(2000);
    expect(api.getReleaseSyncJobApi).toHaveBeenCalledExactlyOnceWith(jobId, 'heyue', 'stable');
    expect(api.getReleaseListApi).toHaveBeenCalledTimes(2);
    expect(host.textContent).toContain(label);
    expect(messages.success).toHaveBeenCalledTimes(status === 'published' ? 1 : 0);
  });

  it.each(['published', 'already_published', 'current_newer'])('提交时已完成 %s 就不再轮询', async (status) => {
    api.syncLatestGitHubReleaseApi.mockResolvedValue(completedJob(status));
    await mount();
    await sync();
    expect(host.textContent).toContain(status === 'published' ? '已同步' : status === 'already_published' ? 'Fuwu 已包含' : '已跳过降级');
    expect(api.getReleaseSyncJobApi).not.toHaveBeenCalled();
    expect(sessionStorage.getItem(savedJobKey)).toBeNull();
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
    expect(host.textContent).not.toContain('没有发行记录');
    expect(host.textContent).not.toContain('尚未发布到 stable');
    expect(host.textContent).toContain('16');
    expect(host.textContent).toContain('publish');
    expect(host.textContent).not.toContain('发行数据加载失败，请确认后端服务和访问权限已配置。');
  });
  it('renders each section as it arrives and fills object checks after the version list', async () => {
    const record = { id: 'release-1', project_id: 'heyue', version: '1.2.3', channel: 'stable' };
    const metadata = deferred<(typeof record)[]>();
    const checked = deferred<(typeof record & { head_status: string })[]>();
    api.getReleaseListApi.mockReturnValueOnce(metadata.promise).mockReturnValueOnce(checked.promise);
    api.getReleaseStorageStatusApi.mockResolvedValue({ provider: 'S3ObjectStore', releases: 4, reachable: true });
    api.getReleaseAuditApi.mockResolvedValue([{ id: 'audit-1', action: 'publish', project: 'heyue' }]);
    permissions.value = ['release.storage.read'];

    await mount();

    expect(host.textContent).toContain('S3ObjectStore');
    expect(host.textContent).toContain('publish');
    expect(host.textContent).toContain('发行记录 4 条');

    expect(api.getReleaseListApi).toHaveBeenCalledExactlyOnceWith('heyue', 'stable', false);
    metadata.resolve([record]);
    await flush();

    expect(host.querySelector('pre')?.textContent).toContain('1.2.3');
    expect(host.querySelector('pre')?.textContent).not.toContain('verified');
    expect(api.getReleaseListApi).toHaveBeenLastCalledWith('heyue', 'stable');

    checked.resolve([{ ...record, head_status: 'verified' }]);
    await flush();

    expect(host.querySelector('pre')?.textContent).toContain('verified');
  });
  it('手动下载超时保留原 staging，再次确认前不会发布', async () => {
    api.getSystemSettingsApi.mockResolvedValue({ defaultChannel: 'beta' });
    const manifest = { version: '1.0.14', revision: 'a'.repeat(40) };
    api.getLatestGitHubReleaseApi.mockResolvedValue({ ...latest(), manifest });
    api.stageRemoteReleaseApi.mockRejectedValue({ code: 'ETIMEDOUT' });
    await mount();
    button('按 Tag 获取 Release').click();
    await flush();
    button('自动填充最新正式 Release').click();
    await flush();
    button('下载远端 Release').click();
    await flush();
    expect(api.stageRemoteReleaseApi).toHaveBeenCalledOnce();
    const stagingRef = api.stageRemoteReleaseApi.mock.calls[0]?.[0].staging_ref;
    expect(stagingRef).toMatch(/^job-heyue-v1\.0\.14-/);
    expect(api.publishReleaseApi).not.toHaveBeenCalled();
    button('提交发布任务').click();
    await flush();
    expect(api.publishReleaseApi).toHaveBeenCalledExactlyOnceWith({
      project: 'heyue', channel: 'beta', tag: 'v1.0.14', ...manifest, staging_ref: stagingRef,
    });
    expect(api.syncLatestGitHubReleaseApi).not.toHaveBeenCalled();
    expect(api.stageRemoteReleaseApi).toHaveBeenCalledOnce();
  });

  it('切换账号后忽略旧的默认频道响应', async () => {
    const settings = deferred<{ defaultChannel: string }>();
    api.getSystemSettingsApi.mockReturnValueOnce(settings.promise);
    await mount();
    user.userInfo.userId = 'bob';
    await flush();
    settings.resolve({ defaultChannel: 'beta' });
    await flush();
    expect(api.getReleaseListApi).toHaveBeenCalledExactlyOnceWith('heyue', 'stable', false);
    expect(api.syncLatestGitHubReleaseApi).not.toHaveBeenCalled();
  });

  it.each([false, true])('卡片提示缺少发行清单且不重复弹窗，手动同步为 %s', async (manual) => {
    const check = manual ? api.syncLatestGitHubReleaseApi : api.getLatestGitHubReleaseApi;
    check.mockRejectedValue({ status: 422, serverCode: 'remote_manifest_missing' });
    await mount();
    if (manual) await sync();
    expect(host.textContent).toContain('Release 缺少 manifest.json。');
    expect(messages.error).not.toHaveBeenCalled();
  });

  it('提交时遇到内容冲突不提示成功，也不会重复提交', async () => {
    api.syncLatestGitHubReleaseApi.mockRejectedValue({ status: 409, serverCode: 'release_conflict' });
    await mount();
    await sync();
    expect(host.textContent).toContain('同一版本在 Fuwu 中存在不同内容，同步已停止');
    expect(messages.success).not.toHaveBeenCalled();
    expect(api.publishReleaseApi).not.toHaveBeenCalled();
    expect(api.stageRemoteReleaseApi).not.toHaveBeenCalled();
    expect(api.getReleaseSyncJobApi).not.toHaveBeenCalled();
    expect(api.syncLatestGitHubReleaseApi).toHaveBeenCalledOnce();
  });

  it('提交超时后用户再次确认同步，按已发布结果更新列表', async () => {
    api.syncLatestGitHubReleaseApi.mockRejectedValueOnce({ status: 504 });
    await mount();
    await sync();
    expect(host.textContent).toContain('可刷新页面查看发布状态');
    expect(api.syncLatestGitHubReleaseApi).toHaveBeenCalledOnce();
    api.getReleaseListApi.mockResolvedValue([{ project_id: 'heyue', version: '1.0.14', channel: 'stable', latest: true }]);
    api.syncLatestGitHubReleaseApi.mockResolvedValueOnce(completedJob());
    await sync();
    expect(host.textContent).toContain('Fuwu 已包含 GitHub 最新正式版 v1.0.14');
    expect(host.querySelector('pre')?.textContent).toContain('1.0.14');
    expect(api.getReleaseListApi).toHaveBeenCalledTimes(2);
  });

  it('失败任务显示具体冲突，停止轮询和提交', async () => {
    api.getReleaseSyncJobApi.mockResolvedValue({ ...queuedJob, status: 'failed', errorCode: 'release_conflict' });
    await mount();
    await sync();
    await vi.advanceTimersByTimeAsync(600_000);
    expect(host.textContent).toContain('同一版本在 Fuwu 中存在不同内容');
    expect(messages.success).not.toHaveBeenCalled();
    expect(api.publishReleaseApi).not.toHaveBeenCalled();
    expect(api.stageRemoteReleaseApi).not.toHaveBeenCalled();
    expect(api.syncLatestGitHubReleaseApi).toHaveBeenCalledOnce();
    expect(api.getReleaseSyncJobApi).toHaveBeenCalledOnce();
    expect(sessionStorage.getItem(savedJobKey)).toBeNull();
  });

  it('只启动一条轮询，重新挂载时接续进度，成功只提示一次', async () => {
    api.getReleaseSyncJobApi.mockResolvedValueOnce(runningJob).mockResolvedValueOnce(completedJob('published'));
    await mount();
    await sync();
    expect(host.textContent).toContain('同步任务排队中');
    expect(sessionStorage.getItem(savedJobKey)).toBe(jobId);
    app?.unmount();
    host.remove();
    await mount();
    expect(api.getReleaseSyncJobApi).toHaveBeenCalledOnce();
    expect(host.textContent).toContain('正在同步发行版本');
    expect(host.querySelector('progress')?.value).toBe(35);
    await vi.advanceTimersByTimeAsync(2000);
    expect(api.getReleaseSyncJobApi).toHaveBeenCalledTimes(2);
    expect(api.syncLatestGitHubReleaseApi).toHaveBeenCalledOnce();
    expect(messages.success).toHaveBeenCalledOnce();
    expect(sessionStorage.getItem(savedJobKey)).toBeNull();
  });

  it('已完成的缓存任务恢复一次，不再发起发布', async () => {
    sessionStorage.setItem(savedJobKey, jobId);
    api.getReleaseSyncJobApi.mockResolvedValue(completedJob('published'));
    await mount();
    await vi.advanceTimersByTimeAsync(600_000);
    expect(api.getReleaseSyncJobApi).toHaveBeenCalledOnce();
    expect(api.syncLatestGitHubReleaseApi).not.toHaveBeenCalled();
    expect(messages.success).toHaveBeenCalledOnce();
  });

  it.each([401, 403, 404])('任务查询遇到 %s 时清除失效任务，其他项目可正常操作', async (status) => {
    sessionStorage.setItem(savedJobKey, jobId);
    api.getReleaseSyncJobApi.mockRejectedValue({ status });
    await mount();
    expect(sessionStorage.getItem(savedJobKey)).toBeNull();
    expect(button('刷新').disabled).toBe(false);
    route.meta.projectId = 'bark';
    await vi.advanceTimersByTimeAsync(20_000);
    expect(api.getReleaseSyncJobApi).toHaveBeenCalledOnce();
    expect(api.getLatestGitHubReleaseApi).toHaveBeenCalledExactlyOnceWith('bark');
    expect(button('立即检查并同步').disabled).toBe(false);
    expect(api.syncLatestGitHubReleaseApi).not.toHaveBeenCalled();
  });

  it('网络问题仅有限次重试查询，用户重新查询后继续原任务', async () => {
    sessionStorage.setItem(savedJobKey, jobId);
    api.getReleaseSyncJobApi.mockRejectedValue({ status: 503 });
    await mount();
    await vi.advanceTimersByTimeAsync(600_000);
    expect(api.getReleaseSyncJobApi).toHaveBeenCalledTimes(4);
    expect(sessionStorage.getItem(savedJobKey)).toBe(jobId);
    api.getReleaseSyncJobApi.mockResolvedValue(completedJob());
    button('重新查询任务').click();
    await flush();
    expect(host.textContent).toContain('Fuwu 已包含');
    expect(sessionStorage.getItem(savedJobKey)).toBeNull();
    expect(api.syncLatestGitHubReleaseApi).not.toHaveBeenCalled();
  });

  it.each(['账号', '权限', '频道', '项目'])('切换%s时，旧的轮询结果不能覆盖当前页面', async (target) => {
    const wait = deferred<ReturnType<typeof completedJob>>();
    sessionStorage.setItem(savedJobKey, jobId);
    api.getReleaseSyncJobApi.mockReturnValueOnce(wait.promise);
    await mount();
    if (target === '账号') user.userInfo.userId = 'bob';
    if (target === '权限') permissions.value = ['release.storage.read'];
    if (target === '项目') route.meta.projectId = 'bark';
    if (target === '频道') await switchChannel('beta');
    await flush();
    wait.resolve(completedJob('published', '9.9.9'));
    await flush();
    expect(messages.success).not.toHaveBeenCalled();
    expect(host.textContent).not.toContain('9.9.9');
    expect(api.getLatestGitHubReleaseApi).toHaveBeenCalledTimes(1);
    expect(button('刷新').disabled).toBe(false);
    expect(api.syncLatestGitHubReleaseApi).not.toHaveBeenCalled();
    expect(api.getReleaseSyncJobApi).toHaveBeenCalledOnce();
  });

  it('权限被撤销时不会恢复缓存，恢复权限后继续查询', async () => {
    permissions.value = ['release.storage.read'];
    sessionStorage.setItem(savedJobKey, jobId);
    await mount();
    expect(api.getReleaseSyncJobApi).not.toHaveBeenCalled();
    permissions.value.push('release.storage.publish');
    await flush();
    expect(api.getReleaseSyncJobApi).toHaveBeenCalledOnce();
    expect(api.syncLatestGitHubReleaseApi).not.toHaveBeenCalled();
  });

  it('提交响应迟到时只保留原频道的任务，切回后恢复查询', async () => {
    const posted = deferred<typeof queuedJob>();
    api.syncLatestGitHubReleaseApi.mockReturnValueOnce(posted.promise);
    await mount();
    await sync();
    await switchChannel('beta');
    posted.resolve(queuedJob);
    await flush();
    expect(sessionStorage.getItem(savedJobKey)).toBe(jobId);
    expect(api.getReleaseSyncJobApi).not.toHaveBeenCalled();
    expect(button('刷新').disabled).toBe(false);
    await switchChannel('stable');
    expect(api.getReleaseSyncJobApi).toHaveBeenCalledOnce();
    expect(api.syncLatestGitHubReleaseApi).toHaveBeenCalledOnce();
  });

  it('离开页面后不会收到提示、重载或继续查询', async () => {
    const pending = deferred<ReturnType<typeof completedJob>>();
    api.getReleaseSyncJobApi.mockReturnValueOnce(pending.promise);
    await mount();
    await sync();
    await vi.advanceTimersByTimeAsync(2000);
    app?.unmount();
    app = undefined;
    pending.resolve(completedJob('published'));
    await vi.advanceTimersByTimeAsync(600_000);
    expect(messages.success).not.toHaveBeenCalled();
    expect(api.getReleaseListApi).toHaveBeenCalledOnce();
    expect(api.getReleaseSyncJobApi).toHaveBeenCalledOnce();
    expect(vi.getTimerCount()).toBe(0);
  });
});
