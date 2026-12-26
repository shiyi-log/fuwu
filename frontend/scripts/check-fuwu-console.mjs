import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { chromium } from 'playwright';

import { startPreview } from './fuwu-preview.mjs';

const scriptsDirectory = path.dirname(fileURLToPath(import.meta.url));
const defaultDist = path.resolve(scriptsDirectory, '../apps/web-antd/dist');
const distArgument = process.argv.indexOf('--dist');
const dist = distArgument >= 0 ? process.argv[distArgument + 1] : undefined;
if (!dist) throw new Error('请显式指定隔离构建的 dist 目录，例如 --dist /tmp/fuwu-offline/.../dist');
if (path.resolve(dist) === defaultDist) throw new Error('浏览器回归必须使用隔离构建，不能使用工作区 dist');

const screenshots = process.env.FUWU_SCREENSHOTS || path.resolve('/tmp/fuwu-console-screenshots');
fs.mkdirSync(screenshots, { recursive: true });

function findBrowserExecutable() {
  const candidates = [process.env.PLAYWRIGHT_EXECUTABLE_PATH, '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'];
  const cache = path.join(os.homedir(), 'Library/Caches/ms-playwright');
  if (fs.existsSync(cache)) {
    for (const entry of fs.readdirSync(cache).filter((item) => item.startsWith('chromium-')).sort().reverse()) {
      candidates.push(path.join(cache, entry, 'chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing'));
    }
  }
  return candidates.find((candidate) => candidate && fs.existsSync(candidate));
}

const executablePath = findBrowserExecutable();
if (!executablePath) throw new Error('未找到本地 Chromium，请设置 PLAYWRIGHT_EXECUTABLE_PATH');

const failures = [];
const contrastObservations = [];
const preview = await startPreview(dist);
const browser = await chromium.launch({ headless: true, executablePath });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, serviceWorkers: 'block' });
await context.route('**/*', (route) => {
  const url = new URL(route.request().url());
  if (url.origin === preview.origin) return route.continue();
  return route.abort();
});
const page = await context.newPage();
page.setDefaultTimeout(8000);
page.on('pageerror', (error) => failures.push(`pageerror: ${error.message}`));
page.on('requestfailed', (request) => failures.push(`requestfailed: ${request.url()} ${request.failure()?.errorText || ''}`));

async function waitStable() {
  await page.waitForTimeout(400);
  await page.evaluate(async () => {
    await Promise.allSettled(document.getAnimations().filter((animation) => animation.effect?.getTiming().iterations !== Infinity).map((animation) => animation.finished));
  });
}

async function moveToNeutralArea() {
  await page.mouse.move(720, 500);
  await waitStable();
}

async function waitForTheme(mode) {
  await page.waitForFunction(
    (expected) => document.documentElement.classList.contains('dark') === (expected === 'dark'),
    mode,
  );
  await waitStable();
}

async function setTheme(mode) {
  const current = await page.evaluate(() => document.documentElement.classList.contains('dark') ? 'dark' : 'light');
  if (current !== mode) {
    await page.locator('button[aria-label*="主题"]').first().click();
    await waitForTheme(mode);
  }
}

async function contrast(selector) {
  return page.locator(selector).first().evaluate((node) => {
    const parse = (value) => {
      const canvas = document.createElement('canvas');
      const context = canvas.getContext('2d');
      if (!context) return [0, 0, 0, 1];
      context.fillStyle = value;
      context.fillRect(0, 0, 1, 1);
      const [r, g, b, a] = context.getImageData(0, 0, 1, 1).data;
      return [r, g, b, a / 255];
    };
    const blend = (foreground, background) => foreground.slice(0, 3).map((value, index) => value * foreground[3] + background[index] * (1 - foreground[3]));
    const luminance = (rgb) => rgb.reduce((sum, value, index) => {
      const channel = value / 255;
      return sum + [0.2126, 0.7152, 0.0722][index] * (channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4);
    }, 0);
    const styles = [];
    for (let current = node; current; current = current.parentElement) styles.unshift(getComputedStyle(current));
    const background = styles.reduce((value, style) => blend(parse(style.backgroundColor), value), [255, 255, 255]);
    const foreground = blend(parse(getComputedStyle(node).color), background);
    const light = luminance(foreground);
    const dark = luminance(background);
    return (Math.max(light, dark) + 0.05) / (Math.min(light, dark) + 0.05);
  });
}

async function assertVisible(locator, description) {
  if (!await locator.isVisible()) failures.push(`未显示：${description}`);
}

