<script setup lang="ts">
import { computed } from 'vue';
import { useRoute } from 'vue-router';
import { Page } from '@vben/common-ui';

import { projectLink, useProjectLinks } from './project-links';

defineProps<{ title: string; description?: string; projectName?: string }>();

const route = useRoute();
const id = computed(() => String(route.meta?.projectId || ''));
const name = computed(() => String(route.meta?.projectName || id.value));
const links = useProjectLinks();
</script>

<template>
  <Page header-class="pb-0">
    <template #title>
      <h1 class="project-heading">
        {{ projectName || name }} · {{ title }}
        <code v-if="id !== (projectName || name)" class="fw-muted">{{ id }}</code>
      </h1>
    </template>
    <template #description>
      <p v-if="description" class="fw-muted">{{ description }}</p>
      <nav class="project-nav" aria-label="项目工作区">
        <RouterLink
          v-for="link in links"
          :key="link.key"
          :to="projectLink(id, link.key)"
          :aria-current="String(route.path || '') === projectLink(id, link.key) ? 'page' : undefined"
        >{{ link.label }}</RouterLink>
      </nav>
    </template>
    <slot />
  </Page>
</template>

<style scoped>
.project-heading {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 4px 12px;
  margin: 0 0 6px;
  color: hsl(var(--foreground));
  font-size: 18px;
  font-weight: 600;
  overflow-wrap: anywhere;
}
.project-heading code { font-size: 13px; font-weight: 400; }
.project-nav {
  display: flex;
  flex-wrap: wrap;
  gap: 0 clamp(12px, 3vw, 28px);
  margin-top: 8px;
}
.project-nav a {
  padding: 10px 0;
  border-bottom: 3px solid transparent;
  color: hsl(var(--primary-700));
  text-decoration: none;
}
.dark .project-nav a { color: hsl(var(--primary-300)); }
.project-nav a:hover { border-bottom-color: hsl(var(--border)); }
.project-nav a[aria-current='page'] {
  border-bottom-color: hsl(var(--primary));
  font-weight: 600;
}
.project-nav a:focus-visible { outline: 2px solid hsl(var(--ring)); outline-offset: 2px; }
@media (max-width: 480px) {
  .project-nav { display: grid; grid-template-columns: repeat(2, 1fr); text-align: center; }
}
</style>
