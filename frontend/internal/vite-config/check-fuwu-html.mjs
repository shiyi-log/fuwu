import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

import { load } from 'cheerio';

// 构建插件通过 Cheerio 改写入口脚本。分别走 ESM 和 CommonJS 的选择器链。
const require = createRequire(import.meta.url);
for (const parse of [load, require('cheerio').load]) {
  const $ = parse(
    '<script type="module" src="/entry.js"></script><script src="/other.js"></script>',
  );
  const entry = $('script[type="module"]');
  assert.equal(entry.length, 1);
  assert.equal(entry.attr('src'), '/entry.js');
  entry.removeAttr('src').html('import "/entry.js"');
  assert.equal($('script:first').html(), 'import "/entry.js"');
  assert.equal($('script[src]').attr('src'), '/other.js');
  assert.match($.html(), /<script type="module">import "\/entry.js"<\/script>/);
}
