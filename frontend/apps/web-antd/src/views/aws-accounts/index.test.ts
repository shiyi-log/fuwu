// @vitest-environment happy-dom
import type { App } from 'vue';

import { createApp, nextTick, shallowRef } from 'vue';

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import AwsAccounts from './index.vue';

const api = vi.hoisted(() => ({
  getAwsAccountsApi: vi.fn(),
  verifyAwsAccountApi: vi.fn(),
  saveAwsAccountApi: vi.fn(),
  removeAwsAccountApi: vi.fn(),
  getLightsailInstancesApi: vi.fn(),
  getLightsailOptionsApi: vi.fn(),
  createLightsailServerApi: vi.fn(),
  listProjectsApi: vi.fn(),
  getDeploymentProfilesApi: vi.fn(),
  importLightsailTargetApi: vi.fn(),
}));
const router = vi.hoisted(() => ({ push: vi.fn() }));
const allowed = shallowRef(true);
const canRead = shallowRef(true);
const canDeploy = shallowRef(true);
vi.mock('#/api', () => api);
vi.mock('vue-router', () => ({ useRouter: () => router }));
vi.mock('@vben/stores', () => ({ useUserStore: () => ({ userInfo: { userId: 'abc' } }) }));
vi.mock('@vben/access', () => ({ useAccess: () => ({
  hasAccessByCodes: (codes: string[]) => codes.some((code) => ({
    'aws.accounts.manage': allowed.value,
    'release.storage.read': canRead.value,
    'release.storage.deploy': canDeploy.value,
  })[code]),
}) }));
vi.mock('@vben/common-ui', () => ({ Page: { template: '<main><slot /></main>' } }));
vi.mock('ant-design-vue', () => {
  const container = { template: '<div><slot /></div>' };
  const input = {
    props: ['value'],
    emits: ['update:value'],
    template: '<input :value="value" @input="$emit(\'update:value\', $event.target.value)" />',
  };
  return {
    Alert: { props: ['message'], template: '<div role="alert">{{ message }}</div>' },
    Button: {
      props: ['disabled', 'loading'],
      template: '<button :disabled="disabled || loading"><slot /></button>',
    },
    Card: container,
    Drawer: { template: '<aside><slot /></aside>' },
    Form: { ...container, Item: container },
    Input: { ...input, Password: input },
    Modal: {
      props: ['okText', 'cancelText', 'confirmLoading', 'okButtonProps'],
      emits: ['ok', 'cancel'],
      template: `<section><slot />
        <button @click="$emit('cancel')">{{ cancelText }}</button>
        <button :disabled="confirmLoading || okButtonProps?.disabled" @click="$emit('ok')">{{ okText }}</button>
      </section>`,
    },
    Select: {
      props: ['value', 'options'],
      emits: ['update:value'],
      template: `<select :value="value" @change="$emit('update:value', $event.target.value)">
        <option v-for="opt in options" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
      </select>`,
    },
    Spin: container,
    Table: {
      props: ['dataSource', 'columns'],
      template: `<div v-for="record of dataSource" :key="record.name">
        <slot v-for="column of columns" name="bodyCell" :record="record" :column="column" />
      </div>`,
    },
    Tag: container,
    message: { success: vi.fn() },
  };
});

