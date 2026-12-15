// @vitest-environment happy-dom
import type { App } from 'vue';

import { createApp, nextTick, reactive, shallowRef } from 'vue';

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import DeploymentsPage from './index.vue';

const api = vi.hoisted(() => ({
  getDeploymentTargetsApi: vi.fn(),
  getDeploymentsApi: vi.fn(),
  createDeploymentApi: vi.fn(),
  listProjectsApi: vi.fn(),
  getReleaseListApi: vi.fn(),
}));
const route = reactive({ query: {} as Record<string, string> });
const push = vi.fn();
const permissions = shallowRef<string[]>([]);
const user = reactive({ userInfo: { userId: 'operator' } });
vi.mock('#/api', () => api);
vi.mock('@vben/stores', () => ({ useUserStore: () => user }));
vi.mock('vue-router', () => ({
  useRoute: () => route,
  useRouter: () => ({
    push,
    replace: ({ query }: typeof route) => { route.query = query; },
  }),
}));
vi.mock('@vben/access', () => ({ useAccess: () => ({
  hasAccessByCodes: (codes: string[]) => codes.some((code) => permissions.value.includes(code)),
}) }));
vi.mock('@vben/common-ui', () => ({ Page: { template: '<main><slot /></main>' } }));
vi.mock('ant-design-vue', async () => {
  const { defineComponent, h } = await import('vue');
  const container = defineComponent({
    setup: (_, { slots }) => () => h('div', [slots.extra?.(), slots.default?.()]),
  });
  return {
    Card: container,
    Form: Object.assign(container, { Item: container }),
    Spin: container,
    Tag: container,
    Alert: defineComponent({
      props: ['message'],
      setup: (props) => () => h('div', { role: 'alert' }, props.message),
    }),
    Button: defineComponent({
      props: ['disabled', 'loading'],
      setup: (props, { slots }) => () =>
        h('button', { disabled: props.disabled || props.loading }, slots.default?.()),
    }),
    Modal: defineComponent({
      props: ['open', 'okText', 'cancelText', 'confirmLoading', 'okButtonProps'],
      emits: ['ok', 'cancel'],
      setup: (props, { emit, slots }) => () => props.open ? h('section', [
        slots.default?.(),
        h('button', { onClick: () => emit('cancel') }, props.cancelText),
        h('button', {
          onClick: () => emit('ok'),
          disabled: props.confirmLoading || props.okButtonProps?.disabled,
        }, props.okText),
      ]) : null,
    }),
    Select: defineComponent({
      props: ['value', 'options'],
      emits: ['update:value'],
      setup: (props, { emit }) => () => h('select', {
        value: props.value || '',
        onChange: (event: Event) => emit('update:value', (event.target as HTMLSelectElement).value),
      }, [h('option', { value: '' }), ...props.options.map((option: any) =>
        h('option', { value: option.value, disabled: option.disabled }, option.label))]),
    }),
    Progress: defineComponent({
      props: ['percent'],
      setup: (props) => () => h('progress', { max: 100, value: props.percent }),
    }),
    Table: defineComponent({
      props: ['columns', 'dataSource'],
      setup: (props, { slots }) => () => h('div', props.dataSource.map((record: unknown) =>
        h('div', props.columns.map((column: unknown) => slots.bodyCell?.({ record, column }))))),
    }),
  };
});

const target = { project: 'demo', channel: 'stable', name: '新加坡节点', id: 'sg' };
const pkg = { name: 'demo.tar.gz', size: 8192, sha256: 'f'.repeat(64) };
const release = {
  project_id: 'demo', channel: 'stable', version: '1.2.0', status: 'published',
  artifacts: [pkg, { ...pkg, name: 'SHA256SUMS' }, { ...pkg, name: 'manifest.json' }],
};
const job = {
  jobId: 'a'.repeat(32), targetId: target.id, targetName: target.name,
  project: target.project, channel: target.channel, version: release.version,
  artifact: pkg.name, sha256: pkg.sha256, actor: 'operator',
  status: 'queued', message: '已提交', progress: 0,
  createdAt: '2026-12-15T09:10:00Z', updatedAt: '2026-12-15T09:10:00Z',
};

