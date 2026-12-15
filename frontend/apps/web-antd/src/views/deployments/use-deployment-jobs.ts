import type { Ref } from 'vue';

import type { DeploymentJob } from '#/api/deployments';

import { computed, onScopeDispose, shallowRef, watch } from 'vue';

import { getDeploymentsApi } from '#/api';

export function useDeploymentJobs(project: Readonly<Ref<string>>) {
  const jobs = shallowRef<DeploymentJob[]>([]);
  const loading = shallowRef(false);
  const failed = shallowRef(false);
  const activeTargets = computed(() => new Set(
    jobs.value
      .filter((job) => job.status === 'queued' || job.status === 'running')
      .map((job) => job.targetId),
  ));

  let revision = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;

  function invalidate() {
    revision += 1;
    clearTimeout(timer);
  }

  function schedule() {
    if (activeTargets.value.size) {
      timer = setTimeout(() => void load(true), 2000);
    }
  }

  async function load(background = false) {
    invalidate();
    if (!project.value) return;
    const current = revision;
    loading.value = !background;
    try {
      const items = await getDeploymentsApi(project.value);
      if (current !== revision) return;
      jobs.value = items;
      failed.value = false;
      schedule();
    } catch {
      if (current === revision) failed.value = true;
    } finally {
      if (current === revision) loading.value = false;
    }
  }

  function track(job: DeploymentJob) {
    if (job.project !== project.value) return;
    // 新提交的任务可能还不在上一次列表请求的快照中。
    invalidate();
    jobs.value = [job, ...jobs.value.filter((item) => item.jobId !== job.jobId)];
    loading.value = false;
    failed.value = false;
    schedule();
  }

  watch(project, () => {
    jobs.value = [];
    failed.value = false;
    loading.value = false;
    void load();
  }, { immediate: true, flush: 'sync' });
  onScopeDispose(invalidate);

  return { activeTargets, failed, jobs, loading, refresh: () => load(), track };
}