const regions = ['us-east-1', 'ap-southeast-1'];
const first = {
  id: '1', accountId: '100000000001', name: '演示', region: regions[0],
  arn: 'arn:aws:iam::100000000001:user/demo', temporary: false,
  verifiedAt: '2026-12-14T04:15:06Z', updatedAt: '2026-12-14T04:15:06Z',
};
const second = { ...first, name: '备用', region: regions[1], accountId: '100000000002', id: '2' };
let app: App;
let host: HTMLDivElement;
async function flush() {
  await Promise.resolve();
  await nextTick();
}
async function mount(items = [first, second]) {
  api.getAwsAccountsApi.mockResolvedValue({ items, regions });
  host = document.createElement('div');
  app = createApp(AwsAccounts);
  app.mount(host);
  await flush();
}
function button(label: string) {
  const element = [...host.querySelectorAll('button')].find((b) => b.textContent === label);
  if (!element) throw new Error(`未找到按钮 ${label}`);
  return element;
}
async function click(label: string) {
  button(label).click();
  await flush();
}
function field(label: string) {
  return host.querySelector<HTMLInputElement>(`[aria-label="${label}"]`)!;
}
async function fill(label: string, value: string) {
  const input = field(label);
  input.value = value;
  input.dispatchEvent(new Event(input.tagName === 'SELECT' ? 'change' : 'input'));
  await flush();
}

beforeEach(() => {
  allowed.value = true;
  canRead.value = true;
  canDeploy.value = true;
  vi.resetAllMocks();
});
afterEach(() => app.unmount());

describe('AWS 账号管理', () => {
  it('将身份、实例前置条件和计费边界分开呈现', async () => {
    await mount([]);
    expect(host.textContent).toContain('身份与区域');
    expect(host.querySelector('[title="已登记的 AWS 身份"]')).not.toBeNull();
    expect(host.textContent).toContain('计费边界');
    expect(host.textContent).toContain('三项权限');
    expect(host.textContent).toContain('还没有添加 AWS 账号');
    expect(api.getLightsailInstancesApi).not.toHaveBeenCalled();
    expect(api.createLightsailServerApi).not.toHaveBeenCalled();
  });

  it('没有全局权限时不请求数据，撤销权限后清空界面', async () => {
    allowed.value = false;
    await mount();
    expect(api.getAwsAccountsApi).not.toHaveBeenCalled();
    allowed.value = true;
    await flush();
    expect(host.textContent).toContain(first.arn);
    await click('编辑');
    allowed.value = false;
    await flush();
    expect(host.textContent).not.toContain(first.arn);
    expect(field('Secret Access Key')).toBeNull();
  });

  it('添加临时身份，拒绝不完整密钥，成功后不回显或复用凭据', async () => {
    await mount([]);
    expect(host.textContent).toContain('还没有添加 AWS 账号');
    await click('添加 AWS 账号');
    await fill('账号名称', '演示');
    await fill('Access Key ID', 'A'.repeat(20));
    await click('验证并保存');
    expect(api.saveAwsAccountApi).not.toHaveBeenCalled();
    await fill('Secret Access Key', 's'.repeat(40));
    await fill('Session Token', 'temporary-test');
    api.saveAwsAccountApi.mockResolvedValue({ ...first, temporary: true });
    await click('验证并保存');
    expect(api.saveAwsAccountApi).toHaveBeenCalledExactlyOnceWith(
      { name: '演示', region: regions[0] },
      { accessKeyId: 'A'.repeat(20), secretAccessKey: 's'.repeat(40), sessionToken: 'temporary-test' },
      undefined,
    );
    expect(host.textContent).toContain('临时凭据');
    await click('编辑');
    expect(field('Access Key ID').value).toBe('');
    expect(field('Secret Access Key').value).toBe('');
    expect(field('Session Token').value).toBe('');
    await fill('默认区域', regions[1]!);
    api.saveAwsAccountApi.mockResolvedValue({ ...first, region: regions[1] });
    await click('验证并保存');
    expect(api.saveAwsAccountApi).toHaveBeenLastCalledWith(
      { name: '演示', region: regions[1] }, undefined, first.id,
    );
  });

  it('验证失败保留原身份，编辑取消后清空输入，提交时不重复发送', async () => {
    await mount();
    api.verifyAwsAccountApi.mockRejectedValue({ serverCode: 'aws_credentials_expired' });
    await click('验证身份');
    expect(host.textContent).toContain('已过期');
    expect(host.textContent).toContain('上次验证通过');
    expect(host.textContent).not.toContain('已验证');
    expect(host.textContent).toContain(first.arn);
    await click('编辑');
    await fill('Session Token', 'cancelled-test');
    await click('取消');
    await click('编辑');
    expect(field('Session Token').value).toBe('');
    api.saveAwsAccountApi.mockReturnValue(new Promise(() => {}));
    button('验证并保存').click();
    button('验证并保存').click();
    await flush();
    expect(api.saveAwsAccountApi).toHaveBeenCalledTimes(1);
  });

  it('移除必须确认，且只移除所选账号', async () => {
    await mount();
    await click('移除');
    await click('取消');
    expect(api.removeAwsAccountApi).not.toHaveBeenCalled();
    await click('移除');
    api.removeAwsAccountApi.mockResolvedValue({ deleted: true });
    await click('确认移除');
    expect(api.removeAwsAccountApi).toHaveBeenCalledExactlyOnceWith(first.id);
    expect(host.textContent).not.toContain(first.name);
    expect(host.textContent).toContain(second.name);
  });

  it('只在主动查看时查询实例，切换区域和账号忽略迟到结果', async () => {
    await mount();
    expect(api.getLightsailInstancesApi).not.toHaveBeenCalled();
    let resolve!: (items: unknown[]) => void;
    api.getLightsailInstancesApi.mockReturnValueOnce(new Promise((r) => { resolve = r; }))
      .mockResolvedValueOnce([{ name: 'web-02', state: 'running', loginReady: true }])
      .mockRejectedValueOnce({ serverCode: 'aws_access_denied' })
      .mockResolvedValueOnce([]);
    await click('查看 Lightsail 实例');
    expect(api.getLightsailInstancesApi).toHaveBeenCalledWith(first.id, regions[0]);
    await fill('区域', regions[1]!);
    resolve([{ name: 'web-01' }]);
    await flush();
    expect(host.textContent).toContain('web-02');
    expect(host.textContent).not.toContain('web-01');
    await fill('AWS 账号', second.id);
    expect(api.getLightsailInstancesApi).toHaveBeenLastCalledWith(second.id, second.region);
    expect(host.textContent).not.toContain('web-02');
    expect(host.textContent).toContain('AWS 拒绝');
    await click('刷新实例');
    expect(host.textContent).toContain('该区域暂无 Lightsail 实例');
  });
});

