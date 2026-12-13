// @vitest-environment happy-dom
import { afterEach, describe, expect, it, vi } from 'vitest';

import { updateSystemSettingsApi } from './platform';
import { requestClient } from './request';

describe('通用设置保存', () => {
  afterEach(() => vi.restoreAllMocks());

  it('传入包含只读信息的设置对象时只提交四个可编辑字段', async () => {
    const request = vi.spyOn(requestClient, 'request').mockResolvedValue({});
    const fields = {
      appName: 'fuwu',
      defaultChannel: 'beta' as const,
      logRetentionDays: 90,
      timezone: 'Asia/Shanghai',
    };
    const settings = {
      ...fields,
      readOnly: { singleInstance: true },
      storage: { bucket: 'example' },
      version: '0.1.3',
    };

    await updateSystemSettingsApi(settings);

    expect(request).toHaveBeenCalledWith('/settings', {
      data: fields,
      method: 'PATCH',
      responseReturn: 'body',
    });
  });
});
