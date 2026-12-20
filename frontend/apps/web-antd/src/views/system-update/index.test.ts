// @vitest-environment happy-dom

import { createApp, defineComponent, h, nextTick, ref } from 'vue';
import type { App } from 'vue';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
  getSystemUpdateApi: vi.fn(),
  startSystemUpdateApi: vi.fn(),
  getSystemUpdateJobApi: vi.fn(),
}));
const permissions = ref<string[]>([]);

vi.mock('#/api', () => api);
vi.mock('@vben/access', () => ({
  useAccess: () => ({ hasAccessByCodes: (codes: string[]) => codes.every((code) => permissions.value.includes(code)) }),
}));
vi.mock('@vben/common-ui', () => ({
  Page: defineComponent({ setup: (_, { slots }) => () => h('main', slots.default?.()) }),
}));
vi.mock('ant-design-vue', async () => {
  const { defineComponent, h } = await import('vue');
  const container = defineComponent({ inheritAttrs: false, setup: (_, { slots }) => () => h('div', slots.default?.()) });
  const button = defineComponent({ props: ['loading'], emits: ['click'], setup: (props, { emit, slots }) => () => h('button', { disabled: props.loading, onClick: () => emit('click') }, slots.default?.()) });
  const list = defineComponent({ props: ['dataSource'], setup: (props, { slots }) => () => h('div', props.dataSource?.map((item: unknown) => slots.renderItem?.({ item })) ) });
  const meta = defineComponent({ props: ['title', 'description'], setup: (props) => () => h('div', [h('div', props.title), h('div', props.description)]) });
  const description = Object.assign(container, { Item: container });
  return {
    Alert: defineComponent({ props: ['message'], setup: (props) => () => h('div', { role: 'alert' }, props.message) }),
    Button: button, Card: container, Descriptions: description, List: Object.assign(list, { Item: Object.assign(container, { Meta: meta }) }),
    Space: container, Spin: container,
    message: { success: vi.fn(), error: vi.fn() },
    Progress: defineComponent({ props: ['percent'], setup: (props) => () => h('progress', { value: props.percent }) }),
    Modal: defineComponent({ props: ['open', 'title'], emits: ['ok'], setup: (props, { emit, slots }) => () => props.open ? h('section', [h('h2', props.title), slots.default?.(), h('button', { onClick: () => emit('ok') }, '开始更新')]) : null }),
    Tag: defineComponent({ props: ['color'], setup: (_, { slots }) => () => h('span', slots.default?.()) }),
  };
});

import SystemUpdatePage from './index.vue';

const update = {
  currentVersion: '0.1.0', latestVersion: '0.1.1', updateAvailable: true,
  tag: 'v0.1.1', publishedAt: '2026-11-23T00:00:00Z',
  releaseUrl: 'https://github.com/shiyi-work/fuwu/releases/tag/v0.1.1',
  notes: '<script>alert(1)</script>\n修复更新检查。',
  assets: [{ name: 'fuwu.tar.gz', size: 2048, digest: 'a'.repeat(64) }],
};

let app: App | undefined;
let host: HTMLDivElement;
async function flush() { for (let index = 0; index < 8; index += 1) await Promise.resolve(); await nextTick(); }
async function mount() { host = document.createElement('div'); document.body.append(host); app = createApp(SystemUpdatePage); app.mount(host); await flush(); }

beforeEach(() => {
  vi.resetAllMocks();
  sessionStorage.clear();
  permissions.value = ['fuwu.update.manage'];
  api.getSystemUpdateApi.mockResolvedValue(update);
});
afterEach(() => { app?.unmount(); app = undefined; host?.remove(); vi.useRealTimers(); });