const instance = {
  name: 'web-01', state: 'running', publicIpAddress: '52.10.1.2', blueprintName: 'Ubuntu',
  instanceRef: 'a'.repeat(64), loginReady: true,
};
const project = { id: 'web', name: '网站', active: true };
const profile = { id: 'prod', name: '主机组' };
const result = {
  created: true,
  target: { id: 'target', name: '目标', project: 'web', channel: 'stable', source: 'lightsail' },
};
async function openInstances(items: unknown[] = [instance]) {
  api.getLightsailInstancesApi.mockResolvedValue(items);
  api.listProjectsApi.mockResolvedValue([project]);
  api.getDeploymentProfilesApi.mockResolvedValue([profile]);
  await mount();
  await click('查看 Lightsail 实例');
}

describe('从 Lightsail 导入部署目标', () => {
  it('同时具备三项权限才显示操作，仅接受有公网 IPv4 和完整标识的运行中 Linux 实例', async () => {
    canDeploy.value = false;
    await openInstances([
      instance,
      { ...instance, name: 'web-02', state: 'stopped' },
      { ...instance, name: 'web-03', blueprintName: 'Windows Server' },
      { ...instance, name: 'web-04', publicIpAddress: '' },
      { ...instance, name: 'web-05', instanceRef: 'invalid' },
    ]);
    expect(host.textContent).toContain('当前仅可查看 AWS 云实例');
    expect(host.textContent).not.toContain('导入部署目标');
    expect(host.textContent).not.toContain('创建服务器');
    canRead.value = false;
    canDeploy.value = true;
    await flush();
    expect(host.textContent).not.toContain('导入部署目标');
    expect(host.textContent).not.toContain('创建服务器');
    canRead.value = true;
    await flush();
    expect(host.textContent?.match(/导入部署目标/g)).toHaveLength(1);
    for (const text of ['实例未运行', '仅支持 Linux', '缺少公网 IPv4', '实例信息无效']) {
      expect(host.textContent).toContain(text);
    }
    expect(api.listProjectsApi).not.toHaveBeenCalled();
  });

  it('默认筛选可登录服务器，未就绪的托管实例不可导入，普通实例可选择配置', async () => {
    await openInstances([
      { ...instance, loginReady: false },
      { ...instance, name: 'managed', managed: true, loginReady: false },
    ]);
    expect(host.textContent).toContain('暂无可登录服务器');
    await click('全部云实例');
    expect(host.textContent).toContain('SSH 尚未就绪');
    expect(host.textContent?.match(/导入部署目标/g)).toHaveLength(1);
    await click('导入部署目标');
    expect(api.listProjectsApi).toHaveBeenCalledOnce();
    await click('取消');
    await click('可登录服务器');
    expect(host.textContent).not.toContain('导入部署目标');
  });

  it('托管实例绑定原项目、渠道和专属 SSH 凭证，不读取普通配置', async () => {
    await openInstances([{ ...instance, managed: true, project: 'web', channel: 'beta' }]);
    await click('导入部署目标');
    expect(host.textContent).toContain('项目 web · 发行渠道 beta');
    expect(host.querySelector('section select')).toBeNull();
    expect(api.listProjectsApi).not.toHaveBeenCalled();
    expect(api.getDeploymentProfilesApi).not.toHaveBeenCalled();
    api.importLightsailTargetApi.mockResolvedValue({ ...result, target: { ...result.target, channel: 'beta' } });
    await click('导入并选择版本');
    expect(api.importLightsailTargetApi).toHaveBeenCalledExactlyOnceWith({
      accountKey: first.id, region: first.region, project: 'web', channel: 'beta',
      profileId: 'managed', instanceRef: instance.instanceRef,
    });
    expect(router.push).toHaveBeenCalledExactlyOnceWith({
      name: 'Deployments', query: { project: 'web', channel: 'beta', targetId: result.target.id },
    });
  });

  it.each([true, false])('使用当前账号和区域导入，成功后只跳转选择版本，created=%s', async (created) => {
    await openInstances();
    await fill('AWS 账号', second.id);
    await fill('区域', regions[0]!);
    api.listProjectsApi.mockResolvedValue([
      project, { id: 'off', name: '已停用', active: false }, { id: 'test', name: '测试', active: true },
    ]);
    api.getDeploymentProfilesApi.mockResolvedValue([profile, { id: 'qa', name: '测试 SSH' }]);
    await click('导入部署目标');
    const modal = host.querySelector('section')!;
    for (const text of [second.name, second.accountId, regions[0], instance.name, instance.publicIpAddress]) {
      expect(modal.textContent).toContain(text);
    }
    expect(modal.textContent).not.toContain('已停用');
    expect(api.getDeploymentProfilesApi).not.toHaveBeenCalled();
    await fill('项目', project.id);
    expect(api.getDeploymentProfilesApi).toHaveBeenCalledWith(project.id, 'stable');
    await fill('发行渠道', 'beta');
    expect(api.getDeploymentProfilesApi).toHaveBeenLastCalledWith(project.id, 'beta');
    expect(button('导入并选择版本').disabled).toBe(true);
    await fill('SSH 配置', 'qa');
    api.importLightsailTargetApi.mockResolvedValue({ created, target: { ...result.target, channel: 'beta' } });
    button('导入并选择版本').click();
    button('导入并选择版本').click();
    await flush();
    expect(api.importLightsailTargetApi).toHaveBeenCalledExactlyOnceWith({
      accountKey: second.id, region: regions[0], project: project.id, channel: 'beta',
      profileId: 'qa', instanceRef: instance.instanceRef,
    });
    expect(router.push).toHaveBeenCalledExactlyOnceWith({
      name: 'Deployments', query: { project: project.id, channel: 'beta', targetId: result.target.id },
    });
    expect(host.querySelector('aside,section')).toBeNull();
  });

  it('渠道变更后忽略过期配置，空配置提供文档和刷新入口，失败保留原选择', async () => {
    await openInstances();
    let resolve!: (items: unknown[]) => void;
    api.getDeploymentProfilesApi.mockReturnValueOnce(new Promise((r) => { resolve = r; }))
      .mockResolvedValueOnce([]);
    await click('导入部署目标');
    await fill('发行渠道', 'beta');
    resolve([profile]);
    await flush();
    expect(host.textContent).toContain('没有可用的 SSH 配置');
    expect(host.querySelector('a')?.href).toContain('docs/SSH_DEPLOYMENT.md');
    expect(button('导入并选择版本').disabled).toBe(true);
    await click('刷新配置');
    api.importLightsailTargetApi.mockRejectedValue({ serverCode: 'lightsail_instance_changed' });
    await click('导入并选择版本');
    expect(host.textContent).toContain('实例状态或地址已变更');
    expect(field('SSH 配置').value).toBe(profile.id);
    expect(router.push).not.toHaveBeenCalled();
  });

  it('无启用项目时不能导入，刷新后可选项目，切换区域清空弹窗', async () => {
    await openInstances();
    api.listProjectsApi.mockResolvedValueOnce([]);
    await click('导入部署目标');
    expect(host.textContent).toContain('没有可部署的启用项目');
    expect(api.getDeploymentProfilesApi).not.toHaveBeenCalled();
    expect(button('导入并选择版本').disabled).toBe(true);
    await click('刷新项目');
    expect(api.getDeploymentProfilesApi).toHaveBeenCalledWith(project.id, 'stable');
    await fill('区域', regions[1]!);
    expect(host.querySelector('section')).toBeNull();
    expect(api.importLightsailTargetApi).not.toHaveBeenCalled();
  });

  it('导入提交后撤销权限，移除弹窗且迟到响应不触发跳转', async () => {
    await openInstances();
    let resolve!: (value: unknown) => void;
    api.importLightsailTargetApi.mockReturnValue(new Promise((r) => { resolve = r; }));
    await click('导入部署目标');
    await flush();
    await click('导入并选择版本');
    expect(api.importLightsailTargetApi).toHaveBeenCalledOnce();
    canDeploy.value = false;
    await flush();
    resolve(result);
    await flush();
    expect(host.querySelector('section')).toBeNull();
    expect(router.push).not.toHaveBeenCalled();
  });
});

