<script setup lang="ts">
import type { ProjectRecord } from '#/api/platform';

import { computed, onMounted, reactive, ref } from 'vue';
import { useRouter } from 'vue-router';
import { useAccess } from '@vben/access';
import { Page } from '@vben/common-ui';
import { useUserStore } from '@vben/stores';
import { Alert, Button, Card, Form, Input, message, Modal, Pagination, Space, Table, Tag } from 'ant-design-vue';

import { createProjectApi, listProjectsApi } from '#/api';
import { refreshProjectNavigation } from '#/router/access';

import { projectLink, useProjectLinks } from './project-links';

const router = useRouter();
const userStore = useUserStore();
const { hasAccessByCodes } = useAccess();
const projects = ref<ProjectRecord[]>([]);
const loading = ref(false);
const saving = ref(false);
const open = ref(false);
const error = ref('');
const model = reactive({ id: '', name: '', repository: '', description: '' });
const canRegister = computed(() =>
  hasAccessByCodes(['projects.manage']) &&
  userStore.userInfo?.project_ids === null &&
  userStore.userInfo.roles?.some((role) => ['super', 'superadmin'].includes(role)),
);
const links = useProjectLinks();
const pageSize = 20;
const currentPage = ref(1);
const tablePagination = computed(() => ({
  current: currentPage.value,
  hideOnSinglePage: true,
  pageSize,
  onChange: (page: number) => { currentPage.value = page; },
}));
const mobileProjects = computed(() => projects.value.slice((currentPage.value - 1) * pageSize, currentPage.value * pageSize));
function projectMonogram(record: { id?: string; name?: string }) {
  const source = (record.name || record.id || '').trim();
  const letters = Array.from(source).filter((character) => /[\p{L}\p{N}]/u.test(character));
  return (letters.slice(0, 2).join('') || 'P').toUpperCase();
}
const columns = [
  { title: '项目 / 标识', key: 'name', width: '23%' },
  { title: '代码仓库与简介', key: 'repository' },
  { title: '状态', key: 'active', width: 86 },
  { title: '项目入口', key: 'actions', width: 310 },
];
async function load() {
  if (loading.value) return;
  loading.value = true;
  error.value = '';
  try {
    projects.value = await listProjectsApi();
    currentPage.value = 1;
  } catch {
    projects.value = [];
    error.value = '项目加载失败，请刷新或联系管理员检查项目授权。';
  } finally {
    loading.value = false;
  }
}
async function save() {
  if (saving.value || !canRegister.value) return;
  if (!/^[a-z0-9][a-z0-9._-]{0,62}$/.test(model.id) || !model.name.trim() || !model.repository.trim()) {
    message.warning('请填写合法项目标识、项目名和代码仓库。项目标识只支持小写字母、数字、点、短横线与下划线。');
    return;
  }
  saving.value = true;
  try {
    await createProjectApi({ id: model.id, name: model.name.trim(), repository: model.repository.trim(), description: model.description.trim() });
    open.value = false;
    message.success('项目已注册');
    Object.assign(model, { id: '', name: '', repository: '', description: '' });
    try {
      await refreshProjectNavigation(router);
      await load();
    } catch {
      error.value = '项目已注册，但导航刷新失败。请重新加载页面，无需再次注册。';
    }
  } catch { /* 请求客户端已提供安全错误提示。 */ }
  finally {
    saving.value = false;
  }
}
onMounted(load);
</script>