describe('system update page', () => {
  it('loads update data, renders notes as text, assets, and a validated GitHub link', async () => {
    await mount();
    expect(api.getSystemUpdateApi).toHaveBeenCalledOnce();
    expect(host.textContent).toContain('有可用更新');
    expect(host.textContent).toContain('可从此页面提交线上更新任务');
    expect(host.textContent).toContain('<script>alert(1)</script>');
    expect(host.textContent).toContain('fuwu.tar.gz');
    expect(host.querySelector('a')?.getAttribute('href')).toBe(update.releaseUrl);
    expect(host.querySelector('script')).toBeNull();
  });

  it('does not call the update endpoint without the management permission', async () => {
    permissions.value = [];
    await mount();
    expect(api.getSystemUpdateApi).not.toHaveBeenCalled();
    expect(host.textContent).toContain('当前账号没有系统更新权限');
  });

  it('does not render a non-GitHub release URL', async () => {
    api.getSystemUpdateApi.mockResolvedValue({ ...update, releaseUrl: 'javascript:alert(1)' });
    await mount();
    expect(host.querySelector('a')).toBeNull();
    expect(host.textContent).toContain('未返回有效 GitHub Release 地址');
  });

  it.each(['attacker', 'shiyi-log'])('does not render a release URL for %s/fuwu', async (owner) => {
    api.getSystemUpdateApi.mockResolvedValue({
      ...update,
      releaseUrl: `https://github.com/${owner}/fuwu/releases/tag/v0.1.1`,
    });
    await mount();
    expect(host.querySelector('a')).toBeNull();
  });

  it('shows assets whose upstream digest is not available', async () => {
    api.getSystemUpdateApi.mockResolvedValue({
      ...update,
      assets: [{ name: 'source.tar.gz', size: 1024, digest: null }],
    });
    await mount();
    expect(host.textContent).toContain('source.tar.gz');
    expect(host.textContent).toContain('SHA-256 未提供');
  });

  it('submits the latest tag after confirmation and polls the persisted job', async () => {
    const created = {
      jobId: 'job-1', status: 'queued', progress: 0, message: '排队中', errorCode: null,
      fromVersion: '0.1.0', toVersion: '0.1.1', startedAt: null, updatedAt: null,
    };
    api.startSystemUpdateApi.mockResolvedValue(created);
    api.getSystemUpdateJobApi.mockResolvedValue({ ...created, status: 'succeeded', progress: 100, message: '完成' });
    await mount();
    const updateButton = [...host.querySelectorAll('button')].find((button) => button.textContent?.includes('在线更新')) as HTMLButtonElement;
    updateButton.click();
    await flush();
    expect(host.textContent).toContain('确认在线更新');
    const confirmButton = [...host.querySelectorAll('button')].find((button) => button.textContent?.includes('开始更新')) as HTMLButtonElement;
    confirmButton.click();
    await flush();
    expect(api.startSystemUpdateApi).toHaveBeenCalledWith('v0.1.1');
    await vi.waitFor(() => expect(api.getSystemUpdateJobApi).toHaveBeenCalledWith('job-1'));
    expect(api.getSystemUpdateJobApi).toHaveBeenCalledWith('job-1');
    expect(sessionStorage.getItem('fuwu.system-update.job-id')).toBeNull();
    expect(host.textContent).toContain('更新成功');
  });

  it('restores a queued job after a page refresh', async () => {
    sessionStorage.setItem('fuwu.system-update.job-id', 'job-2');
    api.getSystemUpdateJobApi.mockResolvedValue({
      jobId: 'job-2', status: 'downloading', progress: 42, message: '下载中', errorCode: null,
      fromVersion: '0.1.0', toVersion: '0.1.1', startedAt: null, updatedAt: null,
    });
    await mount();
    expect(api.getSystemUpdateJobApi).toHaveBeenCalledWith('job-2');
    expect(host.textContent).toContain('下载中');
    expect(sessionStorage.getItem('fuwu.system-update.job-id')).toBe('job-2');
  });
});

