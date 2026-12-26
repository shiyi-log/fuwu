import { createApp, defineComponent, h, nextTick } from 'vue';
import { afterEach, expect, it, vi } from 'vitest';

const { route, documentation } = vi.hoisted(() => ({
  route: { path: '/projects/alpha/documentation', meta: { projectId: 'alpha', projectName: 'Alpha App' } },
  documentation: {
    project: 'alpha', repository: 'example/alpha', path: 'README.md', sha: 'abc123',
    sourceUrl: 'https://github.com/example/alpha/blob/abc123/README.md',
    content: [
      '# Original README', '<script>alert("unsafe")</script>', '<img src=x onerror=alert(1)>',
      '', '- setup', '- release', '~~~~sh', '# shell comment', '~~~', '# still code', '~~~~', '## Next',
    ].join('\n'),
  },
}));

vi.mock('vue-router', () => ({ useRoute: () => route }));
vi.mock('@vben/access', () => ({ useAccess: () => ({ hasAccessByCodes: () => true }) }));
vi.mock('@vben/common-ui', () => ({
  Page: defineComponent({
    setup: (_, { slots }) => () => h('main', [slots.title?.(), slots.description?.(), slots.default?.()]),
  }),
}));
vi.mock('#/api', () => ({
  getProjectDocumentationApi: async () => documentation,
  listProjectsApi: async () => [{ id: 'alpha', name: 'Alpha App', repository: 'example/alpha', active: true }],
}));

import DocumentationPage from './documentation.vue';

let app: ReturnType<typeof createApp> | undefined;
let host: HTMLDivElement;
const validSource = documentation.sourceUrl;

afterEach(() => {
  app?.unmount();
  host.remove();
  documentation.sourceUrl = validSource;
  documentation.project = 'alpha';
});

async function mount() {
  host = document.createElement('div');
  document.body.append(host);
  app = createApp(DocumentationPage);
  app.component('RouterLink', defineComponent({
    props: ['to'],
    setup: (props, { slots }) => () => h('a', { href: props.to as string }, slots.default?.()),
  }));
  app.mount(host);
  await Promise.resolve();
  await Promise.resolve();
  await nextTick();
}

it('安全分段显示 README，保留原文、仓库和文件 SHA', async () => {
  await mount();
  expect(host.querySelector('.documentation-content')?.textContent).toBe(documentation.content);
  expect([...host.querySelectorAll('article .documentation-block__title')].map((el) => el.textContent))
    .toEqual(['Original README', 'Next']);
  expect(host.querySelector('article pre code')?.textContent).toBe('# shell comment\n~~~\n# still code');
  expect(host.querySelectorAll('article li')).toHaveLength(2);
  expect(host.querySelector('article p')?.textContent).toContain('<script>');
  expect(host.querySelector('article script, article img, details script, details img')).toBeNull();
  expect(host.textContent).toContain('example/alpha / README.md');
  expect(host.textContent).toContain('README SHA abc123');
  expect(host.querySelector('a[target="_blank"]')?.getAttribute('href')).toBe(validSource);
});

it.each(['javascript:alert(1)', 'https://github.com/example/other/blob/ref/README.md'])(
  '不激活外部或错仓库的来源链接 %s', async (sourceUrl) => {
    documentation.sourceUrl = sourceUrl;
    await mount();
    expect(host.querySelector('a[target="_blank"]')).toBeNull();
    expect(host.querySelector('.documentation-content')?.textContent).toBe(documentation.content);
  },
);

it('不把其他项目的 README 显示在当前标题下', async () => {
  documentation.project = 'other';
  await mount();
  expect(host.textContent).not.toContain('Original README');
  expect(host.textContent).toContain('项目不存在或当前账号没有访问权限');
});