<template>
  <Page title="项目列表" description="查看获授权的项目、代码仓库和启用状态。">
    <Alert v-if="error" :message="error" show-icon type="error" class="mb-4" />
    <Card class="project-list-card">
      <div class="fw-toolbar mb-4">
        <strong role="status">{{ loading ? '正在读取项目' : error ? '请刷新项目列表' : '可访问项目（' + projects.length + '）' }}</strong>
        <Space wrap>
          <Button :loading="loading" @click="load">刷新</Button>
          <Button v-if="canRegister" type="primary" :disabled="saving" @click="open = true">注册项目</Button>
        </Space>
      </div>
      <Table
        class="project-table"
        :columns="columns" :data-source="projects" :loading="loading" row-key="id"
        :pagination="tablePagination" :scroll="{ x: 780 }"
      >
        <template #emptyText>
          <span v-if="!loading && !error">当前没有可访问的项目。{{ canRegister ? '可以注册新项目。' : '请联系管理员确认项目范围。' }}</span>
        </template>
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'name'">
            <div class="project-identity">
              <span class="project-identity__mark" aria-hidden="true">{{ projectMonogram(record) }}</span>
              <span class="min-w-0">
                <strong class="block break-words">{{ record.name }}</strong>
                <code class="fw-muted block text-xs">{{ record.id }}</code>
              </span>
            </div>
          </template>
          <template v-else-if="column.key === 'repository'">
            <div>{{ record.repository }}</div>
            <div v-if="record.description" class="fw-muted text-sm">{{ record.description }}</div>
          </template>
          <Tag v-else-if="column.key === 'active'" :color="record.active ? 'green' : 'default'">{{ record.active ? '启用' : '停用' }}</Tag>
          <nav v-else-if="column.key === 'actions'" :aria-label="record.name + ' 的项目入口'" class="flex flex-wrap gap-x-4 gap-y-2">
            <RouterLink v-for="link in links" :key="link.key" :to="projectLink(record.id, link.key)">{{ link.label }}</RouterLink>
          </nav>
        </template>
      </Table>
      <div v-if="!loading && !error && projects.length" class="project-mobile-list" aria-label="项目列表（窄屏布局）">
        <article v-for="record in mobileProjects" :key="record.id" class="project-mobile-row">
          <div class="project-mobile-row__main">
            <span class="project-identity__mark" aria-hidden="true">{{ projectMonogram(record) }}</span>
            <div class="min-w-0">
              <strong class="block break-words">{{ record.name }}</strong>
              <code class="fw-muted block text-xs">{{ record.id }}</code>
              <div class="fw-muted project-mobile-row__repository">{{ record.repository }}</div>
            </div>
            <Tag :color="record.active ? 'green' : 'default'">{{ record.active ? '启用' : '停用' }}</Tag>
          </div>
          <div v-if="record.description" class="fw-muted project-mobile-row__description">{{ record.description }}</div>
          <nav :aria-label="record.name + ' 的项目入口'" class="project-mobile-row__links">
            <RouterLink v-for="link in links" :key="link.key" :to="projectLink(record.id, link.key)">{{ link.label }}</RouterLink>
          </nav>
        </article>
        <Pagination
          v-if="projects.length > pageSize"
          v-model:current="currentPage"
          :page-size="pageSize"
          :total="projects.length"
          size="small"
          class="project-mobile-pagination"
          show-less-items
        />
      </div>
      <div v-else-if="!loading && !error" class="project-mobile-empty">
        当前没有可访问的项目。{{ canRegister ? '可以注册新项目。' : '请联系管理员确认项目范围。' }}
      </div>
    </Card>
    <Modal v-model:open="open" title="注册项目" :confirm-loading="saving" ok-text="创建项目" @ok="save">
      <Form layout="vertical">
        <Form.Item label="项目标识" required><Input v-model:value="model.id" :maxlength="63" placeholder="例如 sample-app" /></Form.Item>
        <Form.Item label="项目名称" required><Input v-model:value="model.name" :maxlength="120" /></Form.Item>
        <Form.Item label="代码仓库" required><Input v-model:value="model.repository" placeholder="例如 example-org/sample-app" /></Form.Item>
        <Form.Item label="项目说明"><Input.TextArea v-model:value="model.description" :rows="3" :maxlength="1000" /></Form.Item>
      </Form>
    </Modal>
  </Page>
</template>

<style scoped>
.project-list-card { overflow: hidden; overflow-wrap: anywhere; }
.project-list-card a:focus-visible { outline: 2px solid hsl(var(--ring)); outline-offset: 2px; }
.project-identity { display: flex; align-items: center; gap: 10px; min-width: 0; }
.project-identity__mark {
  display: inline-flex;
  flex: 0 0 32px;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border: 1px solid hsl(var(--primary) / 30%);
  border-radius: 9px;
  background: hsl(var(--primary) / 10%);
  color: hsl(var(--primary-700));
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.02em;
}
.dark .project-identity__mark { color: hsl(var(--primary-300)); }
.project-mobile-list { display: none; }
.project-mobile-row {
  display: grid;
  gap: 10px;
  padding: 14px 0;
  border-bottom: 1px solid hsl(var(--border));
}
.project-mobile-row:first-child { padding-top: 0; }
.project-mobile-row:last-child { padding-bottom: 0; border-bottom: 0; }
.project-mobile-row__main { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: start; gap: 10px; }
.project-mobile-row__repository, .project-mobile-row__description { overflow-wrap: anywhere; font-size: 12px; line-height: 1.55; }
.project-mobile-row__links { display: flex; flex-wrap: wrap; gap: 8px 16px; padding-left: 42px; }
.project-mobile-pagination { margin-top: 16px; }
.project-mobile-empty { display: none; color: hsl(var(--muted-foreground)); text-align: center; }
@media (max-width: 767px) {
  .project-table { display: none; }
  .project-mobile-list { display: block; }
  .project-mobile-empty { display: block; padding: 24px 0; }
}
</style>
