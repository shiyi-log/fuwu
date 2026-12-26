<script setup lang="ts">
import type { ProjectDocumentation, ProjectRecord } from '#/api/platform';

import { computed, ref, watch } from 'vue';
import { useRoute } from 'vue-router';
import { Alert, Button, Card, Empty, Spin } from 'ant-design-vue';

import { getProjectDocumentationApi, listProjectsApi } from '#/api';
import ProjectPage from './ProjectPage.vue';
import { readmeBlocks, type ReadmeBlock } from './readme';

const route = useRoute();
const id = computed(() => String(route.meta.projectId || ''));
const project = ref<ProjectRecord>();
const documentation = ref<ProjectDocumentation>();
const loading = ref(false);
const error = ref('');
const blocks = computed(() => readmeBlocks(documentation.value?.content || ''));
function blockTag(block: ReadmeBlock) {
  return block.kind === 'heading' ? block.tag : 'p';
}
const sourceUrl = computed(() => {
  const value = documentation.value?.sourceUrl;
  const repository = project.value?.repository;
  if (!value || !repository) return;
  try {
    const url = new URL(value);
    const [, owner, name, marker, ref, path] = url.pathname.split('/');
    if (
      url.protocol === 'https:' && url.host === 'github.com' &&
      !url.username && !url.password && !url.search && !url.hash &&
      (owner + '/' + name).toLowerCase() === repository.toLowerCase() &&
      marker === 'blob' && ref && path
    ) return url.href;
  } catch { /* 无法识别的外链不展示，原文仍可阅读。 */ }
});
let loadRevision = 0;

async function load() {
  const revision = ++loadRevision;
  const selected = id.value;
  project.value = undefined;
  documentation.value = undefined;
  loading.value = !!selected;
  error.value = '';
  if (!selected) return;
  try {
    const [items, source] = await Promise.all([listProjectsApi(), getProjectDocumentationApi(selected)]);
    if (revision !== loadRevision) return;
    const item = items.find((entry) => entry.id === selected);
    if (!item || source.project !== selected) {
      error.value = '项目不存在或当前账号没有访问权限。';
      return;
    }
    project.value = item;
    documentation.value = source;
  } catch {
    if (revision === loadRevision) error.value = '项目说明加载失败，请检查项目仓库和 GitHub 授权。';
  } finally {
    if (revision === loadRevision) loading.value = false;
  }
}

watch(id, load, { immediate: true });
</script>

<template>
  <ProjectPage title="项目说明" :project-name="project?.name" description="阅读仓库 README。文档内的链接、图片和 HTML 均以文本显示。">
    <Alert v-if="error" :message="error" show-icon type="error" class="mb-4">
      <template #action><Button size="small" @click="load">重新读取</Button></template>
    </Alert>
    <Spin :spinning="loading">
      <Card v-if="project && documentation" title="README" class="documentation-card">
        <template #extra>
          <a v-if="sourceUrl" :href="sourceUrl" target="_blank" rel="noopener noreferrer">在 GitHub 查看</a>
        </template>
        <div class="documentation-source fw-muted">
          <span>{{ documentation.repository }} / {{ documentation.path }}</span>
          <span>README SHA <code>{{ documentation.sha || '未知' }}</code></span>
        </div>
        <template v-if="documentation.content">
          <details class="documentation-source-details">
            <summary>查看 README 原文</summary>
            <pre class="documentation-content" tabindex="0">{{ documentation.content }}</pre>
          </details>
          <article class="documentation-blocks" aria-label="README 阅读视图">
            <template v-for="(block, index) in blocks" :key="index">
              <component :is="blockTag(block)" v-if="block.kind === 'heading'" class="documentation-block__title">{{ block.text }}</component>
              <ul v-else-if="block.kind === 'list'">
                <li v-for="(item, itemIndex) in block.items" :key="itemIndex">{{ item }}</li>
              </ul>
              <pre v-else-if="block.kind === 'code'" tabindex="0"><code>{{ block.text }}</code></pre>
              <p v-else>{{ block.text }}</p>
            </template>
          </article>
        </template>
        <Empty v-else description="原项目暂未提供 README 说明。" />
      </Card>
    </Spin>
  </ProjectPage>
</template>

<style scoped>
.documentation-card { overflow-wrap: anywhere; }
.documentation-source { display: flex; flex-wrap: wrap; gap: 4px 16px; font-size: 13px; }
.documentation-source-details { padding: 10px 0 16px; border-bottom: 1px solid hsl(var(--border)); }
.documentation-source-details summary { width: fit-content; cursor: pointer; color: hsl(var(--foreground)); }
.documentation-card :focus-visible { outline: 2px solid hsl(var(--ring)); outline-offset: 2px; }
.documentation-blocks {
  max-width: 82ch;
  margin: 24px auto 0;
  color: hsl(var(--foreground));
  font-size: 15px;
  line-height: 1.8;
}
.documentation-blocks p { margin: 0 0 14px; white-space: pre-wrap; }
.documentation-blocks ul { margin: 0 0 14px; padding-left: 1.5em; list-style: disc; }
.documentation-block__title { margin: 24px 0 12px; color: inherit; font-size: 17px; font-weight: 600; line-height: 1.4; }
.documentation-blocks h2 { font-size: 23px; }
.documentation-blocks h3 { font-size: 19px; }
.documentation-card pre {
  max-height: min(70vh, 900px);
  margin: 12px 0;
  overflow: auto;
  padding: 16px;
  border: 1px solid hsl(var(--border));
  border-radius: 6px;
  background: hsl(var(--background));
  color: hsl(var(--foreground));
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 13px;
  line-height: 1.75;
  white-space: pre-wrap;
}
</style>
