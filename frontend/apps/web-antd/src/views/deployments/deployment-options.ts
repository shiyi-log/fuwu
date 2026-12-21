import type { ReleaseRecord } from '#/api/release';

export const secure = window.location.protocol === 'https:' ||
  ['localhost', '127.0.0.1', '[::1]'].includes(window.location.hostname);

export function publishedVersions(versions: ReleaseRecord[], project: string, channel: string) {
  return versions.filter((item) =>
    (item.project_id ?? item.project) === project &&
    item.status === 'published' && item.channel === channel,
  );
}

export function deployableArtifacts(release?: ReleaseRecord) {
  return (release?.artifacts ?? []).filter((item) =>
    /^[a-zA-Z0-9][a-zA-Z0-9._+-]{0,254}$/.test(item.name) &&
    !['SHA256SUMS', 'manifest.json'].includes(item.name) &&
    Number.isSafeInteger(item.size) && item.size > 0 && /^[a-f0-9]{64}$/.test(item.sha256),
  );
}

export function deploymentRequestId() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
}

export function localDeploymentTime(value: string) {
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return null;
  // 夏令时跳过的本地时刻会被 Date 自动顺延，回算后必须与用户填写的分钟一致。
  const wall = new Date(date.getTime() - date.getTimezoneOffset() * 60_000);
  if (wall.toISOString().slice(0, 16) !== value) return null;
  return date;
}
