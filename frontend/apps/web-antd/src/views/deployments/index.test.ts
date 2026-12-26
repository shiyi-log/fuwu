// @vitest-environment happy-dom
import type { App } from 'vue';

import { createApp, nextTick, reactive, shallowRef } from 'vue';

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import DeploymentsPage from './index.vue';

const api = vi.hoisted(() => ({
  getAwsAccountsApi: vi.fn(),
  getLightsailOptionsApi: vi.fn(),
  getInstallationsApi: vi.fn(),
  planInstallationApi: vi.fn(),
  createInstallationApi: vi.fn(),
  getDeploymentTargetsApi: vi.fn(),
  getDeploymentsApi: vi.fn(),
  getDeploymentRecordsApi: vi.fn(),
  registerManualDeploymentApi: vi.fn(),
  createDeploymentApi: vi.fn(),
  removeDeploymentTargetApi: vi.fn(),
  listProjectsApi: vi.fn(),
  getReleaseListApi: vi.fn(),
}));
const route = reactive({ query: {} as Record<string, string | undefined> });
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
    Input: defineComponent({
      props: ['value', 'type'],
      emits: ['update:value'],
      setup: (props, { emit }) => () => h('input', {
        type: props.type || 'text',
        value: props.value || '',
        onInput: (event: Event) => emit('update:value', (event.target as HTMLInputElement).value),
      }),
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
const imported = { ...target, id: 'ls-sg', name: '新加坡应用', source: 'lightsail' };
const targetList = (...items: (typeof target)[]) => ({ items, unavailable: [] });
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
  user.userInfo.userId = 'operator';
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
  api.getDeploymentTargetsApi.mockResolvedValue(targetList(target, { ...target, channel: 'beta', id: 'preview' }));
  api.getDeploymentsApi.mockResolvedValue([]);
  api.getDeploymentRecordsApi.mockResolvedValue([]);
  api.getInstallationsApi.mockResolvedValue([]);
  api.createDeploymentApi.mockResolvedValue(job);
});
afterEach(() => {
  app.unmount();
  host.remove();
  vi.useRealTimers();
});

