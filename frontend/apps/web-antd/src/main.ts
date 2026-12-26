import { initPreferences } from '@vben/preferences';
import { unmountGlobalLoading } from '@vben/utils';

import { overridesPreferences } from './preferences';

/**
 * 应用初始化完成之后再进行页面加载渲染
 */
async function initApplication() {
  // name用于指定项目唯一标识
  // 用于区分不同项目的偏好设置以及存储数据的key前缀以及其他一些需要隔离的数据
  const env = import.meta.env.PROD ? 'prod' : 'dev';
  const appVersion = import.meta.env.VITE_APP_VERSION;
  const namespace = `fuwu-project-accounts-${appVersion}-${env}`;

  // Fuwu 显式关闭通用偏好面板，但仍需保留顶部主题按钮的选择。
  // Vben 的默认配置优先于缓存，因此在初始化前读取已经保存的主题模式。
  let cachedTheme: 'auto' | 'dark' | 'light' | undefined;
  try {
    const raw = window.localStorage.getItem(`${namespace}-preferences-theme`);
    const stored = raw ? JSON.parse(raw) : undefined;
    const theme = stored?.value ?? stored;
    if (theme === 'light' || theme === 'dark' || theme === 'auto') {
      cachedTheme = theme;
    }
  } catch {
    // 存储不可用时继续使用默认主题。
  }

  // app偏好设置初始化
  await initPreferences({
    namespace,
    overrides: cachedTheme
      ? { ...overridesPreferences, theme: { mode: cachedTheme } }
      : overridesPreferences,
  });

  // 启动应用并挂载
  // vue应用主要逻辑及视图
  const { bootstrap } = await import('./bootstrap');
  await bootstrap(namespace);

  // 移除并销毁loading
  unmountGlobalLoading();
}

initApplication();
