export type ReadmeBlock =
  | { kind: 'code' | 'paragraph'; text: string }
  | { kind: 'heading'; tag: string; text: string }
  | { kind: 'list'; items: string[] };

// 只识别行级结构。所有仓库内容均作为文本节点，HTML、图片和行内链接不激活。
export function readmeBlocks(content: string): ReadmeBlock[] {
  const blocks: ReadmeBlock[] = [];
  let lines: string[] = [];
  let fence = '';
  let list = false;
  let listItemCount = 0;

  function flush() {
    if (fence) blocks.push({ kind: 'code', text: lines.join('\n') });
    else if (list) blocks.push({ kind: 'list', items: lines });
    else if (lines.length) blocks.push({ kind: 'paragraph', text: lines.join('\n') });
    lines = [];
    list = false;
    fence = '';
  }

  for (const line of content.split(/\r?\n/)) {
    // 大量短行会产生过多 DOM 元素，此时直接用一个文本块保留全部内容。
    if (listItemCount + blocks.length > 2500) return [{ kind: 'code', text: content }];
    const marker = /^ {0,3}(`{3,}|~{3,})/.exec(line)?.[1];
    if (fence) {
      if (marker?.startsWith(fence) && line.trim() === marker) flush();
      else lines.push(line);
      continue;
    }
    const heading = /^ {0,3}(#{1,6})[ \t]+(.+)/.exec(line);
    const bullet = /^ {0,3}[-*+][ \t]+(.+)/.exec(line);
    if (marker) {
      flush();
      fence = marker;
    } else if (heading) {
      flush();
      const level = Math.min((heading[1]?.length || 1) + 1, 6);
      blocks.push({ kind: 'heading', tag: 'h' + level, text: heading[2]?.trim() || '' });
    } else if (bullet) {
      if (!list) flush();
      list = true;
      listItemCount++;
      lines.push(bullet[1] || '');
    } else if (!line.trim()) {
      flush();
    } else {
      if (list) flush();
      lines.push(line);
    }
  }
  flush();
  return blocks;
}