const serverOptions = {
  zones: ['us-east-1a'], blueprints: [{ id: 'ubuntu_24_04', name: 'Ubuntu 24.04' }],
  bundles: [{ id: 'nano', name: 'Nano', price: 5 }],
};

describe('创建 Lightsail 服务器', () => {
  it('默认选中双栈 2 核 4 GB 并展示实时价格，允许手工改选', async () => {
    await openInstances();
    api.getLightsailOptionsApi.mockResolvedValue({
      ...serverOptions,
      bundles: [...serverOptions.bundles, {
        id: 'medium_3_0', name: 'Medium', price: 24, cpuCount: 2, ramSizeInGb: 4, isDefault: true,
      }],
    });
    await click('创建服务器');
    await flush();
    await fill('服务器名称', 'new-host');
    expect(field('套餐').value).toBe('medium_3_0');
    await click('核对配置');
    expect(host.textContent).toContain('2 核 4 GB · 24 美元/月');
    expect(api.createLightsailServerApi).not.toHaveBeenCalled();
    await click('返回修改');
    await fill('套餐', 'nano');
    await click('核对配置');
    expect(host.textContent).toContain('套餐月费 5 美元');
  });

  it('仅允许已授权启用项目，确认计费前不会提交，成功后刷新全部实例', async () => {
    await openInstances();
    api.getLightsailOptionsApi.mockResolvedValue(serverOptions);
    api.listProjectsApi.mockResolvedValue([project, { id: 'off', name: '已停用', active: false }]);
    await click('创建服务器');
    await flush();
    expect(api.getLightsailOptionsApi).toHaveBeenCalledExactlyOnceWith(first.id, first.region);
    expect(host.textContent).not.toContain('已停用');
    expect(host.textContent).toContain('未找到可用的通用双栈 2 核 4 GB');
    await fill('服务器名称', 'new-host');
    expect(button('核对配置').disabled).toBe(true);
    await fill('套餐', 'nano');
    await fill('服务器名称', 'bad-');
    expect(button('核对配置').disabled).toBe(true);
    await fill('服务器名称', 'web-prod');
    await fill('发行渠道', 'beta');
    await click('核对配置');
    expect(host.textContent).toContain('套餐月费 5 美元');
    expect(host.textContent).toContain('持续计费');
    expect(host.textContent).toContain('专属 SSH 凭证与制品接收器');
    await click('返回修改');
    expect(api.createLightsailServerApi).not.toHaveBeenCalled();
    await click('核对配置');
    api.createLightsailServerApi.mockResolvedValue({ name: 'web-prod', region: first.region, status: 'submitted' });
    api.getLightsailInstancesApi.mockResolvedValue([{ ...instance, name: 'web-prod', state: 'pending', loginReady: false }]);
    button('确认创建并计费').click();
    button('确认创建并计费').click();
    await flush();
    await flush();
    expect(api.createLightsailServerApi).toHaveBeenCalledExactlyOnceWith(first.id, {
      name: 'web-prod', region: first.region, project: project.id, channel: 'beta',
      zone: 'us-east-1a', blueprint: 'ubuntu_24_04', bundle: 'nano', price: 5,
      requestId: expect.stringMatching(/^[0-9a-f]{32}$/),
    });
    expect(host.querySelector('section')).toBeNull();
    expect(host.textContent).toContain('web-prod');
    expect(api.getLightsailInstancesApi).toHaveBeenCalledTimes(2);
    expect(api.importLightsailTargetApi).not.toHaveBeenCalled();
    expect(router.push).not.toHaveBeenCalled();
  });

  it('相同内容重试复用请求标识，套餐价格变更须重新确认', async () => {
    await openInstances();
    api.getLightsailOptionsApi.mockResolvedValue(serverOptions);
    api.createLightsailServerApi.mockRejectedValueOnce({ serverCode: 'lightsail_create_uncertain' })
      .mockRejectedValueOnce({ serverCode: 'lightsail_options_changed' });
    await click('创建服务器');
    await flush();
    await fill('服务器名称', 'web-prod');
    await fill('套餐', 'nano');
    await click('核对配置');
    await click('确认创建并计费');
    expect(host.textContent).toContain('避免重复计费');
    await click('核对配置');
    await click('确认创建并计费');
    expect(host.textContent).toContain('重新加载并核对套餐');
    expect(button('核对配置').disabled).toBe(true);
    const calls = api.createLightsailServerApi.mock.calls;
    expect(calls[1]).toEqual(calls[0]);
    api.getLightsailOptionsApi.mockResolvedValue({
      ...serverOptions, bundles: [{ id: 'nano', name: 'Nano', price: 6 }],
    });
    await click('重新加载');
    await flush();
    await fill('套餐', 'nano');
    await click('核对配置');
    expect(host.textContent).toContain('套餐月费 6 美元');
    await click('确认创建并计费');
    expect(calls[2]?.[1].price).toBe(6);
    expect(calls[2]?.[1].requestId).not.toBe(calls[1]?.[1].requestId);
  });
});
