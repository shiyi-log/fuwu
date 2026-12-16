// @vitest-environment happy-dom

import { createApp, defineComponent, h, nextTick, ref } from 'vue';
import type { App } from 'vue';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({ getRuntimeStatusApi: vi.fn() }));
const permissions = ref<string[]>([]);

vi.mock('#/api', () => api);
vi.mock('@vben/access', () => ({
  useAccess: () => ({ hasAccessByCodes: (codes: string[]) => codes.every((code) => permissions.value.includes(code)) }),
}));
vi.mock('@vben/common-ui', () => ({
  Page: defineComponent({ props: ['title', 'description'], setup: (props, { slots }) => () => h('main', [h('header', [h('h1', props.title as string), h('p', props.description as string)]), ...(slots.default?.() || [])]) }),
}));
vi.mock('@vben/icons', () => ({
  Activity: defineComponent({ setup: () => () => h('span') }),
  CircleAlert: defineComponent({ setup: () => () => h('span') }),
  CircleCheckBig: defineComponent({ setup: () => () => h('span') }),
  CircleX: defineComponent({ setup: () => () => h('span') }),
  RotateCw: defineComponent({ setup: () => () => h('span') }),
}));
vi.mock('ant-design-vue', async () => {
  const { defineComponent, h } = await import('vue');
  return {
    Alert: defineComponent({ props: ['message'], setup: (props) => () => h('div', { role: 'alert' }, props.message) }),
    Button: defineComponent({ props: ['loading'], emits: ['click'], setup: (props, { emit, slots }) => () => h('button', { disabled: props.loading, onClick: () => emit('click') }, [slots.icon?.(), ...(slots.default?.() || [])]) }),
  };
});

import RuntimeStatusPage from './index.vue';

const healthyStatus = {
  status: 'healthy', checkedAt: '2026-11-27T00:00:00Z',
  components: {
    application: { status: 'healthy', version: '0.1.3' },
    database: { status: 'healthy', latencyMs: 1, releaseRepositoryLatencyMs: 2 },
    objectStorage: {
      status: 'healthy', provider: 'S3ObjectStore', bucket: 'releases', region: 'us-east-1',
      reachable: true, connectivityCheckedAt: '2026-11-27T00:00:00Z',
    },
  },
} as const;

let app: App | undefined;
let host: HTMLDivElement;
async function flush() { for (let index = 0; index < 8; index += 1) await Promise.resolve(); await nextTick(); }
async function mount() { host = document.createElement('div'); document.body.append(host); app = createApp(RuntimeStatusPage); app.mount(host); await flush(); }

beforeEach(() => {
  vi.clearAllMocks();
  permissions.value = ['settings.manage'];
  api.getRuntimeStatusApi.mockResolvedValue(healthyStatus);
});
afterEach(() => { app?.unmount(); app = undefined; host?.remove(); });

describe('runtime status page', () => {
  it('loads live component state and displays the application version', async () => {
    await mount();
    expect(api.getRuntimeStatusApi).toHaveBeenCalledOnce();
    expect(host.textContent).toContain('运行正常');
    expect(host.textContent).toContain('SQLite 数据库');
    expect(host.textContent).toContain('2 ms');
    expect(host.textContent).toContain('S3ObjectStore');
    expect(host.textContent).toContain('0.1.3');
  });

  it('reports memory storage as non-persistent and supports refresh', async () => {
    api.getRuntimeStatusApi.mockResolvedValue({
      ...healthyStatus,
      status: 'degraded',
      components: {
        ...healthyStatus.components,
        objectStorage: {
          status: 'not_configured', provider: 'MemoryObjectStore', bucket: null,
          region: null, reachable: null, connectivityCheckedAt: null,
        },
      },
    });
    await mount();
    expect(host.textContent).toContain('服务可用，持久化未配置');
    expect(host.textContent).toContain('数据不会持久保存');
    const button = host.querySelector('button')!;
    button.click();
    await flush();
    expect(api.getRuntimeStatusApi).toHaveBeenCalledTimes(2);
  });

  it('does not request status without settings management permission', async () => {
    permissions.value = [];
    await mount();
    expect(api.getRuntimeStatusApi).not.toHaveBeenCalled();
    expect(host.textContent).toContain('当前账号没有运行状态查看权限');
  });

  it('reports request failures without exposing provider details', async () => {
    api.getRuntimeStatusApi.mockRejectedValue(new Error('sensitive provider response'));
    await mount();
    expect(host.textContent).toContain('运行状态读取失败');
    expect(host.textContent).not.toContain('sensitive provider response');
  });
});
