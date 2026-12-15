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
}));
const allowed = shallowRef(true);
vi.mock('#/api', () => api);
vi.mock('@vben/stores', () => ({ useUserStore: () => ({ userInfo: { userId: 'abc' } }) }));
vi.mock('@vben/access', () => ({ useAccess: () => ({
  hasAccessByCodes: (codes: string[]) => allowed.value && codes.includes('aws.accounts.manage'),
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
      props: ['okText', 'cancelText', 'confirmLoading'],
      emits: ['ok', 'cancel'],
      template: `<section><slot />
        <button @click="$emit('cancel')">{{ cancelText }}</button>
        <button :disabled="confirmLoading" @click="$emit('ok')">{{ okText }}</button>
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
  vi.resetAllMocks();
});
afterEach(() => app.unmount());

describe('AWS 账号管理', () => {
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
      .mockResolvedValueOnce([{ name: 'web-02', state: 'running' }])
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