let app: App;
let host: HTMLDivElement;
async function flush(ms = 0) {
  await vi.advanceTimersByTimeAsync(ms);
  await nextTick();
}
async function mount() {
  host = document.createElement('div');
  document.body.append(host);
  app = createApp(DeploymentsPage);
  app.mount(host);
  await flush();
}
function button(label: string) {
  const item = [...host.querySelectorAll('button')].find((node) => node.textContent === label);
  if (!item) throw new Error(`未找到按钮 ${label}`);
  return item;
}
function select(label: string) {
  return host.querySelector<HTMLSelectElement>(`select[aria-label="${label}"]`)!;
}
async function choose(label: string, value: string) {
  const input = select(label);
  input.value = value;
  input.dispatchEvent(new Event('change'));
  await flush();
}
async function confirm() {
  button('部署到服务器').click();
  await flush();
  button('确认部署').click();
  await flush();
}

beforeEach(() => {
  push.mockReset();
  vi.useFakeTimers();
  sessionStorage.clear();
  for (const mock of Object.values(api)) mock.mockReset();
  permissions.value = ['release.storage.read', 'release.storage.deploy'];
  route.query = {};
  api.listProjectsApi.mockResolvedValue([
    { id: 'demo', name: '演示', active: true },
    { id: 'other', name: '其他', active: true },
    { id: 'inactive', name: '停用项目', active: false },
  ]);
  api.getReleaseListApi.mockResolvedValue([release, { ...release, version: '0.1.1', status: 'draft' }]);
  api.getDeploymentTargetsApi.mockResolvedValue([target, { ...target, channel: 'beta', id: 'preview' }]);
  api.getDeploymentsApi.mockResolvedValue([]);
  api.createDeploymentApi.mockResolvedValue(job);
});
afterEach(() => {
  app.unmount();
  host.remove();
  vi.useRealTimers();
});

