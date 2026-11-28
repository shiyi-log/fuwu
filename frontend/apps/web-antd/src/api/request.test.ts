import { afterEach, describe, expect, it, vi } from 'vitest';

const notifyError = vi.hoisted(() => vi.fn());
const handleSessionExpired = vi.hoisted(() => vi.fn());

vi.mock('ant-design-vue', () => ({ message: { error: notifyError } }));
vi.mock('#/store', () => ({ useAuthStore: () => ({ handleSessionExpired }) }));
vi.mock('@vben/stores', () => ({ useAccessStore: () => ({ accessToken: 'test-token' }) }));

import { getLatestGitHubReleaseApi, syncLatestGitHubReleaseApi } from './release';
import { requestClient } from './request';

const adapter = requestClient.instance.defaults.adapter;

function rejectRequest(status: number, code: string) {
  requestClient.instance.defaults.adapter = async (config) => {
    throw { config, response: { status, data: { code }, headers: {} } };
  };
}

afterEach(() => {
  requestClient.instance.defaults.adapter = adapter;
  vi.clearAllMocks();
  vi.restoreAllMocks();
});

describe('release request error presentation', () => {
  it.each([
    () => getLatestGitHubReleaseApi('shop'),
    () => syncLatestGitHubReleaseApi('shop', 'stable'),
  ])('preserves the missing manifest error for the page without showing a global toast', async (check) => {
    rejectRequest(422, 'remote_manifest_missing');

    await expect(check()).rejects.toMatchObject({
      status: 422,
      serverCode: 'remote_manifest_missing',
    });
    expect(notifyError).not.toHaveBeenCalled();
  });

  it('still notifies globally for an ordinary release request', async () => {
    rejectRequest(500, 'internal_error');

    await expect(requestClient.get('/releases')).rejects.toMatchObject({ status: 500 });
    expect(notifyError).toHaveBeenCalledOnce();
  });

  it('still handles an expired session during a background release check', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    rejectRequest(401, 'authentication_required');

    await expect(getLatestGitHubReleaseApi('shop')).rejects.toMatchObject({ status: 401 });
    expect(handleSessionExpired).toHaveBeenCalledOnce();
    expect(notifyError).not.toHaveBeenCalled();
  });
});
