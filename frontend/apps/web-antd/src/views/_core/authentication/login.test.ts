import { createApp, nextTick } from 'vue';

import { expect, it, vi } from 'vitest';

import Login from './login.vue';

const authLogin = vi.hoisted(() => vi.fn());
vi.mock('#/store', () => ({
  useAuthStore: () => ({ authLogin, loginLoading: false }),
}));
vi.mock('@vben/locales', () => ({ $t: (key: string) => key }));
vi.mock('vue-router', () => ({ useRouter: () => ({ push: vi.fn() }) }));

it('登录表单可渲染并校验账号密码，输入有效内容才提交', async () => {
  const host = document.createElement('div');
  document.body.append(host);
  const app = createApp(Login);
  try {
    app.mount(host);
    await nextTick();
    const username = host.querySelector<HTMLInputElement>(
      'input[autocomplete="username"]',
    )!;
    const password = host.querySelector<HTMLInputElement>(
      'input[autocomplete="current-password"]',
    )!;
    const submit = host.querySelector<HTMLButtonElement>(
      'button[aria-label="login"]',
    )!;
    expect(username).toBeTruthy();
    expect(password).toBeTruthy();

    submit.click();
    await vi.waitFor(() => {
      expect(host.textContent).toContain('请输入邮箱或用户名');
      expect(host.textContent).toContain('请输入密码');
    });
    expect(authLogin).not.toHaveBeenCalled();

    username.value = 'user@example.com';
    password.value = 'test-password';
    for (const input of [username, password]) {
      input.dispatchEvent(new Event('input', { bubbles: true }));
    }
    await nextTick();
    submit.click();
    await vi.waitFor(() => {
      expect(authLogin).toHaveBeenCalledWith({
        password: 'test-password',
        username: 'user@example.com',
      });
    });
  } finally {
    app.unmount();
    host.remove();
  }
});
