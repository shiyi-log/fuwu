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