try {
  await page.goto(preview.origin, { waitUntil: 'networkidle' });
  await page.getByPlaceholder('输入邮箱或原用户名').fill('demo');
  await page.getByPlaceholder('输入密码').fill('demo');
  await page.locator('button').filter({ hasText: '登录' }).first().click();
  await page.waitForURL(/\/projects/);
  await waitStable();

  // 正式构建使用哈希路由，隔离预览也可能使用 HTML5 历史模式。
  const routeBase = new URL(page.url()).hash.startsWith('#/') ? preview.origin + '/#' : preview.origin;
  async function visit(route) {
    await page.goto(routeBase + route, { waitUntil: 'networkidle' });
    await page.waitForURL(routeBase + route);
    await waitStable();
  }

  const menu = page.locator('ul[role="menu"]').first();
  const catalog = menu.locator('.vben-sub-menu-content').filter({ hasText: '项目列表' }).first();
  const allProjects = menu.getByText('全部项目', { exact: true }).first();
  await assertVisible(allProjects, '项目列表子项');
  if (await menu.locator('a[aria-current="page"]').count() !== 1) failures.push('项目列表页缺少唯一 aria-current');
  if (!(await menu.locator('a[aria-current="page"]').innerText()).includes('全部项目')) failures.push('项目列表页没有高亮全部项目入口');
  await catalog.click();
  await allProjects.waitFor({ state: 'hidden' });
  if (await allProjects.isVisible()) failures.push('项目列表折叠后子项仍可见');
  if (!await catalog.evaluate((node) => getComputedStyle(node).boxShadow.includes('inset'))) failures.push('折叠后当前项目分组缺少选中标记');
  await page.reload({ waitUntil: 'networkidle' });
  await waitStable();
  if (await allProjects.isVisible()) failures.push('项目列表折叠状态未在刷新后保持');
  await visit('/projects/bot/documentation');
  if (await allProjects.isVisible()) failures.push('切换到项目说明后折叠状态未保持');
  if (await catalog.getAttribute('aria-expanded') !== 'false') failures.push('项目列表父项 aria-expanded 未同步折叠状态');
  await catalog.focus();
  await catalog.press('Space');
  await allProjects.waitFor({ state: 'visible' });
  await assertVisible(allProjects, '展开后的全部项目');
  if (await catalog.getAttribute('aria-expanded') !== 'true') failures.push('项目列表父项 aria-expanded 未同步展开状态');
  await page.reload({ waitUntil: 'networkidle' });
  await waitStable();
  await assertVisible(allProjects, '刷新后保持展开的全部项目');
  await visit('/projects');
  for (const mode of ['dark', 'light']) {
    await setTheme(mode);
    await moveToNeutralArea();
    for (const [selector, label] of [['.project-list-card a', '项目列表操作链接'], ['.project-list-card .project-identity__mark', '项目标识'], ['.project-list-card .ant-tag-green', '项目启用状态']]) {
      const value = await contrast(selector);
      contrastObservations.push(`${mode} ${label} ${value.toFixed(2)}:1`);
      if (value < 4.5) failures.push(`${mode} ${label}对比度不足：${value.toFixed(2)}`);
    }
    await page.screenshot({ path: path.join(screenshots, `projects-list-${mode}.png`), fullPage: true });
  }

  for (const route of ['/projects/bot/documentation', '/projects/bot/releases', '/projects/bot/logs', '/projects/bot/settings']) {
    await visit(route);
    const active = menu.locator('a.is-active');
    if (await active.count() !== 1 || !(await active.first().innerText()).includes('Bot')) failures.push(`项目页面高亮错误：${route}`);
    if (await menu.locator('a[aria-current="page"]').count() !== 1) failures.push(`项目页面缺少唯一 aria-current：${route}`);
    if (route.endsWith('/documentation')) await assertVisible(page.locator('.documentation-blocks'), 'Bot README');
  }
  await visit('/projects/bot-caiji/documentation');
  if (!(await menu.locator('a.is-active').innerText()).includes('bot-caiji')) failures.push('同名 Bot 项目未高亮到 bot-caiji');
  if (!(await page.locator('h1').first().innerText()).includes('bot-caiji')) failures.push('同名 Bot 项目标题未显示项目 ID');

  for (const [label, route] of [['运行状态', '/runtime-status'], ['系统设置', '/settings'], ['账号管理', '/users'], ['AWS 账号', '/aws-accounts'], ['系统更新', '/system-update']]) {
    await visit(route);
    await assertVisible(page.getByText(label, { exact: true }).first(), label);
    await page.screenshot({ path: path.join(screenshots, `${route.slice(1)}.png`), fullPage: true });
    const active = menu.locator('a.is-active');
    if (await active.count() !== 1 || !(await active.first().innerText()).includes(label)) failures.push(`全局页面高亮错误：${route}`);
    if (await menu.locator('a[aria-current="page"]').count() !== 1) failures.push(`全局页面缺少唯一 aria-current：${route}`);
  }

  await visit('/projects/bot/documentation');
  const themeToggle = page.locator('button[aria-label*="主题"]').first();
  await assertVisible(themeToggle, '主题切换按钮');
  await setTheme('dark');
  const darkNavigationContrast = await contrast('a.is-active');
  contrastObservations.push(`dark 侧栏当前项 ${darkNavigationContrast.toFixed(2)}:1`);
  if (darkNavigationContrast < 4.5) failures.push(`深色侧栏选中项对比度不足：${darkNavigationContrast.toFixed(2)}`);
  await menu.locator('a[href$="/aws-accounts"]').hover();
  await waitStable();
  const darkNavigationLayers = await page.locator('a.is-active').first().evaluate((selected) => {
    const hovered = document.querySelector('a[href$="/aws-accounts"]');
    return [getComputedStyle(selected).backgroundColor, getComputedStyle(selected).boxShadow, hovered && getComputedStyle(hovered).backgroundColor];
  });
  if (darkNavigationLayers[0] === darkNavigationLayers[2] && !darkNavigationLayers[1]) failures.push('深色侧栏当前页与悬停项难以区分');
  await moveToNeutralArea();
  await page.screenshot({ path: path.join(screenshots, 'projects-dark.png'), fullPage: true });
  await setTheme('light');
  const lightNavigationContrast = await contrast('a.is-active');
  contrastObservations.push(`light 侧栏当前项 ${lightNavigationContrast.toFixed(2)}:1`);
  if (lightNavigationContrast < 4.5) failures.push(`浅色侧栏选中项对比度不足：${lightNavigationContrast.toFixed(2)}`);
  await moveToNeutralArea();
  await page.screenshot({ path: path.join(screenshots, 'projects-light.png'), fullPage: true });
  await page.reload({ waitUntil: 'networkidle' });
  await waitForTheme('light');
  const projectLinkContrast = await contrast('.project-nav a');
  contrastObservations.push(`light 项目工作区链接 ${projectLinkContrast.toFixed(2)}:1`);
  if (projectLinkContrast < 4.5) failures.push(`浅色项目工作区链接对比度不足：${projectLinkContrast.toFixed(2)}`);
  await setTheme('dark');
  const darkProjectLinkContrast = await contrast('.project-nav a');
  contrastObservations.push(`dark 项目工作区链接 ${darkProjectLinkContrast.toFixed(2)}:1`);
  if (darkProjectLinkContrast < 4.5) failures.push(`深色项目工作区链接对比度不足：${darkProjectLinkContrast.toFixed(2)}`);
  await page.screenshot({ path: path.join(screenshots, 'projects-dark-verified.png'), fullPage: true });

  for (const [mode, route, shot] of [['light', '/runtime-status', 'runtime-light.png'], ['dark', '/runtime-status', 'runtime-dark.png'], ['light', '/settings', 'settings-light.png'], ['dark', '/settings', 'settings-dark.png']]) {
    await visit(route);
    await setTheme(mode);
    await moveToNeutralArea();
    await page.screenshot({ path: path.join(screenshots, shot), fullPage: true });
    for (const selector of route === '/runtime-status' ? ['.runtime-status__signal-title', '.runtime-status__signal-caption', '.runtime-status__secondary'] : ['.ant-form-item-extra']) {
      const locator = page.locator(selector).first();
      if (await locator.count()) {
        const value = await contrast(selector);
        contrastObservations.push(`${mode} ${route} ${selector} ${value.toFixed(2)}:1`);
        if (value < 4.5) failures.push(`${mode} ${route} ${selector} 对比度不足：${value.toFixed(2)}`);
      }
    }
  }
  await setTheme('dark');

  await page.setViewportSize({ width: 390, height: 844 });
  await visit('/projects');
  if (await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1)) failures.push('390px 视口存在横向溢出');
  await page.screenshot({ path: path.join(screenshots, 'projects-mobile.png'), fullPage: true });
} catch (error) {
  failures.push(error instanceof Error ? error.stack || error.message : String(error));
} finally {
  await context.close();
  await browser.close();
  preview.server.close();
}

if (failures.length) {
  console.error(failures.join('\n'));
  process.exitCode = 1;
} else {
  console.log(`PASS 离线浏览器回归，截图已写入 ${screenshots}`);
  console.log(`PASS 对比度实测 ${contrastObservations.join('；')}`);
}
