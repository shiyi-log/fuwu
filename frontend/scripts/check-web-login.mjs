// 由 scripts/check_web_login.py 启动，使用全新浏览器上下文访问临时 Django 服务。
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { chromium } from 'playwright';

const { port, password, screenshots } = JSON.parse(readFileSync(0, 'utf8'));
const origin = `http://127.0.0.1:${port}`;
const browser = await chromium.launch({ channel: 'chrome' });
let step = '打开项目列表';
const responses = [];
let pageErrors = 0;
try {
  const page = await browser.newPage({
    locale: 'zh-CN',
    viewport: { width: 1440, height: 900 },
  });
  page.setDefaultTimeout(30_000);
  page.on('pageerror', (error) => {
    pageErrors++;
    console.log('页面异常', step, error.name);
  });
  page.on('requestfailed', (req) => {
    if (req.url().startsWith(origin) && ['script', 'stylesheet'].includes(req.resourceType())) {
      console.log('静态资源请求失败', step, req.resourceType(), req.failure()?.errorText);
    }
  });
  await page.route('**/*', (route) =>
    new URL(route.request().url()).origin === origin ? route.continue() : route.abort(),
  );
  page.on('response', (response) => {
    const { pathname } = new URL(response.url());
    if (pathname.startsWith('/api/')) responses.push([pathname, response.status()]);
  });
  const statuses = (path) => responses.filter(([url]) => url === path).map(([, status]) => status);
  const username = page.locator('input[autocomplete="username"]');
  const secret = page.locator('input[autocomplete="current-password"]');
  const submit = page.locator('button[aria-label="login"]');
  const avatar = page.getByAltText('验收用户').first();
  const logout = page.getByRole('menuitem', { name: /退出登录/ });
  const progress = page.locator('#nprogress');
  async function capture(name) {
    if (screenshots) {
      await progress.waitFor({ state: 'detached' });
      await page.screenshot({ path: join(screenshots, name) });
    }
  }
  async function checkProjects(phase) {
    step = phase + '跳转到项目列表';
    await page.waitForURL(`${origin}/#/projects`);
    step = phase + '显示项目列表';
    await page.getByText('项目列表', { exact: true }).first().waitFor();
    step = phase + '读取项目数据';
    await page.getByRole('row').filter({ hasText: '网页验收项目' }).waitFor();
    assert.equal(await page.getByText('范围外项目').count(), 0);
    assert.equal(await page.getByText('注册项目').count(), 0);
    step = phase + '显示用户头像';
    await avatar.waitFor();
    await progress.waitFor({ state: 'detached' });
  }

  await page.goto(`${origin}/#/projects`);
  await username.waitFor();
  await secret.waitFor();
  assert.match(new URL(page.url()).hash, /^#\/auth\/login(?:\?|$)/);
  assert.equal(await secret.inputValue(), '');
  await capture('01-login.png');
  console.log('PASS 未登录访问项目列表，显示登录表单');

  step = '校验错误提示';
  await username.fill('web-viewer');
  await secret.fill('invalid-test-input');
  await submit.click();
  await page.getByText('登录失败，请检查账号密码或服务连接。', { exact: true }).waitFor();
  assert.deepEqual(statuses('/api/auth/login'), [401]);
  assert.deepEqual(statuses('/api/projects'), []);
  console.log('PASS 无效输入返回 401，停留在登录页');

  step = '提交登录表单';
  await secret.fill(password);
  await submit.click();
  await checkProjects('登录后');
  assert.deepEqual(statuses('/api/auth/login'), [401, 200]);
  assert.deepEqual(statuses('/api/user/info'), []);
  assert.deepEqual(statuses('/api/auth/codes'), []);
  assert.ok(statuses('/api/projects').includes(200));
  console.log('PASS 登录成功并显示授权项目，未重复获取用户或权限');

  step = '刷新并确认账号';
  await page.reload();
  await checkProjects('刷新后');
  assert.deepEqual(statuses('/api/user/info'), [200]);
  assert.deepEqual(statuses('/api/auth/codes'), []);
  step = '打开用户菜单';
  await avatar.click();
  await page.getByText('web-viewer', { exact: true }).waitFor();
  // 等待弹出菜单完成动画，不在截图时强制结束过渡。
  await logout.click({ trial: true });
  step = '保存项目页截图';
  await capture('02-projects.png');
  console.log('PASS 刷新后仍显示正确身份和项目范围');

  step = '打开退出对话框';
  await logout.click();
  step = '确认退出';
  await page.getByText('是否退出登录？').waitFor();
  await page.getByRole('dialog').getByRole('button', { name: /确\s*认/ }).click();
  step = '等待退出完成';
  await username.waitFor();
  assert.deepEqual(statuses('/api/auth/logout'), [200]);
  await page.goto(`${origin}/#/projects`);
  await page.waitForURL(/#\/auth\/login(?:\?|$)/);
  await username.waitFor();
  assert.equal(await secret.inputValue(), '');
  await capture('03-logout.png');
  assert.deepEqual(statuses('/api/auth/login'), [401, 200]);
  assert.equal(pageErrors, 0);
  console.log('PASS 退出后再次访问项目列表回到登录页，无页面异常');
} catch (error) {
  // 不回显可能包含填表值的 Playwright 调用日志。
  console.error('FAIL', step, error.name, { responses, pageErrors });
  process.exitCode = 1;
} finally {
  await browser.close();
}