describe('系统更新自动恢复', () => {
  const key = 'fuwu.system-update.job-id';
  const current = {
    jobId: 'job-3', status: 'running', progress: 75, message: '重启中', errorCode: null,
    fromVersion: '0.1.0', toVersion: '0.1.1', startedAt: null, updatedAt: null,
  };
  const done = { ...current, status: 'succeeded', progress: 100, message: '完成' };
  const latest = { ...update, currentVersion: update.latestVersion, updateAvailable: false };

  beforeEach(() => { vi.useFakeTimers(); });

  async function click(text: string) {
    const button = [...host.querySelectorAll('button')].find((b) => b.textContent === text);
    expect(button).toBeDefined();
    button!.click();
    await flush();
  }

  it('重启时连续 502 按退避间隔重查同一任务，保留进度且只提交一次', async () => {
    api.getSystemUpdateApi.mockResolvedValueOnce(update).mockResolvedValue(latest);
    api.startSystemUpdateApi.mockResolvedValue(current);
    api.getSystemUpdateJobApi.mockResolvedValueOnce(current)
      .mockRejectedValueOnce({ status: 502 })
      .mockRejectedValueOnce({ status: 502 })
      .mockResolvedValueOnce(done);
    await mount();
    await click('在线更新');
    await click('开始更新');
    await vi.advanceTimersByTimeAsync(2000);
    expect(host.textContent).toContain('自动重试');
    expect(host.textContent).not.toContain('重新查询任务');
    expect(host.querySelector('progress')?.getAttribute('value')).toBe('75');
    expect(sessionStorage.getItem(key)).toBe(current.jobId);
    await vi.advanceTimersByTimeAsync(999);
    expect(api.getSystemUpdateJobApi).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(2000);
    expect(api.getSystemUpdateJobApi).toHaveBeenCalledTimes(3);
    await vi.advanceTimersByTimeAsync(1);
    expect(host.textContent).toContain('更新成功');
    expect(host.textContent).toContain('已是最新版本');
    expect(host.textContent).not.toContain('自动重试');
    expect(sessionStorage.getItem(key)).toBeNull();
    await vi.advanceTimersByTimeAsync(60000);
    expect(api.getSystemUpdateJobApi.mock.calls.map(([id]) => id)).toEqual(Array(4).fill(current.jobId));
    expect(api.startSystemUpdateApi).toHaveBeenCalledExactlyOnceWith(update.tag);
  });

  it('刷新时先恢复任务，即使状态和版本查询依次中断也能自动恢复', async () => {
    sessionStorage.setItem(key, current.jobId);
    api.getSystemUpdateJobApi.mockRejectedValueOnce({ code: 'ERR_NETWORK' }).mockResolvedValueOnce(done);
    api.getSystemUpdateApi.mockRejectedValueOnce({ status: 503 }).mockResolvedValueOnce(latest);
    await mount();
    expect(api.getSystemUpdateJobApi).toHaveBeenCalledWith(current.jobId);
    expect(api.getSystemUpdateApi).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1000);
    expect(host.textContent).toContain('更新成功');
    expect(host.textContent).not.toContain('在线更新');
    await vi.advanceTimersByTimeAsync(1000);
    expect(host.textContent).toContain('已是最新版本');
    expect(api.getSystemUpdateJobApi).toHaveBeenCalledTimes(2);
    expect(api.startSystemUpdateApi).not.toHaveBeenCalled();
  });

  it('长时间中断时延迟封顶，恢复后回到正常频率，下一次失败重新计时', async () => {
    sessionStorage.setItem(key, current.jobId);
    api.getSystemUpdateJobApi.mockRejectedValue({ status: 504 });
    await mount();
    for (const delay of [1, 2, 4, 8, 10, 10]) {
      const count = api.getSystemUpdateJobApi.mock.calls.length;
      await vi.advanceTimersByTimeAsync(delay * 1000 - 1);
      expect(api.getSystemUpdateJobApi).toHaveBeenCalledTimes(count);
      await vi.advanceTimersByTimeAsync(1);
      expect(api.getSystemUpdateJobApi).toHaveBeenCalledTimes(count + 1);
    }
    api.getSystemUpdateJobApi.mockResolvedValueOnce(current)
      .mockRejectedValueOnce({ code: 'ETIMEDOUT' }).mockResolvedValueOnce(done);
    await vi.advanceTimersByTimeAsync(10000);
    expect(host.textContent).not.toContain('自动重试');
    await vi.advanceTimersByTimeAsync(2000);
    expect(host.textContent).toContain('自动重试');
    await vi.advanceTimersByTimeAsync(1000);
    expect(host.textContent).toContain('更新成功');
  });

  it.each([401, 403, 404])('HTTP %s 不循环查询或重新提交', async (status) => {
    sessionStorage.setItem(key, current.jobId);
    api.getSystemUpdateJobApi.mockRejectedValue({ status });
    await mount();
    await vi.advanceTimersByTimeAsync(60000);
    expect(api.getSystemUpdateJobApi).toHaveBeenCalledOnce();
    expect(api.startSystemUpdateApi).not.toHaveBeenCalled();
    expect(host.textContent).not.toContain('自动重试');
    expect(host.textContent).toContain('无法读取更新任务');
    if (status === 404) {
      expect(sessionStorage.getItem(key)).toBeNull();
      expect(host.textContent).toContain('重新检查');
    }
  });

  it.each(['failed', 'rolled_back'])('任务 %s 时结束轮询并清理缓存', async (status) => {
    sessionStorage.setItem(key, current.jobId);
    api.getSystemUpdateJobApi.mockResolvedValue({ ...current, status });
    await mount();
    await vi.advanceTimersByTimeAsync(60000);
    expect(sessionStorage.getItem(key)).toBeNull();
    expect(api.getSystemUpdateJobApi).toHaveBeenCalledOnce();
    expect(api.startSystemUpdateApi).not.toHaveBeenCalled();
  });

  it('重复确认和提交超时都不能重放更新请求', async () => {
    api.startSystemUpdateApi.mockRejectedValueOnce({ code: 'ETIMEDOUT' });
    await mount();
    await click('在线更新');
    const submit = [...host.querySelectorAll('button')].find((b) => b.textContent === '开始更新')!;
    submit.click();
    submit.click();
    await vi.advanceTimersByTimeAsync(60000);
    expect(api.startSystemUpdateApi).toHaveBeenCalledOnce();
    expect(api.getSystemUpdateJobApi).not.toHaveBeenCalled();
    expect(host.textContent).toContain('避免重复提交');
  });

  it('提交响应返回前离开再进入，接续原提交且仅发起一次轮询', async () => {
    let accept!: (value: typeof current) => void;
    api.startSystemUpdateApi.mockImplementationOnce(() => new Promise((r) => { accept = r; }));
    api.getSystemUpdateJobApi.mockResolvedValueOnce(done);
    await mount();
    await click('在线更新');
    await click('开始更新');
    app!.unmount();
    host.remove();
    await mount();
    expect(host.textContent).not.toContain('在线更新');
    accept(current);
    await vi.advanceTimersByTimeAsync(0);
    expect(api.startSystemUpdateApi).toHaveBeenCalledOnce();
    expect(api.getSystemUpdateJobApi).toHaveBeenCalledExactlyOnceWith(current.jobId);
    expect(host.textContent).toContain('更新成功');
    expect(sessionStorage.getItem(key)).toBeNull();
  });

  it('离开时取消已安排的重试，返回后只恢复旧任务', async () => {
    sessionStorage.setItem(key, current.jobId);
    api.getSystemUpdateJobApi.mockRejectedValueOnce({ status: 502 }).mockResolvedValueOnce(done);
    await mount();
    app!.unmount();
    host.remove();
    await vi.advanceTimersByTimeAsync(30000);
    expect(api.getSystemUpdateJobApi).toHaveBeenCalledOnce();
    await mount();
    expect(api.getSystemUpdateJobApi).toHaveBeenCalledTimes(2);
    expect(host.textContent).toContain('更新成功');
    expect(api.startSystemUpdateApi).not.toHaveBeenCalled();
  });

  it('不同任务的响应不能清掉原任务或误报成功', async () => {
    sessionStorage.setItem(key, current.jobId);
    api.getSystemUpdateJobApi.mockResolvedValueOnce({ ...done, jobId: 'another-job' });
    await mount();
    expect(sessionStorage.getItem(key)).toBe(current.jobId);
    expect(host.textContent).toContain('任务 ID 不匹配');
    expect(host.textContent).not.toContain('更新成功');
  });

  it('离开页面后，延迟返回的查询不能再启动轮询', async () => {
    let resolve!: (value: typeof current) => void;
    sessionStorage.setItem(key, current.jobId);
    api.getSystemUpdateJobApi.mockImplementationOnce(() => new Promise((r) => { resolve = r; }));
    await mount();
    app!.unmount();
    app = undefined;
    resolve(current);
    await vi.advanceTimersByTimeAsync(60000);
    expect(api.getSystemUpdateJobApi).toHaveBeenCalledOnce();
    expect(sessionStorage.getItem(key)).toBe(current.jobId);
  });
});
