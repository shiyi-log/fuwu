// @vitest-environment happy-dom
import { expect, it } from 'vitest';

import { localDeploymentTime } from './deployment-options';

it('拒绝自动顺延的本地分钟，正常时间可转换回 UTC', () => {
  expect(localDeploymentTime('2025-02-30T02:30')).toBeNull();
  const valid = '2025-03-09T03:30';
  expect(localDeploymentTime(valid)?.toISOString()).toBe(new Date(valid).toISOString());
  if (Intl.DateTimeFormat().resolvedOptions().timeZone === 'America/New_York') {
    expect(localDeploymentTime('2025-03-09T02:30')).toBeNull();
    expect(localDeploymentTime(valid)?.toISOString()).toBe('2025-03-09T07:30:00.000Z');
  }
});
