// @vitest-environment happy-dom
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  getLatestGitHubReleaseApi,
  getReleaseListApi,
  getReleaseSyncJobApi,
  getStageRemoteTimeoutMs,
  stageLatestReleaseApi,
  stageRemoteReleaseApi,
  syncLatestGitHubReleaseApi,
  type StageRemoteReleasePayload,
} from './release';
import { requestClient } from './request';

describe('发行列表的对象校验', () => {
  it('发行页默认校验对象，部署选择器可单独跳过校验', async () => {
    const get = vi.spyOn(requestClient, 'get').mockResolvedValue({ items: [] });
    try {
      await getReleaseListApi('demo', 'stable');
      await getReleaseListApi('demo', 'beta', false);
      expect(get).toHaveBeenNthCalledWith(1, '/releases', {
        params: { project: 'demo', channel: 'stable' }, responseReturn: 'body',
      });
      expect(get).toHaveBeenNthCalledWith(2, '/releases', {
        params: { project: 'demo', channel: 'beta', verifyObjects: 'false' }, responseReturn: 'body',
      });
    } finally {
      get.mockRestore();
    }
  });
});

describe('getLatestGitHubReleaseApi', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('discovers a direct latest release response and derives staging assets from the manifest', async () => {
    const get = vi.spyOn(requestClient, 'get').mockResolvedValue({
      repository: 'shiyi-log/telegram-bark-monitor',
      tag: 'v0.1.1',
      version: '0.1.1',
      revision: 'a'.repeat(40),
      releaseId: 421_781_368,
      manifest: {
        schemaVersion: 1,
        assets: {
          docker: [{ path: 'bark-linux-amd64.tar.gz' }],
          python: { path: 'bark.whl' },
        },
      },
    });

    await expect(getLatestGitHubReleaseApi('bark')).resolves.toEqual({
      project: 'bark',
      repository: 'shiyi-log/telegram-bark-monitor',
      tag: 'v0.1.1',
      version: '0.1.1',
      revision: 'a'.repeat(40),
      releaseId: 421_781_368,
      publishedAt: null,
      assets: ['bark-linux-amd64.tar.gz', 'bark.whl'],
      manifest: {
        schemaVersion: 1,
        assets: {
          docker: [{ path: 'bark-linux-amd64.tar.gz' }],
          python: { path: 'bark.whl' },
        },
      },
    });
    expect(get).toHaveBeenCalledWith('/release-storage/latest', {
      params: { project: 'bark' },
      timeout: 70_000,
      responseReturn: 'body',
    });
  });

  it('accepts a nested release response and explicit asset names', async () => {
    vi.spyOn(requestClient, 'get').mockResolvedValue({
      release: {
        project: 'bark',
        repository: 'shiyi-log/telegram-bark-monitor',
        tag: 'v0.1.1',
        version: '0.1.1',
        revision: 'b'.repeat(40),
        releaseId: '421781368',
        assets: [{ name: 'SHA256SUMS' }, { name: 'manifest.json' }, { name: 'bark.whl' }],
        manifest: { assets: {} },
      },
    });

    await expect(getLatestGitHubReleaseApi('bark')).resolves.toMatchObject({
      assets: ['SHA256SUMS', 'manifest.json', 'bark.whl'],
      releaseId: '421781368',
    });
  });

  it('rejects a malformed discovery response', async () => {
    vi.spyOn(requestClient, 'get').mockResolvedValue({ tag: 'v0.1.1', manifest: {} });
    await expect(getLatestGitHubReleaseApi('bark')).rejects.toThrow('latest_release_invalid');
  });
});

describe('syncLatestGitHubReleaseApi', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('requests server-side discovery, staging, validation, and publication', async () => {
    const result = { jobId: 'a'.repeat(32), status: 'queued', project: 'fuwu', channel: 'stable' };
    const post = vi.spyOn(requestClient, 'post').mockResolvedValue({ job: result });
    await expect(syncLatestGitHubReleaseApi('fuwu', 'stable')).resolves.toEqual(result);
    const [url, body, config] = post.mock.calls[0] as [string, Record<string, unknown>, Record<string, any>];
    expect(url).toBe('/release-storage/sync-latest');
    expect(body).toEqual({ project: 'fuwu', channel: 'stable' });
    expect(config.timeout).toBe(30_000);
  });
});