describe('服务器部署', () => {
  it('把手动部署、记录和外部事实登记分开说明，空目标时保留可理解的前置条件', async () => {
    api.getDeploymentTargetsApi.mockResolvedValue(targetList());
    await mount();
    expect(button('手动部署').getAttribute('aria-pressed')).toBe('true');
    expect(host.querySelector('[aria-label="部署流程"]')?.textContent).toContain('部署登记');
    expect(host.querySelector('[aria-label="部署流程"]')?.textContent).not.toContain('项目安装');
    expect(host.textContent).toContain('此项目尚未配置服务器');
    expect(host.textContent).toContain('暂无部署记录');
    const manual = host.querySelector<HTMLElement>('[aria-label="手动部署与记录"]')!;
    const registry = host.querySelector<HTMLElement>('[aria-label="部署登记"]')!;
    expect(manual.style.display).not.toBe('none');
    expect(registry.style.display).toBe('none');
    expect(button('部署到服务器').disabled).toBe(true);
    button('部署登记').click();
    await flush();
    expect(button('部署登记').getAttribute('aria-pressed')).toBe('true');
    expect(manual.style.display).toBe('none');
    expect(registry.style.display).not.toBe('none');
    expect(host.textContent).toContain('只记录已经完成的外部部署');
    expect(button('手工补登记').disabled).toBe(false);
    button('手动部署').click();
    await flush();
    expect(button('手动部署').getAttribute('aria-pressed')).toBe('true');
    expect(api.createDeploymentApi).not.toHaveBeenCalled();
    expect(api.registerManualDeploymentApi).not.toHaveBeenCalled();
  });

  it('项目链接失效时仍可独立查看和补登记部署事实', async () => {
    route.query = { project: 'missing' };
    await mount();
    expect(select('项目').value).toBe('');
    button('部署登记').click();
    await flush();
    expect(select('登记项目筛选').textContent).toContain('其他');
    expect(button('手工补登记').disabled).toBe(false);
    expect(api.getDeploymentRecordsApi).toHaveBeenCalled();
    expect(api.createDeploymentApi).not.toHaveBeenCalled();
  });

  it('登记筛选与手动部署各自保留，发行深链返回手动部署且不提交', async () => {
    await mount();
    await choose('目标服务器', 'sg');
    button('部署登记').click();
    await flush();
    await choose('登记项目筛选', 'other');
    button('手动部署').click();
    await flush();
    expect(select('目标服务器').value).toBe('sg');
    button('部署登记').click();
    await flush();
    expect(select('登记项目筛选').value).toBe('other');
    route.query = { project: 'demo', channel: 'stable', version: release.version };
    await flush();
    expect(button('手动部署').getAttribute('aria-pressed')).toBe('true');
    expect(select('已发布版本').value).toBe(release.version);
    expect(api.createDeploymentApi).not.toHaveBeenCalled();
    expect(api.registerManualDeploymentApi).not.toHaveBeenCalled();
  });

  it('登记另一台服务器成功后仍保留超时请求的重试编号', async () => {
    await mount();
    button('部署登记').click();
    await flush();
    const attempt = async (server: string) => {
      button('手工补登记').click();
      await flush();
      for (const [label, value] of [['已部署版本', '1.2.3'], ['补登记服务器', server], ['实际部署时间', '2025-10-10T09:00']] as const) {
        const input = host.querySelector<HTMLInputElement>(`input[aria-label="${label}"]`)!;
        input.value = value;
        input.dispatchEvent(new Event('input'));
      }
      await flush();
      button('保存登记').click();
      await flush();
    };
    api.registerManualDeploymentApi.mockRejectedValueOnce(new Error('timeout'))
      .mockResolvedValue({ project: 'demo', channel: 'beta', version: '1.2.3' });
    await attempt('server-a');
    button('取消').click();
    await flush();
    await attempt('server-b');
    await attempt('server-a');
    const ids = api.registerManualDeploymentApi.mock.calls.map(([body]) => body.requestId);
    expect(ids).toHaveLength(3);
    expect(ids[0]).not.toEqual(ids[1]);
    expect(ids[0]).toEqual(ids[2]);
  });

  it('补登记外部版本，重试复用请求编号，成功后只读取登记列表', async () => {
    await mount();
    button('部署登记').click();
    await flush();
    button('手工补登记').click();
    await flush();
    expect(button('保存登记').disabled).toBe(true);
    await choose('补登记项目', 'other');
    await choose('补登记渠道', 'stable');
    for (const [label, value] of [['已部署版本', '2.10.3'], ['补登记服务器', 'sg-01'], ['实际部署时间', '2025-11-23T09:05']] as const) {
      const input = host.querySelector<HTMLInputElement>(`input[aria-label="${label}"]`)!;
      input.value = value;
      input.dispatchEvent(new Event('input'));
    }
    await flush();
    api.registerManualDeploymentApi.mockRejectedValueOnce(new Error('timeout')).mockResolvedValueOnce({
      project: 'other', channel: 'stable', version: '2.10.3',
    });
    button('保存登记').click();
    await flush();
    expect(host.textContent).toContain('未确认保存结果');
    button('保存登记').click();
    await flush();
    expect(api.registerManualDeploymentApi).toHaveBeenCalledTimes(2);
    expect(api.registerManualDeploymentApi.mock.calls[0]).toEqual(api.registerManualDeploymentApi.mock.calls[1]);
    expect(api.registerManualDeploymentApi).toHaveBeenLastCalledWith(expect.objectContaining({
      project: 'other', channel: 'stable', targetName: 'sg-01', version: '2.10.3',
      requestId: expect.stringMatching(/^[a-f0-9]{32}$/), deployedAt: new Date('2025-11-23T09:05').toISOString(),
    }));
    expect(api.getDeploymentRecordsApi).toHaveBeenLastCalledWith(expect.objectContaining({
      project: 'other', channel: 'stable', includeManual: true,
    }));
    expect(host.textContent).toContain('未触发部署任务');
    expect(api.createDeploymentApi).not.toHaveBeenCalled();
    expect(api.createInstallationApi).not.toHaveBeenCalled();
  });

  it('仅持有 AWS 管理权限时提供账号入口，跳转不会提交部署', async () => {
    await mount();
    expect(host.textContent).not.toContain('从 Lightsail 导入目标');
    permissions.value = [...permissions.value, 'aws.accounts.manage'];
    await flush();
    button('从 Lightsail 导入目标').click();
    expect(push).toHaveBeenCalledExactlyOnceWith({ name: 'AwsAccounts' });
    button('创建服务器').click();
    expect(push).toHaveBeenLastCalledWith({ name: 'AwsAccounts' });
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

  it('按导入链接选中项目、渠道和实例，刷新保留选择，确认后才部署指定制品', async () => {
    const scope = { project: 'other', channel: 'beta', targetId: imported.id };
    route.query = scope;
    api.getDeploymentTargetsApi.mockResolvedValue(targetList(
      { ...target, project: 'other', channel: 'beta' },
      { ...imported, project: 'other', channel: 'beta' },
    ));
    api.getReleaseListApi.mockResolvedValue([{
      ...release, project_id: 'other', channel: 'beta',
      artifacts: [pkg, { ...pkg, name: 'bundle.zip' }],
    }]);
    api.createDeploymentApi.mockResolvedValue({ ...job, ...scope, artifact: 'bundle.zip' });
    await mount();
    expect(api.getReleaseListApi).toHaveBeenCalledExactlyOnceWith('other', 'beta', false);
    expect(select('项目').value).toBe('other');
    expect(select('发行渠道').value).toBe('beta');
    expect(select('目标服务器').value).toBe(imported.id);
    expect(host.textContent).toContain('已选择 Lightsail 目标');
    expect(host.textContent).not.toContain('移除部署目标');
    expect(button('部署到服务器').disabled).toBe(true);
    await choose('已发布版本', release.version);
    expect(button('部署到服务器').disabled).toBe(true);
    await choose('部署制品', 'bundle.zip');
    button('刷新版本和目标').click();
    await flush();
    button('刷新项目').click();
    await flush();
    expect(select('已发布版本').value).toBe(release.version);
    expect(select('部署制品').value).toBe('bundle.zip');
    expect(select('目标服务器').value).toBe(imported.id);
    button('部署到服务器').click();
    await flush();
    expect(host.querySelector('section')?.textContent).toContain('新加坡应用（ls-sg）');
    expect(api.createDeploymentApi).not.toHaveBeenCalled();
    button('确认部署').click();
    await flush();
    expect(api.createDeploymentApi).toHaveBeenCalledExactlyOnceWith({
      ...scope, version: release.version, artifact: 'bundle.zip', requestId: expect.any(String),
    });
    expect(host.textContent).toContain('排队中');
  });

  it.each([
    { project: 'demo', channel: 'stable', targetId: 'preview' },
    { project: 'demo', channel: 'stable', targetId: 'missing' },
    { project: 'demo', channel: 'invalid', targetId: 'sg' },
    { channel: 'stable', targetId: 'sg' },
    { project: 'demo', targetId: 'sg' },
  ])('链接范围不匹配或目标丢失时不回退到其他服务器 %j', async (query) => {
    route.query = query;
    await mount();
    await choose('已发布版本', release.version);
    expect(select('目标服务器').value).toBe('');
    expect(host.textContent).toContain('请重新选择');
    expect(button('部署到服务器').disabled).toBe(true);
  });

  it('同项目再次导入时使用新目标，刷新发现已移除时清空，切换项目或渠道不沿用', async () => {
    route.query = { project: 'demo', channel: 'stable', targetId: imported.id };
    const another = { ...imported, id: 'ls-02' };
    api.getDeploymentTargetsApi.mockResolvedValue(targetList(imported, another));
    await mount();
    route.query = { ...route.query, targetId: another.id };
    await flush();
    expect(select('目标服务器').value).toBe(another.id);
    api.getDeploymentTargetsApi.mockResolvedValueOnce(targetList(imported));
    button('刷新版本和目标').click();
    await flush();
    expect(select('目标服务器').value).toBe('');
    expect(host.textContent).toContain('指定目标在当前项目或渠道不可用');
    await choose('目标服务器', imported.id);
    await choose('发行渠道', 'beta');
    await choose('发行渠道', 'stable');
    expect(select('目标服务器').value).toBe('');
    await choose('目标服务器', imported.id);
    api.getDeploymentTargetsApi.mockResolvedValueOnce(targetList({ ...imported, project: 'other' }));
    await choose('项目', 'other');
    expect(select('目标服务器').value).toBe('');
    expect(route.query).toEqual({ project: 'other' });
  });

  it('读取目标失败时禁用操作，重试仅恢复通过列表核对的预选项', async () => {
    permissions.value = [...permissions.value, 'aws.accounts.manage'];
    route.query = { project: 'demo', channel: 'stable', targetId: imported.id, version: release.version };
    api.getDeploymentTargetsApi.mockRejectedValueOnce(new Error()).mockResolvedValue(targetList(target, imported));
    await mount();
    expect(button('部署到服务器').disabled).toBe(true);
    expect(host.textContent).not.toContain('移除部署目标');
    button('刷新版本和目标').click();
    await flush();
    expect(select('目标服务器').value).toBe(imported.id);
    expect(select('部署制品').value).toBe(pkg.name);
    expect(button('部署到服务器').disabled).toBe(false);
    api.getDeploymentTargetsApi.mockRejectedValueOnce(new Error());
    button('刷新版本和目标').click();
    await flush();
    expect(button('部署到服务器').disabled).toBe(true);
    expect(host.textContent).not.toContain('移除部署目标');
  });

  it('只允许有 AWS 管理权限的用户二次确认移除导入目标，保留本地配置目标和历史', async () => {
    permissions.value = [...permissions.value, 'aws.accounts.manage'];
    api.getDeploymentTargetsApi.mockResolvedValue(targetList(target, imported));
    api.getDeploymentsApi.mockResolvedValue([{ ...job, targetId: imported.id, status: 'succeeded' }]);
    await mount();
    await choose('目标服务器', target.id);
    expect(host.textContent).not.toContain('移除部署目标');
    await choose('目标服务器', imported.id);
    button('移除部署目标').click();
    await flush();
    expect(host.querySelector('section')?.textContent).toContain('不会删除 Lightsail 实例');
    expect(host.querySelector('section')?.textContent).toContain('新加坡应用（ls-sg）');
    button('取消').click();
    await flush();
    expect(api.removeDeploymentTargetApi).not.toHaveBeenCalled();
    button('移除部署目标').click();
    await flush();
    permissions.value = ['release.storage.read', 'release.storage.deploy'];
    await flush();
    expect(host.querySelector('section')).toBeNull();
    expect(host.textContent).not.toContain('移除部署目标');
    permissions.value = [...permissions.value, 'aws.accounts.manage'];
    await flush();
    button('移除部署目标').click();
    await flush();
    button('确认移除').click();
    button('确认移除').click();
    await flush();
    expect(api.removeDeploymentTargetApi).toHaveBeenCalledExactlyOnceWith('demo', imported.id);
    expect(select('目标服务器').value).toBe('');
    expect(select('目标服务器').textContent).toContain(target.name);
    expect(select('目标服务器').textContent).not.toContain(imported.name);
    expect(host.textContent).toContain('部署成功');
    expect(api.createDeploymentApi).not.toHaveBeenCalled();
  });

  it('移除遇到并发部署时保留目标并刷新任务，任务结束前禁止部署和移除', async () => {
    permissions.value = [...permissions.value, 'aws.accounts.manage'];
    route.query = { project: 'demo', channel: 'stable', targetId: imported.id, version: release.version };
    api.getDeploymentTargetsApi.mockResolvedValue(targetList(imported));
    api.removeDeploymentTargetApi.mockRejectedValueOnce({ status: 409 });
    await mount();
    api.getDeploymentsApi.mockResolvedValue([{ ...job, targetId: imported.id }]);
    button('移除部署目标').click();
    await flush();
    button('确认移除').click();
    await flush();
    expect(select('目标服务器').value).toBe(imported.id);
    expect(api.getDeploymentsApi).toHaveBeenCalledTimes(2);
    expect(host.textContent).toContain('请等待任务结束后再移除');
    expect(button('移除部署目标').disabled).toBe(true);
    expect(button('部署到服务器').disabled).toBe(true);
  });

  it('单独列出当前渠道的失效实例，仅允许管理员移除，保留另一台已选服务器', async () => {
    route.query = { project: 'demo', channel: 'stable', targetId: imported.id, version: release.version };
    api.getDeploymentTargetsApi.mockResolvedValue({
      items: [target],
      unavailable: [imported, { ...imported, id: 'ls-beta', name: '测试服务器', channel: 'beta' }],
    });
    await mount();
    expect(host.textContent).toContain('SSH 登录或绑定不可用');
    expect(host.textContent).toContain('新加坡应用（ls-sg）');
    expect(host.textContent).not.toContain('测试服务器');
    expect(select('目标服务器').textContent).not.toContain(imported.name);
    expect(select('目标服务器').value).toBe('');
    expect(button('部署到服务器').disabled).toBe(true);
    expect(host.textContent).not.toContain('移除失效目标');
    permissions.value = [...permissions.value, 'aws.accounts.manage'];
    await choose('目标服务器', target.id);
    button('移除失效目标').click();
    await flush();
    expect(host.querySelector('section')?.textContent).toContain('新加坡应用（ls-sg）');
    expect(api.removeDeploymentTargetApi).not.toHaveBeenCalled();
    button('确认移除').click();
    await flush();
    expect(api.removeDeploymentTargetApi).toHaveBeenCalledExactlyOnceWith('demo', imported.id);
    expect(host.textContent).not.toContain('SSH 登录或绑定不可用');
    expect(select('目标服务器').value).toBe(target.id);
    expect(button('部署到服务器').disabled).toBe(false);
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
    expect(api.getDeploymentsApi).toHaveBeenCalledTimes(3);
    expect(host.textContent).not.toContain('已暂停轮询');
    expect(host.textContent).not.toContain('排队中');
    expect(host.textContent).toContain('部署中');
    permissions.value = ['release.storage.read'];
    await flush(6000);
    expect(api.getDeploymentsApi).toHaveBeenCalledTimes(3);
    expect(host.textContent).not.toContain('新加坡节点');
  });
});

describe('一键安装', () => {
  const aws = { id: 'aws1', name: '演示账号', accountId: '123456789012', region: 'ap-southeast-1' };
  const selection = {
    project: 'demo', region: aws.region, accountKey: aws.id,
    channel: release.channel, version: release.version, artifact: pkg.name,
  };
  const reuse = {
    planId: 'f'.repeat(64), action: 'reuse', serverName: 'sg-01', instanceRef: 'c'.repeat(64),
    profileName: '站点安装', port: 8080, healthPath: '/health',
  };
  const create = { ...reuse, action: 'create', instanceRef: '', serverName: 'demo-02' };
  const installation = { ...job, ...reuse, region: aws.region };

  beforeEach(() => {
    permissions.value = [...permissions.value, 'aws.accounts.manage'];
    api.getAwsAccountsApi.mockResolvedValue({ items: [aws], regions: [aws.region, 'us-east-1'] });
    api.getReleaseListApi.mockResolvedValue([{ ...release, latest: true }]);
    api.getLightsailOptionsApi.mockResolvedValue({
      zones: ['ap-southeast-1a'], blueprints: [
        { id: 'ubuntu_22_04', name: 'Ubuntu 22.04' }, { id: 'ubuntu_24_04', name: 'Ubuntu 24.04' },
      ],
      bundles: [{ id: 'small', name: '小型', price: 7 }, { id: 'medium', name: '中型', price: 12 }],
    });
    api.planInstallationApi.mockResolvedValue(reuse);
    api.createInstallationApi.mockResolvedValue(installation);
  });

  async function openPlan() {
    await mount();
    button('项目安装').click();
    await flush();
    button('一键安装').click();
    await flush();
    button('查看安装计划').click();
    await flush();
  }

  it('优先复用，不查询套餐，不发计费参数，确认一次后轮询并刷新部署目标', async () => {
    await openPlan();
    expect(api.planInstallationApi).toHaveBeenCalledExactlyOnceWith(selection);
    expect(api.getLightsailOptionsApi).not.toHaveBeenCalled();
    expect(host.textContent).toContain('不会自动新建');
    expect(host.textContent).toContain(reuse.serverName);
    expect(host.textContent).not.toContain('美元');
    expect(api.createInstallationApi).not.toHaveBeenCalled();
    button('确认复用并安装').click();
    button('确认复用并安装').click();
    await flush();
    expect(api.createInstallationApi).toHaveBeenCalledExactlyOnceWith({
      ...selection, planId: reuse.planId, action: 'reuse', instanceRef: reuse.instanceRef, serverName: reuse.serverName,
      requestId: expect.stringMatching(/^[0-9a-f]{32}$/),
    });
    expect(host.textContent).toContain('等待安装');
    api.getInstallationsApi.mockResolvedValueOnce([{ ...installation, status: 'running', progress: 55 }])
      .mockResolvedValueOnce([{
        ...installation, status: 'succeeded', message: '健康检查通过', progress: 100,
        accessUrl: 'http://127.0.0.1:8080',
      }]);
    await flush(2000);
    expect(host.textContent).toContain('安装中');
    expect(host.querySelector('progress')?.value).toBe(55);
    await flush(2000);
    expect(host.textContent).toContain('健康检查通过');
    expect(host.textContent).toContain('http://127.0.0.1:8080');
    expect(host.querySelector('a[href^="http://127.0.0.1"]')).toBeNull();
    expect(api.getDeploymentTargetsApi).toHaveBeenCalledTimes(2);
    await flush(4000);
    expect(api.getInstallationsApi).toHaveBeenCalledTimes(3);
  });

  it.each(['已排队', '提交中'])('安装%s时切换项目再返回，继续跟踪原任务且不重复提交', async (phase) => {
    let finish!: (value: typeof installation) => void;
    if (phase === '提交中') {
      api.createInstallationApi.mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }));
    }
    await openPlan();
    button('确认复用并安装').click();
    await flush();
    if (phase === '已排队') expect(host.textContent).toContain('等待安装');

    route.query = { project: 'other' };
    await flush();
    expect(api.getInstallationsApi).toHaveBeenLastCalledWith('other');
    expect(host.textContent).not.toContain(reuse.serverName);
    const running = { ...installation, status: 'running', progress: 55 };
    if (phase === '已排队') api.getInstallationsApi.mockResolvedValueOnce([running]);
    route.query = { project: 'demo' };
    await flush();
    if (phase === '提交中') {
      expect(host.textContent).toContain('当前项目暂无安装记录');
      api.getInstallationsApi.mockResolvedValueOnce([running]);
      finish(installation);
      await flush();
    }
    expect(api.getInstallationsApi).toHaveBeenLastCalledWith('demo');
    expect(host.textContent).toContain('安装中');
    expect(host.textContent).toContain(reuse.serverName);
    api.getInstallationsApi.mockResolvedValueOnce([{ ...installation, status: 'succeeded', progress: 100 }]);
    await flush(2000);
    expect(host.textContent).toContain('安装成功');
    api.getInstallationsApi.mockClear();
    await flush(4000);
    expect(api.getInstallationsApi).not.toHaveBeenCalled();
    expect(api.createInstallationApi).toHaveBeenCalledOnce();
  });

  it.each(['项目', '账号', '权限'])('安装提交后变更%s，旧请求完成不会刷新或写入其他范围', async (change) => {
    let finish!: (value: typeof installation) => void;
    api.createInstallationApi.mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }));
    await openPlan();
    button('确认复用并安装').click();
    await flush();
    if (change === '项目') route.query = { project: 'other' };
    if (change === '账号') user.userInfo.userId = 'another-operator';
    if (change === '权限') permissions.value = ['release.storage.read', 'release.storage.deploy'];
    await flush();
    api.getInstallationsApi.mockClear();
    finish(installation);
    await flush(4000);
    expect(api.getInstallationsApi).not.toHaveBeenCalled();
    expect(host.textContent).not.toContain(reuse.serverName);
    expect(api.createInstallationApi).toHaveBeenCalledOnce();
  });

  it('新建时默认选中 2 核 4 GB，确认计费后才按预览价格提交', async () => {
    api.planInstallationApi.mockResolvedValue(create);
    api.getLightsailOptionsApi.mockResolvedValue({
      zones: ['ap-southeast-1a'], blueprints: [{ id: 'ubuntu_24_04', name: 'Ubuntu 24.04' }],
      bundles: [
        { id: 'nano', name: '小型', price: 5 },
        { id: 'medium_3_0', name: 'Medium', price: 24, isDefault: true, cpuCount: 2, ramSizeInGb: 4 },
      ],
    });
    await openPlan();
    expect(select('安装套餐').value).toBe('medium_3_0');
    expect(host.textContent).toContain('2 核 4 GB · 24 美元/月');
    expect(host.textContent).toContain('套餐月费 24 美元');
    expect(api.createInstallationApi).not.toHaveBeenCalled();
    button('确认创建、计费并安装').click();
    await flush();
    expect(api.createInstallationApi).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({
      bundle: 'medium_3_0', price: 24, confirmBilling: true,
    }));
  });

  it('新实例必须选择套餐并确认月费，超时重试复用服务器名称和原始请求编号', async () => {
    api.planInstallationApi.mockResolvedValue(create);
    api.createInstallationApi.mockRejectedValueOnce(new Error('敏感错误'))
      .mockResolvedValueOnce({ ...installation, ...create });
    await openPlan();
    expect(api.getLightsailOptionsApi).toHaveBeenCalledExactlyOnceWith(aws.id, aws.region);
    expect(select('安装镜像').textContent).not.toContain('Ubuntu 22.04');
    expect(host.textContent).toContain('未找到可用的通用双栈 2 核 4 GB');
    expect(button('确认创建、计费并安装').disabled).toBe(true);
    await choose('安装套餐', 'small');
    expect(host.textContent).toContain('套餐月费 7 美元');
    expect(api.createInstallationApi).not.toHaveBeenCalled();
    button('确认创建、计费并安装').click();
    button('确认创建、计费并安装').click();
    await flush();
    expect(api.createInstallationApi).toHaveBeenCalledExactlyOnceWith({
      ...selection, planId: create.planId, action: 'create', serverName: create.serverName, instanceRef: '', zone: 'ap-southeast-1a',
      blueprint: 'ubuntu_24_04', bundle: 'small', price: 7, confirmBilling: true,
      requestId: expect.stringMatching(/^[0-9a-f]{32}$/),
    });
    expect(host.textContent).not.toContain('敏感错误');
    expect(api.getInstallationsApi).toHaveBeenCalledTimes(2);
    button('按原请求重试').click();
    await flush();
    expect(api.createInstallationApi.mock.calls[1]).toEqual(api.createInstallationApi.mock.calls[0]);
    expect(api.planInstallationApi).toHaveBeenCalledTimes(1);
  });

  it('计划过期时要求重新核对，不自动把复用任务改为计费创建', async () => {
    api.createInstallationApi.mockRejectedValueOnce({ status: 409, serverCode: 'install_plan_changed' });
    await openPlan();
    button('确认复用并安装').click();
    await flush();
    expect(api.planInstallationApi).toHaveBeenCalledTimes(1);
    expect(api.createInstallationApi).toHaveBeenCalledTimes(1);
    expect(host.textContent).toContain('重新获取安装计划');
    expect(host.textContent).toContain('查看安装计划');
    expect(api.getLightsailOptionsApi).not.toHaveBeenCalled();
  });

  it('弹窗返回时可以更换账号区域和版本，切换项目后丢弃上一次查询', async () => {
    await openPlan();
    button('返回修改').click();
    await flush();
    await choose('安装区域', 'us-east-1');
    let resolve!: (value: unknown) => void;
    api.planInstallationApi.mockReturnValueOnce(new Promise((done) => { resolve = done; }));
    button('查看安装计划').click();
    await flush();
    expect(api.planInstallationApi).toHaveBeenLastCalledWith({ ...selection, region: 'us-east-1' });
    await choose('项目', 'other');
    resolve(create);
    await flush();
    expect(host.querySelector('section')).toBeNull();
    expect(api.getLightsailOptionsApi).not.toHaveBeenCalled();
    expect(api.createInstallationApi).not.toHaveBeenCalled();
  });

  it('重新进入页面恢复任务，安装失败提示核对计费，撤权后移除记录和入口', async () => {
    api.getInstallationsApi.mockResolvedValueOnce([{ ...installation, ...create, status: 'running' }])
      .mockResolvedValueOnce([{ ...installation, ...create, status: 'failed', message: '健康检查失败' }]);
    await mount();
    expect(host.querySelector('[role="status"]')?.textContent).toContain('进行中的安装 1');
    button('项目安装').click();
    await flush();
    expect(host.textContent).toContain('安装中');
    await flush(2000);
    expect(host.textContent).toContain('健康检查失败');
    expect(host.textContent).toContain('核实 AWS 实例及计费状态');
    permissions.value = ['release.storage.deploy', 'release.storage.read'];
    await flush(3000);
    expect(host.textContent).not.toContain('一键安装');
    expect(button('手动部署').getAttribute('aria-pressed')).toBe('true');
    expect(host.textContent).not.toContain('健康检查失败');
    expect(api.getInstallationsApi).toHaveBeenCalledTimes(2);
  });

  it('需要发行读取、部署和 AWS 管理权限，记录加载失败时关闭安装入口', async () => {
    permissions.value = ['release.storage.read', 'aws.accounts.manage'];
    await mount();
    expect(host.textContent).not.toContain('一键安装');
    expect(api.getInstallationsApi).not.toHaveBeenCalled();
    api.getInstallationsApi.mockRejectedValueOnce(new Error());
    permissions.value = [...permissions.value, 'release.storage.deploy'];
    await flush();
    button('项目安装').click();
    await flush();
    expect(button('一键安装').disabled).toBe(true);
    button('刷新安装记录').click();
    await flush();
    expect(button('一键安装').disabled).toBe(false);
  });
});