describe('服务器部署', () => {
  it('仅持有 AWS 管理权限时提供账号入口，跳转不会提交部署', async () => {
    await mount();
    expect(host.textContent).not.toContain('管理 AWS 账号');
    permissions.value = [...permissions.value, 'aws.accounts.manage'];
    await flush();
    button('管理 AWS 账号').click();
    expect(push).toHaveBeenCalledExactlyOnceWith({ name: 'AwsAccounts' });
    expect(api.createDeploymentApi).not.toHaveBeenCalled();
  });

  it.each(['read', 'deploy'])('只有 %s 权限时不展示入口也不访问接口', async (code) => {
    permissions.value = [`release.storage.${code}`];
    await mount();
    expect(host.textContent).toContain('需要同时拥有发行读取和服务器部署权限');
    expect(api.listProjectsApi).not.toHaveBeenCalled();
    expect(api.getDeploymentsApi).not.toHaveBeenCalled();
  });

  it('只允许已发布版本的单个制品，确认并防重提交，持续读取到终态', async () => {
    await mount();
    expect(api.getReleaseListApi).toHaveBeenCalledExactlyOnceWith('demo', 'stable', false);
    expect(host.textContent).not.toContain('停用项目');
    expect(host.textContent).not.toContain('0.1.1');
    expect(host.textContent).not.toContain('preview');
    expect(button('部署到服务器').disabled).toBe(true);
    await choose('已发布版本', release.version);
    expect(select('部署制品').value).toBe(pkg.name);
    expect(select('部署制品').textContent).not.toMatch(/SHA256SUMS|manifest.json/);
    expect(host.textContent).toContain(pkg.sha256);
    expect(host.textContent).toContain('8,192 字节');
    await choose('目标服务器', 'sg');
    button('部署到服务器').click();
    await flush();
    expect(host.querySelector('section')?.textContent).toContain('新加坡节点（sg）');
    expect(host.querySelector('section')?.textContent).toContain('服务可能重启');
    button('取消').click();
    await flush();
    expect(api.createDeploymentApi).not.toHaveBeenCalled();
    button('部署到服务器').click();
    await flush();
    button('确认部署').click();
    button('确认部署').click();
    await flush();
    expect(api.createDeploymentApi).toHaveBeenCalledExactlyOnceWith({
      project: 'demo', targetId: 'sg', channel: 'stable', artifact: pkg.name,
      version: '1.2.0', requestId: expect.stringMatching(/^[0-9a-f]{32}$/),
    });
    expect(host.textContent).toContain('排队中');
    expect(button('部署到服务器').disabled).toBe(true);
    api.getDeploymentsApi.mockResolvedValueOnce([{ ...job, status: 'running', progress: 60 }])
      .mockResolvedValueOnce([{ ...job, status: 'succeeded', progress: 100 }]);
    await flush(2000);
    expect(host.textContent).toContain('部署中');
    expect(host.querySelector('progress')?.value).toBe(60);
    await flush(2000);
    expect(host.textContent).toContain('部署成功');
    await flush(6000);
    expect(api.getDeploymentsApi).toHaveBeenCalledTimes(3);
  });

  it('发行页带入指定渠道和版本，切换渠道后清空目标与版本', async () => {
    route.query = { project: 'demo', channel: 'beta', version: release.version };
    api.getReleaseListApi.mockResolvedValueOnce([{ ...release, channel: 'beta',
      artifacts: [pkg, { ...pkg, name: 'more.zip' }] }]);
    await mount();
    expect(select('已发布版本').value).toBe(release.version);
    expect(select('部署制品').value).toBe('');
    await choose('目标服务器', 'preview');
    expect(button('部署到服务器').disabled).toBe(true);
    await choose('部署制品', 'more.zip');
    expect(button('部署到服务器').disabled).toBe(false);
    await choose('发行渠道', 'stable');
    expect(select('已发布版本').value).toBe('');
    expect(select('目标服务器').value).toBe('');
    expect(api.createDeploymentApi).not.toHaveBeenCalled();
  });

  it('切换项目后忽略旧请求，再次进入恢复当前项目和运行任务', async () => {
    let done!: (items: unknown[]) => void;
    api.getDeploymentsApi.mockReturnValueOnce(new Promise((resolve) => { done = resolve; }));
    await mount();
    await choose('项目', 'other');
    done([job]);
    await flush();
    expect(host.textContent).toContain('暂无部署记录');
    expect(host.textContent).toContain('FUWU_DEPLOY_TARGETS_FILE');
    expect(host.textContent).not.toContain(job.targetName);
    app.unmount();
    host.remove();
    route.query = {};
    api.getDeploymentsApi.mockResolvedValueOnce([{ ...job, project: 'other', status: 'running' }])
      .mockResolvedValueOnce([{ ...job, project: 'other', status: 'failed', message: '远端结果未确认' }]);
    await mount();
    expect(api.getDeploymentsApi).toHaveBeenLastCalledWith('other');
    expect(host.textContent).toContain('部署中');
    await flush(2000);
    expect(host.textContent).toContain('部署失败');
    expect(host.textContent).toContain('远端结果未确认');
    expect(host.textContent).toContain('请先核实目标服务器');
  });

  it('响应丢失后先刷新记录，手动重新确认时沿用同一个请求标识', async () => {
    api.createDeploymentApi.mockRejectedValueOnce(new Error('敏感响应内容'));
    await mount();
    await choose('已发布版本', release.version);
    await choose('目标服务器', 'sg');
    await confirm();
    expect(host.textContent).toContain('暂时无法确认提交结果');
    expect(host.textContent).not.toContain('敏感响应内容');
    expect(api.getDeploymentsApi).toHaveBeenCalledTimes(2);
    await confirm();
    expect(api.createDeploymentApi).toHaveBeenCalledTimes(2);
    expect(api.createDeploymentApi.mock.calls[0]).toEqual(api.createDeploymentApi.mock.calls[1]);
  });

  it('轮询失败暂停并保留现场，刷新恢复，失去授权后停止请求', async () => {
    api.getDeploymentsApi.mockResolvedValue([{ ...job, status: 'running' }])
      .mockResolvedValueOnce([job]).mockRejectedValueOnce(new Error());
    await mount();
    expect(select('目标服务器').querySelector<HTMLOptionElement>('[value="sg"]')?.disabled).toBe(true);
    await flush(6000);
    expect(host.textContent).toContain('已暂停轮询');
    expect(host.textContent).toContain('排队中');
    expect(api.getDeploymentsApi).toHaveBeenCalledTimes(2);
    button('刷新记录').click();
    await flush();
    expect(host.textContent).toContain('部署中');
    permissions.value = ['release.storage.read'];
    await flush(6000);
    expect(api.getDeploymentsApi).toHaveBeenCalledTimes(3);
    expect(host.textContent).not.toContain('新加坡节点');
  });
});