describe('后台同步任务接口', () => {
  const jobId = 'a'.repeat(32);
  const job = { jobId, project: 'heyue', channel: 'stable', status: 'succeeded' };
  const latest = {
    project: 'heyue', repository: 'example/heyue', version: '1.0.14', tag: 'v1.0.14',
    revision: 'b'.repeat(40), releaseId: 456, manifest: { assets: {} },
    assets: [{ name: 'heyue.tar.gz', size: 42 }],
  };
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it.each(['published', 'already_published', 'current_newer'])('将 %s 的资产记录转换为文件名', async (status) => {
    const get = vi.spyOn(requestClient, 'get').mockResolvedValue({
      job: { ...job, result: { status, latest, statusCode: 200 } },
    });
    await expect(getReleaseSyncJobApi(jobId, 'heyue', 'stable')).resolves.toMatchObject({
      jobId, result: { status, latest: { assets: ['heyue.tar.gz'] } },
    });
    expect(get).toHaveBeenCalledWith(`/release-storage/sync-jobs/${jobId}`, {
      params: { project: 'heyue' }, responseReturn: 'body',
    });
  });

  it.each([
    { jobId: 'b'.repeat(32) }, { project: 'other' }, { channel: 'beta' },
    { status: 'unknown' }, { result: null },
    { result: { status: 'published', latest: { ...latest, project: 'other' } } },
    { result: { status: 'published', latest: { tag: 'v1.0.14' } } },
  ])('拒绝无效或归属不一致的任务结果 %j', async (overrides) => {
    vi.spyOn(requestClient, 'get').mockResolvedValue({
      job: { ...job, result: { status: 'published', latest }, ...overrides },
    });
    await expect(getReleaseSyncJobApi(jobId, 'heyue', 'stable')).rejects.toThrow('release_sync_job_invalid');
  });
});

describe('stageRemoteReleaseApi', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('uses a bounded long timeout and forwards the exact staging payload', async () => {
    const payload: StageRemoteReleasePayload = {
      project: 'bark',
      tag: 'v0.1.1',
      staging_ref: 'job-bark-v0.1.1',
      assets: ['SHA256SUMS', 'manifest.json', 'monitor.whl'],
      manifest: {
        project: 'bark',
        repository: 'shiyi-log/telegram-bark-monitor',
        version: '0.1.1',
        revision: 'a'.repeat(40),
        releaseId: 421_781_368,
      },
    };
    const post = vi
      .spyOn(requestClient, 'post')
      .mockResolvedValue({ status: 'staged' });

    await stageRemoteReleaseApi(payload);

    expect(post).toHaveBeenCalledTimes(1);
    const [url, body, config] = post.mock.calls[0] as [
      string,
      StageRemoteReleasePayload,
      Record<string, any>,
    ];
    expect(url).toBe('/release-storage/stage-remote');
    expect(body).toEqual(payload);
    expect(config.timeout).toBe(900_000);
    expect(config.headers['Idempotency-Key']).toEqual(expect.any(String));
    expect(config.headers['X-Request-ID']).toBe(
      config.headers['Idempotency-Key'],
    );
    expect(JSON.stringify(body)).not.toContain('secret');
  });
});

describe('stageLatestReleaseApi', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('requests server-side discovery and staging with a long timeout', async () => {
    const post = vi.spyOn(requestClient, 'post').mockResolvedValue({ status: 'staged' });
    await stageLatestReleaseApi({ project: 'bark', staging_ref: 'job-bark-latest', latest: true });
    expect(post).toHaveBeenCalledTimes(1);
    const [url, body, config] = post.mock.calls[0] as [string, Record<string, unknown>, Record<string, any>];
    expect(url).toBe('/release-storage/stage-remote');
    expect(body).toEqual({ project: 'bark', staging_ref: 'job-bark-latest', latest: true });
    expect(config.timeout).toBe(900_000);
    expect(config.headers['Idempotency-Key']).toEqual(expect.any(String));
  });
});

describe('getStageRemoteTimeoutMs', () => {
  it.each([
    [undefined, 900_000],
    ['invalid', 900_000],
    ['59999', 900_000],
    ['60000', 60_000],
    ['3600001', 3_600_000],
    ['999999999', 3_600_000],
  ])('normalizes %s to %s milliseconds', (value, expected) => {
    expect(getStageRemoteTimeoutMs(value)).toBe(expected);
  });
});
