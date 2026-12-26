// 独立于开发服务器，仅提供静态页面和内存样例。不解析请求体，不代理业务接口。
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const projects = [
  { id: 'bot', name: 'Bot', repository: 'example/bot', description: '自动化机器人', active: true },
  { id: 'shop', name: 'Shop', repository: 'example/shop', description: '订单服务', active: true },
  { id: 'bot-caiji', name: 'Bot', repository: 'example/bot-caiji', description: '采集服务', active: true },
  { id: 'wdhash', name: 'WdHash', repository: 'example/wdhash', description: '文件摘要服务', active: true },
  { id: 'old-service', name: 'Old Service', repository: 'example/old-service', description: '停用项目', active: false },
];
const permissions = [
  'release.storage.read', 'release.storage.publish', 'release.storage.rollback', 'release.storage.deploy',
  'projects.manage', 'logs.read', 'users.manage', 'aws.accounts.manage', 'settings.manage', 'fuwu.update.manage',
];
const user = {
  id: 'local-admin', userId: 'local-admin', username: 'offline-admin', displayName: '本地验证管理员', realName: '本地验证管理员', active: true,
  roles: ['superadmin'], permissions, directPermissions: ['settings.manage'], project_ids: null, homePath: '/projects',
};
const json = (value) => ({ status: 200, headers: { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' }, body: JSON.stringify(value) });
const documentation = (id) => ({ project: id, repository: projects.find((item) => item.id === id)?.repository || `example/${id}`, path: 'README.md', sha: 'offline-sha', content: `# ${id} README\n\n本地假数据说明。\n\n- 保留原文\n- 不执行外部内容\n\n\`\`\`bash\nnpm test\n\`\`\`` });
const settings = { appName: 'Fuwu', timezone: 'Asia/Shanghai', defaultChannel: 'stable', logRetentionDays: 30, version: '0.0.0-demo', readOnly: { provider: 'S3ObjectStore', bucket: 'offline-release', region: 'us-east-1', prefix: 'releases/', repository: 'SQLite', singleInstance: true }, storage: { destinationLocked: true, bucket: 'offline-release', region: 'us-east-1', endpoint: '', prefix: 'releases/', credentialsConfigured: true, credentialSource: 'environment', accessKeyHint: null, secretAccessKeyConfigured: true, sessionTokenConfigured: false } };
const runtime = { status: 'healthy', checkedAt: '2026-12-22T07:00:00Z', components: { application: { status: 'healthy', version: '0.0.0-demo' }, database: { status: 'healthy', latencyMs: 4, releaseRepositoryLatencyMs: 6 }, objectStorage: { status: 'healthy', provider: 'S3ObjectStore', bucket: 'offline-release', region: 'us-east-1', reachable: true, connectivityCheckedAt: '2026-12-22T07:00:00Z' } } };

function fixture(url, method) {
  const pathname = url.pathname.slice(4);
  if (method === 'POST' && pathname === '/auth/login') {
    return json({ code: 0, data: { accessToken: 'offline-token', expiresAt: Date.now() + 3600_000, user } });
  }
  if (method === 'POST' && pathname === '/auth/logout') return json({ code: 0 });
  if (method !== 'GET') return { ...json({ message: '离线预览不支持写入' }), status: 405 };
  const project = url.searchParams.get('project');
  const channel = url.searchParams.get('channel') || 'stable';
  const release = {
    project, channel, repository: 'example/' + project, version: '1.2.0', tag: 'v1.2.0', revision: 'd1e2f3a4b5c6',
    releaseId: 'demo', latest: true, status: 'published', published_at: runtime.checkedAt,
    artifacts: [{ key: 'demo', name: 'sample.tar.gz', size: 204800, sha256: 'a'.repeat(64) }],
  };
  switch (pathname) {
    case '/auth/codes': return json({ code: 0, data: permissions });
    case '/user/info': return json({ code: 0, data: user });
    case '/projects': return json({ items: projects });
    case '/settings': return json(settings);
    case '/runtime-status': return json(runtime);
    case '/settings/github-authorization': return json({ authorized: false });
    case '/aws-accounts': return json({ items: [], regions: ['us-east-1'] });
    case '/roles': return json({ items: [{ id: 'superadmin', name: '超级管理员', permissions }] });
    case '/users': return json({ items: [user] });
    case '/release-storage/status': return json({ provider: 'S3ObjectStore', reachable: true, projects: projects.length, releases: 1 });
    case '/release-storage/latest': return json({ ...release, publishedAt: runtime.checkedAt, assets: ['sample.tar.gz'], manifest: {} });
    case '/releases': return json({ items: [release] });
    case '/release-storage/audit':
    case '/logs':
    case '/deployments':
    case '/deployment-records':
    case '/deployments/targets':
    case '/deployments/profiles':
    case '/installations': return json({ items: [] });
    case '/system-update': return json({ currentVersion: settings.version, latestVersion: settings.version, updateAvailable: false, tag: 'v' + settings.version, publishedAt: null, releaseUrl: '', notes: '', assets: [] });
    default: {
      const item = projects.find(({ id }) => pathname === '/projects/' + id + '/documentation');
      return item ? json(documentation(item.id)) : { ...json({ message: '无此样例' }), status: 404 };
    }
  }
}

const mime = {
  '.js': 'text/javascript',
  '.css': 'text/css',
  '.svg': 'image/svg+xml',
  '.ico': 'image/x-icon',
  '.woff2': 'font/woff2',
};
const notice = `
<aside id="offline-notice" style="position:fixed;z-index:9999;bottom:5px;right:8px;padding:4px 10px;border-radius:5px;background:#183b54;color:white;font:12px/1.6 system-ui;pointer-events:none">本机演示 · 模拟数据 · 写入已关闭</aside>
<script>
  const badge = document.getElementById('offline-notice');
  const annotate = () => {
    const label = (location.hash.startsWith('#/') ? location.hash.slice(1) : location.pathname).startsWith('/auth/') ? '本机演示 · 两栏都填 demo · 请勿输入真实信息' : '本机演示 · 模拟数据 · 写入已关闭';
    if (badge.textContent !== label) badge.textContent = label;
    document.querySelectorAll('a[href]').forEach(link => {
      if (link.origin !== location.origin) {
        link.removeAttribute('href');
        link.setAttribute('aria-disabled', 'true');
        link.title = '离线预览已关闭外链';
      }
    });
  };
  new MutationObserver(annotate).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['href'] });
  annotate();
</script>
`;

export async function startPreview(directory, port = 0) {
  const dist = fs.realpathSync(directory);
  const html = fs.readFileSync(path.join(dist, 'index.html'), 'utf8').replace('</body>', notice + '</body>');
  const config = fs.readFileSync(path.join(dist, '_app.config.js'), 'utf8');
  if (!config.startsWith('window._VBEN_ADMIN_PRO_APP_CONF_={"VITE_GLOB_API_URL":"/api"};') || !html.includes('id="offline-notice"')) {
    throw new Error('需要使用相对地址 /api 的隔离构建');
  }
  const server = http.createServer((req, res) => {
    const host = req.headers.host || '';
    const origin = 'http://' + host;
    res.setHeader('Cache-Control', 'no-store');
    res.setHeader('Content-Security-Policy', "default-src 'none'; connect-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'");
    res.setHeader('Referrer-Policy', 'no-referrer');
    if (host !== '127.0.0.1:' + server.address().port || (req.headers.origin && req.headers.origin !== origin)) return res.writeHead(403).end();
    try {
      const url = new URL(req.url || '/', origin);
      if (url.pathname.startsWith('/api/')) {
        const result = fixture(url, req.method || 'GET');
        return res.writeHead(result.status, result.headers).end(result.body);
      }
      if (!['GET', 'HEAD'].includes(req.method || 'GET')) return res.writeHead(405).end();
      const extension = path.extname(url.pathname);
      if (!mime[extension]) return res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' }).end(html);
      const file = fs.realpathSync(path.resolve(dist, '.' + url.pathname));
      if (!file.startsWith(dist + path.sep) || !fs.statSync(file).isFile()) return res.writeHead(404).end();
      res.writeHead(200, { 'Content-Type': mime[extension] });
      if (req.method === 'HEAD') return res.end();
      fs.createReadStream(file).on('error', () => res.destroy()).pipe(res);
    } catch {
      res.writeHead(404).end();
    }
  });
  await new Promise((resolve, reject) => server.once('error', reject).listen(port, '127.0.0.1', resolve));
  return { server, origin: 'http://127.0.0.1:' + server.address().port };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const directory = process.argv[2];
  if (!directory) throw new Error('请显式指定隔离构建的 dist 目录');
  const { origin } = await startPreview(directory, Number(process.env.FUWU_PREVIEW_PORT || 0));
  console.log(`FUWU_OFFLINE_PREVIEW=${origin}`);
  console.log('账号：demo    密码：demo（仅内存假数据）');
  console.log('按 Ctrl+C 结束预览');
}
