<script setup lang="ts">
import type { ProjectRecord } from '#/api/platform';

import { computed, reactive, shallowRef, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { useAccess } from '@vben/access';
import { Alert, Button, Card, Descriptions, Form, Input, message, Modal, Spin, Switch, Tag } from 'ant-design-vue';

import { listProjectsApi, updateProjectApi } from '#/api';
import { refreshProjectNavigation } from '#/router/access';
import ProjectPage from './ProjectPage.vue';

const route = useRoute();
const router = useRouter();
const { hasAccessByCodes } = useAccess();
const id = computed(() => String(route.meta.projectId || ''));
const canManage = computed(() => hasAccessByCodes(['projects.manage']));
const project = shallowRef<ProjectRecord>();
const loading = shallowRef(false);
const saving = shallowRef(false);
const confirming = shallowRef(false);
const error = shallowRef('');
const model = reactive({ name: '', description: '', public_api: '', build_instructions: '', active: true });
const statusChange = computed(() => model.active
  ? '启用后，该项目将重新参与服务端发行轮询，并出现在部署项目选项中。'
  : '停用后，该项目将不再参与服务端发行轮询，也不再出现在部署项目选项中。');

let loadRevision = 0;
async function load() {
  const revision = ++loadRevision;
  const selected = id.value;
  project.value = undefined;
  confirming.value = false;
  loading.value = !!selected;
  error.value = '';
  if (!selected) return;
  try {
    const item = (await listProjectsApi()).find((entry) => entry.id === selected);
    if (revision !== loadRevision) return;
    if (!item) {
      error.value = '项目不存在或当前账号没有访问权限。';
      return;
    }
    project.value = item;
    Object.assign(model, {
      name: item.name, description: item.description || '', active: item.active,
      public_api: item.public_api || '', build_instructions: item.build_instructions || '',
    });
  } catch {
    if (revision === loadRevision) error.value = '项目设置加载失败。';
  } finally {
    if (revision === loadRevision) loading.value = false;
  }
}

function requestSave() {
  if (!project.value || saving.value || !canManage.value) return;
  if (!model.name.trim()) { message.warning('请输入项目名称'); return; }
  if (project.value.active !== model.active) confirming.value = true;
  else void save();
}

async function save() {
  const selected = id.value;
  if (!canManage.value || saving.value || !project.value || selected !== project.value.id) return;
  saving.value = true;
  try {
    await updateProjectApi(selected, {
      name: model.name.trim(), description: model.description.trim(), active: model.active,
      public_api: model.public_api.trim(), build_instructions: model.build_instructions.trim(),
    });
    confirming.value = false;
    message.success('项目设置已保存');
    try {
      await refreshProjectNavigation(router);
    } catch {
      message.warning('项目已保存，但导航刷新失败。请重新加载页面，无需重复保存。');
    }
    if (selected === id.value) await load();
  } catch { /* 请求客户端已提供安全错误提示。 */ }
  finally { saving.value = false; }
}
watch(id, load, { immediate: true });
watch(canManage, () => { confirming.value = false; });
</script>

<template>
  <ProjectPage title="项目设置" :project-name="project?.name" description="项目简介、公开 API 和构建说明单独维护，不会修改仓库 README。">
    <Alert v-if="error" :message="error" show-icon type="error" class="mb-4">
      <template #action><Button size="small" @click="load">重新读取</Button></template>
    </Alert>
    <Spin :spinning="loading">
      <div v-if="project" class="fw-stack project-settings">
        <Card title="项目信息">
          <template #extra><Tag :color="project.active ? 'green' : 'default'">{{ project.active ? '已启用' : '已停用' }}</Tag></template>
          <Descriptions :column="{ xs: 1, sm: 1, md: 2, xl: 3 }" size="small">
            <Descriptions.Item label="项目标识">{{ project.id }}</Descriptions.Item>
            <Descriptions.Item label="代码仓库">{{ project.repository }}</Descriptions.Item>
            <Descriptions.Item label="创建时间">{{ project.created_at || '—' }}</Descriptions.Item>
          </Descriptions>
        </Card>
        <Card title="项目资料">
          <template #extra><Tag v-if="!canManage">只读</Tag></template>
          <Descriptions v-if="!canManage" :column="1" layout="vertical" bordered>
            <Descriptions.Item label="项目名称">{{ project.name }}</Descriptions.Item>
            <Descriptions.Item label="项目简介">{{ project.description || '未填写' }}</Descriptions.Item>
            <Descriptions.Item label="公开 API 说明">{{ project.public_api || '未填写' }}</Descriptions.Item>
            <Descriptions.Item label="构建方式">{{ project.build_instructions || '未填写' }}</Descriptions.Item>
          </Descriptions>
          <Form v-else layout="vertical" :disabled="saving">
            <Form.Item label="项目名称" required><Input v-model:value="model.name" :maxlength="120" /></Form.Item>
            <Form.Item label="项目简介"><Input.TextArea v-model:value="model.description" :rows="3" :maxlength="1000" /></Form.Item>
            <div class="grid gap-x-6 xl:grid-cols-2">
              <Form.Item label="公开 API 说明" extra="填写公开接口、认证方式和请求响应格式。">
                <Input.TextArea v-model:value="model.public_api" :rows="7" :maxlength="12000" />
              </Form.Item>
              <Form.Item label="构建方式" extra="填写运行环境、依赖安装与构建命令。">
                <Input.TextArea v-model:value="model.build_instructions" :rows="7" :maxlength="12000" />
              </Form.Item>
            </div>
            <Alert v-if="project.active !== model.active" :message="statusChange" class="mb-4" type="warning" show-icon />
            <div class="fw-toolbar">
              <label class="flex items-center gap-3">启用项目 <Switch v-model:checked="model.active" aria-label="启用项目" /></label>
              <Button type="primary" :loading="saving" @click="requestSave">保存项目设置</Button>
            </div>
          </Form>
        </Card>
        <Modal v-if="canManage" v-model:open="confirming" :title="model.active ? '启用项目' : '停用项目'"
          :confirm-loading="saving" :ok-button-props="{ danger: !model.active }" :mask-closable="false"
          :ok-text="model.active ? '启用并保存' : '停用并保存'" cancel-text="取消" @ok="save">
          <p class="my-4 break-all">{{ project.name }}（{{ project.id }}）</p>
          <Alert :message="statusChange" type="warning" show-icon />
        </Modal>
      </div>
    </Spin>
  </ProjectPage>
</template>

<style scoped>
.project-settings { overflow-wrap: anywhere; }
.project-settings :deep(.ant-descriptions-item-content) { white-space: pre-wrap; }
</style>
