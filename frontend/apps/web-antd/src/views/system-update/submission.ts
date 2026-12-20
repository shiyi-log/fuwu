import type { SystemUpdateJob } from '#/api/system-update';

import { startSystemUpdateApi } from '#/api';

const JOB_STORAGE_KEY = 'fuwu.system-update.job-id';

// 在当前标签页内共享正在提交的请求。先保存 ID 再释放引用，避免路由切换时丢失任务。
let pending: Promise<{ created: SystemUpdateJob; persisted: boolean }> | undefined;

export function pendingSubmission() {
  return pending;
}

export function submitOnce(tag: string) {
  pending ??= startSystemUpdateApi(tag)
    .then((created) => ({ created, persisted: saveJobId(created.jobId) }))
    .finally(() => { pending = undefined; });
  return pending;
}

function saveJobId(jobId: string) {
  try {
    if (typeof window !== 'undefined') {
      window.sessionStorage.setItem(JOB_STORAGE_KEY, jobId);
      return true;
    }
  } catch {
    return false;
  }
  return false;
}

export function clearJobId() {
  try {
    if (typeof window !== 'undefined') window.sessionStorage.removeItem(JOB_STORAGE_KEY);
  } catch {
    // The current page can continue tracking the job without browser storage.
  }
}

export function storedJobId() {
  try {
    if (typeof window === 'undefined') return '';
    return window.sessionStorage.getItem(JOB_STORAGE_KEY) || '';
  } catch {
    return '';
  }
}
