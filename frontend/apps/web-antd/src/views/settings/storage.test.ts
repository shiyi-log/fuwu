// @vitest-environment happy-dom
import type { App } from 'vue';

import { createApp, nextTick } from 'vue';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { sanitizeRequestError } from '#/api/request-errors';

import SettingsPage from './index.vue';

const user = { userInfo: { roles: ['superadmin'] } };
vi.mock('@vben/stores', () => ({ useUserStore: () => user }));
const api = vi.hoisted(() => ({
  getGithubAuthorizationApi: vi.fn(),
  getSystemSettingsApi: vi.fn(),
  updateObjectStorageSettingsApi: vi.fn(),
}));
vi.mock('#/api', () => api);
vi.mock('vue-router', () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock('@vben/access', () => ({ useAccess: () => ({ hasAccessByCodes: (codes: string[]) => codes.includes('settings.manage') }) }));
vi.mock('@vben/common-ui', () => ({ Page: { template: '<main><slot /></main>' } }));
vi.mock('ant-design-vue', () => {
  const container = { template: '<div><slot /></div>' };
  const input = {
    props: ['value'],
    emits: ['update:value'],
    template: '<input :value="value" @input="$emit(\'update:value\', $event.target.value)" />',
  };
  return {
    Alert: { props: ['message', 'type'], template: '<div role="alert" :data-type="type">{{ message }}</div>' },
    Button: { props: ['disabled', 'loading'], template: '<button :disabled="disabled || loading"><slot /></button>' },
    Card: container,
    Descriptions: { ...container, Item: container },
    Form: { ...container, Item: { props: ['label'], template: '<label :aria-label="label"><slot /></label>' } },
    Input: { ...input, Password: input },
    InputNumber: input,
    Select: container,
    Space: container,
    Spin: container,
    Tag: container,
    message: { success: vi.fn() },
  };
});

const target = {
  bucket: 'example',
  region: 'ap-southeast-1',
  endpoint: 'https://s3.ap-southeast-1.amazonaws.com',
  prefix: 'releases',
};
const endpointLabel = 'S3 兼容 Endpoint';
const destinationFields = ['Bucket', '区域', endpointLabel, '对象前缀'];
const credentialFields = ['Access Key ID', 'Secret Access Key', 'Session Token（可选）'];
let app: App;
let host: HTMLDivElement;

async function flush() {
  await new Promise((resolve) => setTimeout(resolve, 0));
  await nextTick();
}
async function mount(provider = 'S3ObjectStore', destinationLocked?: boolean) {
  api.getSystemSettingsApi.mockResolvedValue({
    readOnly: { provider },
    storage: { ...target, bucket: provider === 'MemoryObjectStore' ? '' : target.bucket, destinationLocked },
  });
  host = document.createElement('div');
  app = createApp(SettingsPage);
  app.mount(host);
  await flush();
  await switchSection('对象存储');
}
async function switchSection(section: string) {
  const button = [...host.querySelectorAll('button')].find((item) => item.textContent === section)!;
  button.click();
  await nextTick();
  expect(button.getAttribute('aria-pressed')).toBe('true');
}
function field(label: string) {
  return host.querySelector<HTMLInputElement>(`label[aria-label="${label}"] input`)!;
}
async function fill(label: string, value: string) {
  const input = field(label);
  input.value = value;
  input.dispatchEvent(new Event('input'));
  await nextTick();
}
function saveButton() {
  return [...host.querySelectorAll('button')].find((button) => button.textContent === '保存对象存储设置')!;
}

beforeEach(() => {
  vi.resetAllMocks();
  user.userInfo.roles = ['superadmin'];
  api.getGithubAuthorizationApi.mockResolvedValue({ authorized: false });
  api.updateObjectStorageSettingsApi.mockResolvedValue({ ...target, credentialsConfigured: true });
});
afterEach(() => app.unmount());

describe('系统设置中的对象存储', () => {
  it('仅有设置管理权限的普通管理员可读目标和凭据状态，无编辑控件', async () => {
    user.userInfo.roles = ['viewer'];
    await mount('S3ObjectStore', false);
    expect(host.textContent).toContain('对象存储修改还需要超级管理员权限');
    expect(host.textContent).toContain(target.endpoint);
    for (const label of [...destinationFields, ...credentialFields]) expect(field(label)).toBeNull();
    expect(saveButton()).toBeUndefined();
    expect(api.updateObjectStorageSettingsApi).not.toHaveBeenCalled();
  });

  it('兼容超级管理员别名，离开存储面板后清空未提交的凭据', async () => {
    user.userInfo.roles = ['super'];
    await mount('S3ObjectStore', false);
    for (const label of credentialFields) await fill(label, 'offline-sample');
    await switchSection('通用配置');
    await switchSection('对象存储');
    for (const label of credentialFields) expect(field(label).value).toBe('');
    expect(api.updateObjectStorageSettingsApi).not.toHaveBeenCalled();
  });

  it('GitHub 授权状态读取失败时仍可轮换已锁定 S3 目标的凭据', async () => {
    api.getGithubAuthorizationApi.mockRejectedValueOnce({ status: 503 });
    await mount('S3ObjectStore', true);
    await switchSection('GitHub 授权');
    expect(host.textContent).toContain('GitHub 授权状态读取失败');
    expect(host.textContent).not.toContain('Token 未配置');
    await switchSection('对象存储');
    expect(field('Bucket').disabled).toBe(true);
    expect(field('Secret Access Key').disabled).toBe(false);
    await fill('Access Key ID', 'test-access');
    await fill('Secret Access Key', 'test-secret');
    saveButton().click();
    await flush();
    expect(api.updateObjectStorageSettingsApi).toHaveBeenCalledOnce();
  });

  it('内存存储已有发行时提示迁移校验，禁止切换目标及输入凭据', async () => {
    await mount('MemoryObjectStore', true);
    expect(host.textContent).toContain('请先迁移并校验');
    for (const label of [...destinationFields, ...credentialFields]) expect(field(label).disabled).toBe(true);
    expect(saveButton().disabled).toBe(true);
    saveButton().click();
    expect(api.updateObjectStorageSettingsApi).not.toHaveBeenCalled();
  });

  it('已有 S3 发行时保持目标原值，允许轮换凭据并防止连续提交', async () => {
    await mount('S3ObjectStore', true);
    for (const label of destinationFields) expect(field(label).disabled).toBe(true);
    for (const label of credentialFields) expect(field(label).disabled).toBe(false);
    await fill('Access Key ID', 'test-access');
    await fill('Secret Access Key', 'test-secret');
    saveButton().click();
    saveButton().click();
    await flush();
    expect(api.updateObjectStorageSettingsApi).toHaveBeenCalledOnce();
    expect(api.updateObjectStorageSettingsApi).toHaveBeenCalledWith({
      ...target, accessKeyId: 'test-access', secretAccessKey: 'test-secret', sessionToken: '',
    });
    expect(field('Secret Access Key').value).toBe('');
    expect(field(endpointLabel).value).toBe(target.endpoint);
    expect(field('Bucket').disabled).toBe(true);
  });

  it('未锁定时默认地址随区域变化，阻止误填桶域名并引导清空', async () => {
    await mount('MemoryObjectStore', false);
    await fill('Bucket', 'example');
    await fill('区域', 'eu-west-1');
    expect(field(endpointLabel).value).toBe('');
    for (const scheme of ['', 'https://']) {
      await fill(endpointLabel, `${scheme}example.s3.eu-west-1.amazonaws.com`);
      expect(host.textContent).toContain('请清空 Endpoint');
      expect(saveButton().disabled).toBe(true);
      saveButton().click();
    }
    expect(api.updateObjectStorageSettingsApi).not.toHaveBeenCalled();
    await fill(endpointLabel, '');
    saveButton().click();
    await flush();
    expect(api.updateObjectStorageSettingsApi).toHaveBeenCalledWith(expect.objectContaining({ region: 'eu-west-1', endpoint: '' }));
  });

  it.each(['cn-', 'cn-north-1', 'cn-northwest-1', ' CN-FUTURE-1 '])('输入 %s 后可以直接改回其他区域并保存', async (region) => {
    await mount('MemoryObjectStore', false);
    await fill('Bucket', 'example');
    await fill('区域', region);
    expect([...host.querySelectorAll('[role="alert"]')].filter((item) => item.textContent?.includes('暂不支持 AWS 中国区对象存储'))).toHaveLength(1);
    expect(host.textContent).toContain('暂不支持 AWS 中国区对象存储');
    expect(field('区域').disabled).toBe(false);
    expect(field(endpointLabel).disabled).toBe(false);
    expect(field('Secret Access Key').disabled).toBe(true);
    expect(saveButton().disabled).toBe(true);
    saveButton().click();
    expect(api.updateObjectStorageSettingsApi).not.toHaveBeenCalled();
    await fill('区域', 'ap-southeast-1');
    expect(field('Secret Access Key').disabled).toBe(false);
    expect(saveButton().disabled).toBe(false);
    saveButton().click();
    await flush();
    expect(api.updateObjectStorageSettingsApi).toHaveBeenCalledWith(expect.objectContaining({ bucket: 'example', region: 'ap-southeast-1' }));
  });

  it('普通区域也拒绝中国区 Endpoint，纠正地址后恢复保存', async () => {
    await mount();
    for (const endpoint of [
      'https://amazonaws.com.cn',
      ' https://S3.CN-NORTH-1.AMAZONAWS.COM.CN.:443/tenant ',
      'https://s3.cn-north-1.amazonwebservices.com.cn',
      'https://s3.cn-north-1.amazonaws.com',
      'https://example.s3.dualstack.cn-northwest-1.amazonaws.com',
      's3-cn-north-1.amazonaws.com',
      'https://s3.cn-future-1.api.aws',
    ]) {
      await fill(endpointLabel, endpoint);
      expect([...host.querySelectorAll('[role="alert"]')].filter((item) => item.textContent?.includes('暂不支持 AWS 中国区对象存储'))).toHaveLength(1);
      expect(host.textContent).toContain('暂不支持 AWS 中国区对象存储');
      expect(field(endpointLabel).disabled).toBe(false);
      expect(saveButton().disabled).toBe(true);
      saveButton().click();
    }
    expect(api.updateObjectStorageSettingsApi).not.toHaveBeenCalled();
    await fill(endpointLabel, '');
    expect(host.textContent).not.toContain('暂不支持 AWS 中国区对象存储');
    expect(saveButton().disabled).toBe(false);
    saveButton().click();
    await flush();
    expect(api.updateObjectStorageSettingsApi).toHaveBeenCalledOnce();
  });

  it.each([
    'https://objects.example.invalid/tenant',
    'https://objects.example.invalid/s3.cn-north-1.amazonaws.com.cn',
    'https://cn-logs.s3.us-east-1.amazonaws.com',
  ])('旧响应下不误拦截普通地址 %s，交由服务端校验', async (endpoint) => {
    await mount();
    await fill(endpointLabel, endpoint);
    saveButton().click();
    await flush();
    expect(api.updateObjectStorageSettingsApi).toHaveBeenCalledWith(expect.objectContaining({ endpoint }));
  });

  it.each([
    [422, 'invalid_storage_settings', '请核对 Bucket'],
    [409, 'storage_destination_locked', '存储目标已锁定'],
    [409, 'release_mutation_in_progress', '发行操作正在进行'],
    [503, 'credential_storage_unavailable', '无法读写凭据文件'],
    [503, 'credentials_unavailable', '存储凭据不可用'],
    [500, 'unknown', '保存失败'],
  ] as const)('保存失败 %i %s 仅显示一条固定提示并清空凭据', async (status, code, text) => {
    await mount();
    api.updateObjectStorageSettingsApi.mockRejectedValue(sanitizeRequestError({
      response: { status, data: { code, message: 'sensitive-response' } },
    }));
    await fill('Access Key ID', 'test-access');
    await fill('Secret Access Key', 'test-secret');
    saveButton().click();
    await flush();
    const alerts = host.querySelectorAll('[role="alert"][data-type="error"]');
    expect(alerts).toHaveLength(1);
    expect(alerts[0]?.textContent).toContain(text);
    expect(host.textContent).not.toContain('sensitive-response');
    for (const label of credentialFields) expect(field(label).value).toBe('');
  });
});
