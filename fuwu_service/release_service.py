"""Publication, rollback and anonymous download resolution for releases."""

from __future__ import annotations

import fcntl
import json
import logging
import mimetypes
import os
import shutil
import stat
import threading
import uuid
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from typing import Any, Mapping

from .errors import ReleaseError
from .github_releases import discover_latest_release, discover_releases_after, stage_remote_release
from .object_store import ObjectStore, S3ObjectStore
from .projects import normalize_repository, validate_project_id
from .repository import RepositoryHistory, SQLiteRepository, release_source_digest
from .runtime_config import release_sync_directory
from .staging import read_staging_bundle
from .validation import (
    CHANNELS,
    _asset_entries,
    json_bytes,
    now_iso,
    project_value,
    safe_digest,
    safe_relative_path,
    validate_channel,
    validate_manifest,
    validate_version,
)


class ReleaseService:
    def __init__(self, repository: SQLiteRepository, store: ObjectStore, *, staging_dir: str | Path = "staging", prefix: str = "releases"):
        self.repository = repository
        self.store = store
        self.staging_dir = Path(staging_dir)
        self.staging_dir.mkdir(parents=True, exist_ok=True)
        self.prefix = prefix.strip("/")
        self._mutation_lock = threading.Lock()

    @contextmanager
    def mutation(self, *, wait: bool = True):
        """同一安装目录中的发布和配置写入串行执行，管理请求可在忙时直接返回。"""
        if not self._mutation_lock.acquire(blocking=wait):
            raise ReleaseError("release_mutation_in_progress", "release operation in progress", 409)
        try:
            with self._cross_process_mutation_lock(wait=wait):
                yield
        finally:
            self._mutation_lock.release()

    @contextmanager
    def _cross_process_mutation_lock(self, *, wait: bool = True):
        lock_path = release_sync_directory() / "mutation.lock"
        try:
            lock_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            parent = lock_path.parent.lstat()
            if (not stat.S_ISDIR(parent.st_mode)
                    or (os.geteuid() == 0 and (parent.st_uid != 0 or stat.S_IMODE(parent.st_mode) != 0o700))):
                raise ReleaseError("release_lock_unavailable", "release mutation lock is unavailable", 503)
            flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
            descriptor = os.open(lock_path, flags, 0o600)
        except OSError:
            raise ReleaseError("release_lock_unavailable", "release mutation lock is unavailable", 503) from None
        try:
            info = os.fstat(descriptor)
            if (not stat.S_ISREG(info.st_mode)
                    or (os.geteuid() == 0 and (info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o600))):
                raise ReleaseError("release_lock_unavailable", "release mutation lock is unavailable", 503)
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
            except BlockingIOError:
                raise ReleaseError("release_mutation_in_progress", "release operation in progress", 409) from None
            yield
        finally:
            # 关闭本次独占的描述符即可释放文件锁。
            os.close(descriptor)

    def create_project(self, request: Mapping[str, Any], *, actor: str, request_id: str) -> tuple[int, dict[str, Any]]:
        """Register metadata; HTTP adapters enforce projects.manage."""
        with self.mutation(), self.repository.atomic():
            project = self.repository.create_project(request)
            self.repository.audit_event("project_created", project_id=project["id"], version=None, channel=None, actor=actor, request_id=request_id, details={"status": "created", "repository": project["repository"]})
            return 201, project

    def public_download(self, project: str, version: str, name: str) -> dict[str, Any]:
        """Resolve a published stable asset for the anonymous Fuwu route."""
        project = project_value(validate_project_id, project)
        version = validate_version(version)
        name = safe_relative_path(name)
        if "/" in name:
            raise ReleaseError("object_not_found", "download object was not found", 404)
        registered = self.repository.get_project(project)
        if not registered or not registered["active"]:
            raise ReleaseError("object_not_found", "download object was not found", 404)
        release = self.repository.get_release(project, version, "stable")
        if not release or release.get("status") != "published":
            raise ReleaseError("object_not_found", "download object was not found", 404)
        self._verify_manifest_binding(release, registered)
        if name == "manifest.json":
            body = json_bytes(release["manifest"])
            return {"name": name, "key": release["manifest_key"], "size": len(body), "sha256": safe_digest(body), "body": body}
        rows = self.repository.list_artifacts(release["id"])
        self._verify_artifact_index(release, rows)
        artifact = next((item for item in rows if item["name"] == name), None)
        if not artifact:
            raise ReleaseError("object_not_found", "download object was not found", 404)
        return {"name": name, "key": artifact["object_key"], "size": artifact["size"], "sha256": artifact["sha256"]}

    def deployment_artifact(self, project: str, channel: str, version: str, name: str, *,
                            verify_storage: bool = False, repository: SQLiteRepository | None = None) -> dict[str, Any]:
        """按指定渠道的已发布记录定位单个制品，不读取或移动 latest 指针。"""
        repo = self.repository if repository is None else repository
        registered = repo.get_project(project)
        if not registered or not registered["active"]:
            raise ReleaseError("project_not_found", "project was not found", 404)
        release = repo.get_release(project, validate_version(version), validate_channel(channel))
        if not release or release["status"] != "published":
            raise ReleaseError("release_not_found", "published release was not found", 404)
        artifact = next((item for item in repo.list_artifacts(release["id"]) if item["name"] == name), None)
        if not artifact or name in {"manifest.json", "SHA256SUMS"} or artifact["size"] <= 0:
            raise ReleaseError("invalid_deploy_artifact", "deployment artifact is invalid", 422)
        immutable, _, _ = self._keys(project, version, channel)
        descriptor = {"key": f"{immutable}/{name}", "name": name, "size": artifact["size"], "sha256": artifact["sha256"]}
        # 跨渠道推广可复用首发清单。渠道按发行记录确定，制品必须与清单及校验表同时匹配。
        manifest = release["manifest"]
        self._verify_manifest_binding(release, registered)
        try:
            checksums = manifest["checksums"]["entries"]
            entries = [item for item in _asset_entries(manifest["assets"]) if item.get("name") == name]
            valid = (
                artifact["object_key"] == descriptor["key"] and checksums[name] == artifact["sha256"]
                and len(entries) == 1 and all(entries[0].get(key) == value for key, value in descriptor.items())
            )
        except (KeyError, ReleaseError, TypeError):
            valid = False
        if not valid:
            raise ReleaseError("storage_verification_failed", "release artifact verification failed", 502)
        if verify_storage:
            self._verified_manifest(release, registered)
            self.verify_public_download_head(descriptor)
        return descriptor

    def public_storage_download(self, key: str) -> tuple[dict[str, Any], bool]:
        """Resolve an anonymous object-storage key through published records.

        Heyue configures a project prefix such as ``releases/heyue`` and
        appends the manifest keys returned by ``latest.json``.  Keep this
        compatibility surface strictly mapped to the same published whitelist
        as ``/api/downloads``; never proxy an arbitrary object-store key.
        """
        try:
            normalized = safe_relative_path(key)
        except ReleaseError:
            raise ReleaseError("object_not_found", "download object was not found", 404) from None
        prefix_parts = self.prefix.split("/")
        parts = normalized.split("/")
        if not prefix_parts or any(not part for part in prefix_parts) or parts[:len(prefix_parts)] != prefix_parts:
            raise ReleaseError("object_not_found", "download object was not found", 404)
        relative = parts[len(prefix_parts):]
        if len(relative) != 3 or not relative[0] or not relative[1] or not relative[2]:
            raise ReleaseError("object_not_found", "download object was not found", 404)
        project, version_or_channel, name = relative
        if version_or_channel == "stable" and name == "versions.json":
            return self.public_versions(project), True
        if version_or_channel in CHANNELS and name == "latest.json":
            try:
                return self.public_latest_download(project, version_or_channel), True
            except ReleaseError as error:
                if error.code in {"invalid_project", "invalid_channel", "storage_verification_failed"}:
                    raise ReleaseError("object_not_found", "download object was not found", 404) from None
                raise
        if not version_or_channel.startswith("v"):
            raise ReleaseError("object_not_found", "download object was not found", 404)
        version = version_or_channel[1:]
        try:
            return self.public_download(project, version, name), False
        except ReleaseError as error:
            if error.code in {"invalid_project", "invalid_version", "invalid_asset_path"}:
                raise ReleaseError("object_not_found", "download object was not found", 404) from None
            raise

    def public_versions(self, project: str) -> dict[str, Any]:
        """列出项目已发布的 stable 版本，供匿名升级器选择受控降级目标。

        只读取数据库中 status=published 的 stable 发行记录，返回的字段均来自
        已校验的不可变 manifest；不访问对象存储，不暴露 beta 或未发布版本，
        也不接受调用方指定的对象键。
        """
        project = project_value(validate_project_id, project)
        registered = self.repository.get_project(project)
        if not registered or not registered["active"]:
            raise ReleaseError("object_not_found", "download object was not found", 404)
        items = []
        for release in self.repository.list_releases(project, "stable"):
            if release.get("status") != "published":
                continue
            try:
                self._verify_manifest_binding(release, registered)
                version = validate_version(release["version"])
                key = tuple(int(part) for part in version.split("."))
            except (ReleaseError, KeyError, TypeError, ValueError):
                continue
            manifest = release.get("manifest")
            if not isinstance(manifest, Mapping) or manifest.get("version") != version:
                continue
            items.append((key, {
                "version": version,
                "tag": release["tag"],
                "revision": release["revision"],
                "releaseId": str(release["release_id"]),
                "publishedAt": release["published_at"],
                "manifestKey": release["manifest_key"],
                "manifestSha256": safe_digest(json_bytes(manifest)),
            }))
        items.sort(key=lambda item: item[0], reverse=True)
        body = json_bytes({
            "schemaVersion": 1,
            "project": project,
            "channel": "stable",
            "versions": [item[1] for item in items],
        })
        return {"name": "versions.json", "key": f"{self.prefix}/{project}/stable/versions.json", "size": len(body), "sha256": safe_digest(body), "body": body}

    @staticmethod
    def _head_matches(head: Mapping[str, Any] | None, digest: str, size: int) -> bool:
        return bool(head and head.get("sha256") == digest and head.get("size") == size)

    def _verify_manifest_binding(self, release: Mapping[str, Any], registered: Mapping[str, Any]) -> None:
        """提交部署任务前检查本地记录，后台执行时再核验存储原文。"""
        manifest = release["manifest"]
        project = registered["id"]
        try:
            version = validate_version(release["version"])
            _, key, _ = self._keys(project, version, release["channel"])
            repository = project_value(normalize_repository, registered["repository"])
            # A source change authorizes only the exact rows verified at migration.
            # Publication and discovery still require the current project source.
            if release.get("original_repository") is not None:
                repository = release["original_repository"]
                if release_source_digest(release) != release["source_digest"]:
                    raise ReleaseError("storage_verification_failed", "historical release changed", 502)
            valid = (
                release["project_id"] == project
                and release["manifest_key"] == key
                and release["status"] == "published"
                and isinstance(manifest, Mapping)
                and manifest.get("project") == project
                and project_value(normalize_repository, release["repository"]) == repository
                and project_value(normalize_repository, manifest.get("repository")) == repository
                and manifest.get("version") == version
                and manifest.get("tag") == release["tag"]
                and manifest.get("revision") == release["revision"]
                and str(manifest["releaseId"]) == str(release["release_id"])
                and manifest.get("publishedAt") == release["published_at"]
                and "verificationSource" in manifest
            )
        except (ReleaseError, KeyError, TypeError):
            valid = False
        if not valid:
            raise ReleaseError("storage_verification_failed", "immutable manifest verification failed", 502)

    def _verified_manifest(self, release: Mapping[str, Any], registered: Mapping[str, Any], *,
                           verify_artifacts: bool = False,
                           artifacts: list[dict[str, Any]] | None = None) -> bytes:
        """对照登记信息、发行记录和存储原文，确保读取和回滚使用同一份清单。"""
        self._verify_manifest_binding(release, registered)
        key = release["manifest_key"]
        manifest = release["manifest"]
        expected = json_bytes(manifest)
        if verify_artifacts:
            verified = self._release_objects_verified(release, artifacts)
        else:
            verified = self._head_matches(self.store.head_object(key), safe_digest(expected), len(expected))
        if not verified:
            raise ReleaseError("storage_verification_failed", "release object verification failed", 502)
        body = self.store.get_object(key)
        if body != expected:
            raise ReleaseError("storage_verification_failed", "immutable manifest verification failed", 502)
        return body

    def public_latest_download(self, project: str, channel: str) -> dict[str, Any]:
        """按数据库发行绑定解析当前 stable 指针，并返回存储中的原始字节。

        客户端只能提供项目和渠道；指针键及不可变 manifest 键均由数据库记录
        推导，并在返回前校验两个存储对象。这样匿名接口不会变成任意对象代理。
        """
        project = project_value(validate_project_id, project)
        channel = validate_channel(channel)
        if channel != "stable":
            raise ReleaseError("object_not_found", "download object was not found", 404)
        registered = self.repository.get_project(project)
        if not registered or not registered["active"]:
            raise ReleaseError("object_not_found", "download object was not found", 404)
        latest = self.repository.get_latest(project, channel)
        if not latest:
            raise ReleaseError("object_not_found", "download object was not found", 404)
        try:
            version = validate_version(latest["version"])
            _, manifest_key, latest_key = self._keys(project, version, channel)
        except (ReleaseError, KeyError, TypeError):
            raise ReleaseError("storage_verification_failed", "latest pointer verification failed", 502) from None
        if latest.get("pointer_key") != latest_key:
            raise ReleaseError("storage_verification_failed", "latest pointer verification failed", 502)
        release = self.repository.get_release_by_id(str(latest.get("release_pk", "")))
        if (
            not release
            or release.get("project_id") != project
            or release.get("channel") != channel
            or release.get("version") != version
            or release.get("status") != "published"
            or release.get("digest") != latest.get("digest")
            or release.get("manifest_key") != manifest_key
        ):
            raise ReleaseError("storage_verification_failed", "latest pointer verification failed", 502)

        try:
            manifest_body = self._verified_manifest(release, registered)
            pointer_head = self.store.head_object(latest_key)
            pointer_body = self.store.get_object(latest_key)
            if not self._head_matches(pointer_head, safe_digest(pointer_body), len(pointer_body)):
                raise ReleaseError("storage_verification_failed", "latest pointer verification failed", 502)
            pointer = json.loads(pointer_body)
        except ReleaseError as error:
            if error.code == "object_not_found":
                raise ReleaseError("object_not_found", "download object was not found", 404) from None
            raise
        except (TypeError, ValueError, UnicodeDecodeError):
            raise ReleaseError("storage_verification_failed", "latest pointer verification failed", 502) from None

        if not isinstance(pointer, Mapping):
            raise ReleaseError("storage_verification_failed", "latest pointer verification failed", 502)
        expected_pointer = self._latest_pointer(release["manifest"], manifest_key, safe_digest(manifest_body), channel=channel)
        if json_bytes(pointer) != json_bytes(expected_pointer):
            raise ReleaseError("storage_verification_failed", "latest pointer verification failed", 502)
        return {
            "name": "latest.json",
            "key": latest_key,
            "size": len(pointer_body),
            "sha256": safe_digest(pointer_body),
            "body": pointer_body,
        }

    def verify_public_download_head(self, descriptor: Mapping[str, Any]) -> None:
        """已生成正文的清单和指针可直接应答，其余制品只检查存储元数据。"""
        if isinstance(descriptor.get("body"), bytes):
            return
        head = self.store.head_object(descriptor["key"])
        if not self._head_matches(head, descriptor["sha256"], descriptor["size"]):
            raise ReleaseError("storage_verification_failed", "download object verification failed", 502)

    def open_public_download(self, descriptor: Mapping[str, Any]):
        """Open a published asset for streaming without exposing storage credentials."""
        body = descriptor.get("body")
        if isinstance(body, bytes):
            return BytesIO(body)
        if isinstance(self.store, S3ObjectStore):
            return self.store.open_object(str(descriptor["key"]))
        return BytesIO(self.store.get_object(str(descriptor["key"])))

    def update_project(self, project_id: str, request: Mapping[str, Any], *, actor: str, request_id: str) -> tuple[int, dict[str, Any]]:
        """Change display metadata/active only; repository binding is immutable."""
        with self.mutation(wait=False), self.repository.atomic():
            project = self.repository.update_project(project_id, request)
            self.repository.audit_event("project_updated", project_id=project["id"], version=None, channel=None, actor=actor, request_id=request_id, details={"status": "updated", "changed_fields": sorted(request), "active": project["active"]})
            return 200, project

    def _verify_artifact_index(self, release: Mapping[str, Any], artifacts: list[dict[str, Any]]) -> None:
        """Even an object with the right digest must belong to this immutable prefix."""
        prefix, _, _ = self._keys(release["project_id"], release["version"], release["channel"])
        try:
            manifest = release["manifest"]
            entries = _asset_entries(manifest["assets"])
            sums = manifest["checksums"]
            expected = {e["name"]: (e["key"], e["sha256"], e["size"]) for e in entries}
            indexed = {a["name"]: (a["object_key"], a["sha256"], a["size"]) for a in artifacts}
            sums_key, sums_digest, _ = indexed.pop("SHA256SUMS")
            valid = (
                len(expected) == len(entries)
                and len(indexed) + 1 == len(artifacts)
                and indexed == expected
                and all(key == f"{prefix}/{name}" for name, (key, _, _) in indexed.items())
                and {name: value[1] for name, value in expected.items()} == sums["entries"]
                and sums_key == sums["key"] == f"{prefix}/SHA256SUMS"
                and sums_digest == sums["sha256"]
            )
        except (ReleaseError, KeyError, TypeError):
            valid = False
        if not valid:
            raise ReleaseError("storage_verification_failed", "release artifact index mismatch", 502)

    def _verified_repository_history(self, project: Mapping[str, Any]) -> RepositoryHistory:
        """Check storage without holding a SQLite writer transaction. Never write objects."""
        try:
            history = self.repository.repository_history(project["id"])
        except (ValueError, TypeError):
            raise ReleaseError("storage_verification_failed", "invalid release history", 502) from None
        releases = {r["id"]: r for r in history.releases}
        channels = {r["channel"] for r in history.releases}
        if (not channels <= CHANNELS or channels != {p["channel"] for p in history.pointers}
                or any(r["status"] != "published" for r in history.releases)):
            raise ReleaseError("project_repository_migration_conflict", "inconsistent release history", 409)
        for release in history.releases:
            validate_manifest(release["manifest"], {"project": project["id"], "version": release["version"]})
            self._verified_manifest(release, project, verify_artifacts=True, artifacts=history.artifacts[release["id"]])
        for pointer in history.pointers:
            channel = pointer["channel"]
            release = releases.get(pointer["release_pk"])
            if (not release or release["channel"] != channel or release["version"] != pointer["version"]
                    or release["digest"] != pointer["digest"]):
                raise ReleaseError("project_repository_migration_conflict", "inconsistent channel pointer", 409)
            _, manifest_key, pointer_key = self._keys(project["id"], release["version"], channel)
            expected = self._latest_pointer(
                release["manifest"], manifest_key, safe_digest(json_bytes(release["manifest"])), channel=channel,
            )
            snapshot = self._pointer_snapshot(pointer_key)
            if pointer["pointer_key"] != pointer_key or not snapshot or snapshot["body"] != json_bytes(expected):
                raise ReleaseError("storage_verification_failed", "latest pointer verification failed", 502)
        return history

    def migrate_project_repository(
        self,
        project_id: str,
        from_repository: str,
        to_repository: str,
        *,
        actor: str,
        request_id: str,
        preserve_history: bool = False,
    ) -> tuple[int, dict[str, Any]]:
        """Move the current source, optionally pinning already published releases."""
        if type(preserve_history) is not bool:
            raise ReleaseError("invalid_project_repository_migration", "preserve_history must be boolean", 422)
        with self.mutation(wait=False):
            original, target = self.repository.migration_target(project_id, from_repository, to_repository)
            source = project_value(normalize_repository, original["repository"])
            if preserve_history and source == target:
                raise ReleaseError("project_repository_migration_conflict", "source and target are identical", 409)
            history = self._verified_repository_history(original) if preserve_history else None
            with self.repository.atomic():
                project = self.repository.migrate_project_repository(
                    project_id, from_repository, to_repository, verified=history,
                )
                self.repository.audit_event(
                    "project_repository_migrated",
                    project_id=project_id,
                    version=None,
                    channel=None,
                    actor=actor,
                    request_id=request_id,
                    details={
                        "status": "already_migrated" if source == target else "migrated",
                        "from_repository": source,
                        "to_repository": project["repository"],
                        "preserve_history": preserve_history,
                        "release_count": len(history.releases) if history else 0,
                        "channels": [row["channel"] for row in history.pointers] if history else [],
                    },
                )
            return 200, project

    @staticmethod
    def _idempotency_scope(operation: str, request: Mapping[str, Any], *, project: str, channel: str, actor: str) -> dict[str, str]:
        normalized = {key: value for key, value in request.items() if key != "requestId"}
        normalized["channel"] = channel
        if operation == "publish":
            normalized["staging_ref"] = request.get("staging_ref") or request.get("job_ref")
            normalized.pop("job_ref", None)
        return {"operation": operation, "project_id": project, "channel": channel, "actor": actor, "fingerprint": safe_digest(json_bytes(normalized))}

    def _keys(self, project: str, version: str, channel: str) -> tuple[str, str, str]:
        # Immutable objects use releases/{project}/vX.Y.Z paths.
        immutable = f"{self.prefix}/{project}/v{version}"
        manifest_key = f"{immutable}/manifest.json"
        latest_key = f"{self.prefix}/{project}/{channel}/latest.json"
        return immutable, manifest_key, latest_key

    def _put_immutable(self, key: str, body: bytes, *, content_type: str, sha256: str) -> dict[str, Any]:
        """Write an immutable object only when the key is absent or identical."""
        if safe_digest(body) != sha256:
            raise ReleaseError("checksum_mismatch", "asset checksum does not match", 422)
        try:
            self.store.put_object(key, body, content_type=content_type, sha256=sha256, if_none_match=True)
        except ReleaseError as error:
            if error.code != "object_precondition_failed":
                raise
            existing = self.store.head_object(key)
            if existing.get("sha256") != sha256 or int(existing.get("size", -1)) != len(body):
                raise ReleaseError("immutable_object_conflict", "immutable object already exists with different content", 409)
            return existing
        return self.store.head_object(key)

    @staticmethod
    def _publication_metadata(candidate: Mapping[str, Any], stored: Mapping[str, Any]) -> dict[str, Any]:
        """补齐缺省时间并兼容历史仓库写法，保留调用方显式指定的值用于冲突检查。"""
        result = dict(candidate)
        for field in ("publishedAt", "verifiedAt"):
            if not isinstance(stored.get(field), str) or not stored[field].strip():
                raise ReleaseError("immutable_object_conflict", "immutable manifest timestamp is invalid", 409)
            result.setdefault(field, stored[field])
        try:
            repository = project_value(normalize_repository, stored.get("repository"))
        except ReleaseError:
            raise ReleaseError("immutable_object_conflict", "immutable manifest repository is invalid", 409) from None
        if repository == candidate["repository"]:
            result["repository"] = stored["repository"]
        return result

    def _put_release_manifest(self, key: str, candidate: Mapping[str, Any]) -> tuple[dict[str, Any], bytes]:
        """条件创建清单，跨渠道推广及失败重试沿用已落盘的原始字节。"""
        timestamp = now_iso()
        candidate_body = json_bytes({"publishedAt": timestamp, "verifiedAt": timestamp, **candidate})
        created = False
        try:
            self.store.put_object(key, candidate_body, content_type="application/json", sha256=safe_digest(candidate_body), if_none_match=True)
            created = True
        except ReleaseError as error:
            if error.code != "object_precondition_failed":
                raise
        head = self.store.head_object(key)
        body = self.store.get_object(key)
        if (created and body != candidate_body) or not self._head_matches(head, safe_digest(body), len(body)):
            raise ReleaseError("storage_verification_failed", "immutable manifest verification failed", 502)
        try:
            stored = json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ReleaseError("immutable_object_conflict", "immutable object already exists with different content", 409) from None
        if not isinstance(stored, dict) or stored.get("channel") not in ("stable", "beta"):
            raise ReleaseError("immutable_object_conflict", "immutable object already exists with different content", 409)
        expected = self._publication_metadata(candidate, stored)
        expected["channel"] = stored.get("channel")
        if json_bytes(expected) != body:
            raise ReleaseError("immutable_object_conflict", "immutable object already exists with different content", 409)
        return stored, body

    @staticmethod
    def _latest_pointer(manifest: Mapping[str, Any], manifest_key: str, manifest_digest: str, *, channel: str) -> dict[str, Any]:
        """Build a v1 latest pointer without duplicating manifest fields."""
        return {
            "schemaVersion": 1,
            "project": manifest["project"],
            "channel": channel,
            "version": manifest["version"],
            "tag": manifest["tag"],
            "revision": manifest["revision"],
            "releaseId": manifest["releaseId"],
            "manifestKey": manifest_key,
            "manifestSha256": manifest_digest,
            "publishedAt": manifest["publishedAt"],
            "immutable": True,
            "verificationSource": manifest["verificationSource"],
        }

    def _pointer_snapshot(self, key: str) -> dict[str, Any] | None:
        try:
            head = self.store.head_object(key)
        except ReleaseError as error:
            if error.code == "object_not_found":
                return None
            raise
        body = self.store.get_object(key)
        if head.get("sha256") != safe_digest(body) or head.get("size") != len(body):
            raise ReleaseError("storage_verification_failed", "latest pointer verification failed", 502)
        if not head.get("etag"):
            raise ReleaseError("storage_precondition_unavailable", "storage conditional writes are unavailable", 502)
        return {**head, "body": body}

    def _restore_pointer(self, key: str, before: dict[str, Any] | None, body: bytes, written_etag: str | None) -> str:
        """Compensate this write using its ETag; never clobber another writer."""
        if not written_etag:
            current = self._pointer_snapshot(key)
            if (current is None and before is None) or (current and before and current["body"] == before["body"]):
                return "unchanged"
            if current is None or current["body"] != body:
                raise ReleaseError("pointer_reconciliation_required", "latest pointer requires reconciliation", 503)
            written_etag = current["etag"]
        if before is None:
            self.store.delete_object(key, if_match=written_etag)
            try:
                self.store.head_object(key)
            except ReleaseError as error:
                if error.code == "object_not_found":
                    return "removed"
                raise
            raise ReleaseError("pointer_reconciliation_required", "latest pointer requires reconciliation", 503)
        restored = self.store.put_object(key, before["body"], content_type="application/json", sha256=before["sha256"], cache_control="no-store, max-age=0", if_match=written_etag)
        head = self.store.head_object(key)
        if head.get("sha256") != before["sha256"] or head.get("size") != len(before["body"]):
            raise ReleaseError("pointer_reconciliation_required", "latest pointer requires reconciliation", 503)
        if restored.get("etag") and head.get("etag") != restored["etag"]:
            raise ReleaseError("pointer_reconciliation_required", "latest pointer requires reconciliation", 503)
        return "restored"

    def _finalize_pointer(self, key: str, body: bytes, finalize, *, operation: str, project: str, version: str, channel: str, actor: str, request_id: str) -> None:
        """Local DB transaction plus conditional S3 write and compensation.

        S3 and SQLite cannot share a transaction. A process crash or persistent
        storage outage can still require operator reconciliation; never report
        such an outcome as a successful publication.
        """
        before = self._pointer_snapshot(key)
        written_etag = None
        attempted = False
        try:
            with self.repository.atomic():
                attempted = True
                result = self.store.put_object(key, body, content_type="application/json", sha256=safe_digest(body), cache_control="no-store, max-age=0", if_none_match=before is None, if_match=before["etag"] if before else None)
                written_etag = result.get("etag")
                head = self.store.head_object(key)
                if head.get("sha256") != safe_digest(body) or head.get("size") != len(body):
                    raise ReleaseError("storage_verification_failed", "uploaded latest pointer verification failed", 502)
                if written_etag and head.get("etag") != written_etag:
                    raise ReleaseError("object_precondition_failed", "storage object changed concurrently", 409)
                finalize()
        except Exception as error:
            if isinstance(error, ReleaseError) and error.code == "object_precondition_failed" and written_etag is None:
                # A rejected conditional PUT did not write any pointer bytes.
                attempted = False
            if attempted:
                recovery = "failed"
                try:
                    recovery = self._restore_pointer(key, before, body, written_etag)
                except Exception:
                    pass
                self.repository.audit_event("pointer_recovery", project_id=project, version=version, channel=channel, actor=actor, request_id=request_id, details={"jobId": request_id, "status": recovery, "operation": operation, "pointer_key": key, "before_digest": before["sha256"] if before else None, "attempted_digest": safe_digest(body)})
                if recovery == "failed":
                    raise ReleaseError("pointer_reconciliation_required", "latest pointer requires reconciliation", 503) from None
            if isinstance(error, ReleaseError):
                raise
            raise ReleaseError("publication_finalize_failed", "release finalization failed", 503) from None


    def publish(self, request: Mapping[str, Any], *, actor: str, request_id: str) -> tuple[int, dict[str, Any]]:
        with self.mutation():
            return self._publish(request, actor=actor, request_id=request_id)

    def stage_remote_release(self, request: Mapping[str, Any], *, actor: str, request_id: str,
                             github_token: str | None = None, project_id: str | None = None) -> tuple[int, dict[str, Any]]:
        """Download a GitHub release into a protected staging job.

        Remote bytes are always put through the existing ``publish`` validation
        path.  The optional token is supplied by a server-side authorization
        store; it is intentionally not accepted as part of ``request``.
        """
        with self.mutation():
            # Authorization may have looked up the repository before a concurrent migration.
            if project_id is not None:
                self._sync_project(project_id, request.get("repository"))
            return self._stage_remote_release(request, actor=actor, request_id=request_id,
                                              github_token=github_token, project_id=project_id)

    def discover_latest_github_release(self, repository: str, *, github_token: str | None = None) -> dict[str, Any]:
        """Return the latest published GitHub release and its validated manifest.

        GitHub's release listing is ordered newest-first.  We deliberately
        filter draft and prerelease records before selecting the first item,
        then fetch and validate ``manifest.json`` through the same authenticated
        asset path used by remote staging.  The response contains only release
        metadata and asset names; no GitHub URLs or credentials are returned.
        """
        result = self._discover_latest_github_release(repository, github_token=github_token)
        return {key: value for key, value in result.items() if not key.startswith("_")}

    def _discover_latest_github_release(self, repository: str, *, github_token: str | None = None) -> dict[str, Any]:
        return discover_latest_release(repository, github_token=github_token)

    def _stage_remote_release(self, request: Mapping[str, Any], *, actor: str, request_id: str,
                              github_token: str | None = None, project_id: str | None = None) -> tuple[int, dict[str, Any]]:
        return stage_remote_release(self.staging_dir, self.repository.audit_event, request, actor=actor,
                                    request_id=request_id, github_token=github_token, project_id=project_id)

    def sync_latest_github_release(
        self,
        project_id: str,
        repository: str,
        channel: str,
        *,
        actor: str,
        request_id: str,
        github_token: str | None = None,
    ) -> tuple[int, dict[str, Any]]:
        """Publish a newer formal GitHub release through protected staging."""
        channel = validate_channel(channel)
        with self.mutation():
            project_id, repository = self._sync_project(project_id, repository)
            discovered = self._discover_latest_github_release(repository, github_token=github_token)
            return self._publish_discovered_release(
                project_id, repository, channel, discovered,
                actor=actor, request_id=request_id, github_token=github_token,
            )

    def sync_new_github_releases(
        self, project_id: str, repository: str, *, channel: str = "stable", github_token: str | None = None
    ) -> None:
        """按数值版本升序发布该项目的所有新正式版。"""
        channel = validate_channel(channel)
        with self.mutation():
            project_id, repository = self._sync_project(project_id, repository)
            published_versions = self.repository.list_published_versions(project_id, channel)
            # 回滚不能让已发布过的版本再次被当成新版本。
            minimum_version = max(
                (tuple(int(part) for part in version.split(".")) for version in published_versions),
                default=(),
            )
        # 远端分页与清单读取不占用写锁，每次发布前重新核对项目状态与频道指针。
        for discovered in discover_releases_after(repository, minimum_version, github_token=github_token):
            with self.mutation():
                self._sync_project(project_id, repository)
                status, _ = self._publish_discovered_release(
                    project_id, repository, channel, discovered,
                    actor="github-release-poller", request_id="poll-" + uuid.uuid4().hex,
                    github_token=github_token,
                )
                if status == 201:
                    logging.getLogger(__name__).info(
                        "Scheduled GitHub release published project=%s version=%s channel=%s",
                        project_id, discovered["version"], channel,
                    )

    def _sync_project(self, project_id: str, repository: str) -> tuple[str, str]:
        project_id = project_value(validate_project_id, project_id)
        repository = project_value(normalize_repository, repository)
        registered = self.repository.get_project(project_id)
        if registered is None:
            raise ReleaseError("project_not_found", "project was not found", 404)
        if not registered["active"]:
            raise ReleaseError("project_inactive", "project is inactive", 403)
        if project_value(normalize_repository, registered["repository"]) != repository:
            raise ReleaseError("project_repository_mismatch", "repository does not match registered project", 409)
        return project_id, repository

    def _publish_discovered_release(
        self,
        project_id: str,
        repository: str,
        channel: str,
        discovered: Mapping[str, Any],
        *,
        actor: str,
        request_id: str,
        github_token: str | None,
    ) -> tuple[int, dict[str, Any]]:
        latest = {key: value for key, value in discovered.items() if not key.startswith("_")}
        latest["project"] = project_id
        version = discovered["version"]
        version_key = tuple(int(part) for part in version.split("."))

        pointer = self.repository.get_latest(project_id, channel)
        if pointer and tuple(int(part) for part in pointer["version"].split(".")) > version_key:
            return 200, {"status": "current_newer", "latest": latest, "current": {"version": pointer["version"]}}

        existing = self.repository.get_release(project_id, version, channel)
        if existing:
            remote_entries = _asset_entries(discovered["_manifest"].get("assets"))
            published_entries = _asset_entries(existing["manifest"].get("assets"))

            def signature(entries: list[dict[str, Any]]) -> list[tuple[str, Any, str]]:
                return sorted(
                    (entry["path"], entry.get("size"), str(entry.get("sha256", "")).lower())
                    for entry in entries
                )

            same_release = (
                project_value(normalize_repository, existing["repository"]) == repository
                and str(existing["release_id"]) == str(discovered["releaseId"])
                and existing["tag"] == discovered["tag"]
                and existing["revision"] == discovered["revision"]
                and signature(remote_entries) == signature(published_entries)
                and all(
                    discovered["_manifest"][field] == existing["manifest"].get(field)
                    for field in ("publishedAt", "verifiedAt") if field in discovered["_manifest"]
                )
            )
            if not same_release:
                raise ReleaseError("release_conflict", "same version already has different release content", 409)
            # 重启后可能只剩数据库记录。校验实际对象，同时保留人工回滚后的指针。
            if not self._release_objects_verified(existing) or not pointer:
                raise ReleaseError("storage_verification_failed", "published objects are unavailable", 502)
            if pointer["version"] == version:
                manifest = existing["manifest"]
                expected = self._latest_pointer(
                    manifest, existing["manifest_key"], safe_digest(json_bytes(manifest)), channel=channel,
                )
                _, _, latest_key = self._keys(project_id, version, channel)
                snapshot = self._pointer_snapshot(latest_key)
                if (pointer["release_pk"] != existing["id"] or pointer["pointer_key"] != latest_key
                        or pointer["digest"] != existing["digest"] or not snapshot
                        or snapshot["body"] != json_bytes(expected)):
                    raise ReleaseError("storage_verification_failed", "latest pointer verification failed", 502)
            return 200, {"status": "already_published", "latest": latest, "release": self._public_release(existing)}

        staging_ref = "sync-" + uuid.uuid4().hex
        self._stage_remote_release(
            {
                "repository": repository,
                "tag": discovered["tag"],
                "staging_ref": staging_ref,
                "assets": discovered["assetNames"],
                "manifest": discovered["_manifest"],
            },
            actor=actor,
            request_id=request_id + "-stage",
            github_token=github_token,
            project_id=project_id,
        )
        try:
            _, published = self._publish(
                {
                    "project": project_id,
                    "channel": channel,
                    "version": version,
                    "tag": discovered["tag"],
                    "revision": discovered["revision"],
                    "staging_ref": staging_ref,
                },
                actor=actor,
                request_id=request_id,
            )
        finally:
            # 只清理本次同步生成的临时目录。
            shutil.rmtree(self.staging_dir / staging_ref, ignore_errors=True)
        return 201, {"status": "published", "latest": latest, "release": published["release"]}

    def _publish(self, request: Mapping[str, Any], *, actor: str, request_id: str) -> tuple[int, dict[str, Any]]:
        allowed = {"project", "channel", "version", "tag", "revision", "staging_ref", "job_ref", "requestId"}
        if not isinstance(request, Mapping) or set(request) - allowed:
            raise ReleaseError("invalid_publish_request", "publish request is invalid", 422)
        project = project_value(validate_project_id, request.get("project"))
        version = validate_version(request.get("version"))
        channel = validate_channel(request.get("channel", "stable"))
        job_ref = request.get("staging_ref") or request.get("job_ref")
        if not isinstance(job_ref, str):
            raise ReleaseError("invalid_staging_reference", "staging reference is required", 422)
        registered = self.repository.get_project(project)
        if registered and not registered["active"]:
            raise ReleaseError("project_inactive", "project is inactive", 403)
        scope = self._idempotency_scope("publish", request, project=project, channel=channel, actor=actor)
        cached = self.repository.idempotency_get(request_id, **scope)
        if cached:
            _, response = cached
            return 200, response
        try:
            manifest, entries, job_dir, sums_bytes = read_staging_bundle(self.staging_dir, job_ref, {**request, "version": version, "project": project})
            self.repository.ensure_project(project, repository=manifest["repository"])
        except ReleaseError:
            self.repository.audit_event(
                "validation_failed",
                project_id=project,
                version=version,
                channel=channel,
                actor=actor,
                request_id=request_id,
                details={"jobId": request_id, "status": "failed", "progress": 0},
            )
            raise
        self.repository.audit_event(
            "validation",
            project_id=project,
            version=version,
            channel=channel,
            actor=actor,
            request_id=request_id,
            details={"jobId": request_id, "status": "validated", "progress": 100},
        )
        existing = self.repository.get_release(project, version, channel)
        if existing:
            manifest = self._publication_metadata(manifest, existing["manifest"])
            release_digest = safe_digest(json_bytes(manifest) + sums_bytes)
            if existing["digest"] != release_digest:
                self.repository.audit_event("publish_failed", project_id=project, version=version, channel=channel, actor=actor, request_id=request_id, details={"jobId": request_id, "status": "failed", "progress": 0, "reason": "release_conflict", "digest": release_digest})
                raise ReleaseError("release_conflict", "same version already has a different digest", 409)
            if existing["status"] != "published" or not self._release_objects_verified(existing):
                raise ReleaseError("storage_verification_failed", "published object verification failed", 502)
            response = {"status": "idempotent", "release": self._public_release(existing)}
            self.repository.idempotency_put(request_id, "publish", 200, response, **{key: value for key, value in scope.items() if key != "operation"})
            return 200, response
        immutable, manifest_key, latest_key = self._keys(project, version, channel)
        sums_key = f"{immutable}/SHA256SUMS"
        artifact_rows: list[dict[str, Any]] = []
        release_digest = None
        try:
            # Upload each asset under its immutable prefix and immediately verify a HEAD digest.
            for entry in entries:
                object_key = f"{immutable}/{entry['path']}"
                body = entry["source"].read_bytes()
                head = self._put_immutable(object_key, body, content_type=mimetypes.guess_type(entry["path"])[0] or "application/octet-stream", sha256=entry["sha256"])
                if head.get("sha256") != entry["sha256"] or int(head.get("size", -1)) != entry["size"]:
                    raise ReleaseError("storage_verification_failed", "uploaded asset verification failed", 502)
                artifact_rows.append({"release_id": "", "name": entry["path"], "object_key": object_key, "size": entry["size"], "sha256": entry["sha256"]})
            sums_digest = safe_digest(sums_bytes)
            sums_head = self._put_immutable(sums_key, sums_bytes, content_type="text/plain; charset=utf-8", sha256=sums_digest)
            if sums_head.get("sha256") != sums_digest or int(sums_head.get("size", -1)) != len(sums_bytes):
                raise ReleaseError("storage_verification_failed", "uploaded checksum verification failed", 502)
            artifact_rows.append({"release_id": "", "name": "SHA256SUMS", "object_key": sums_key, "size": len(sums_bytes), "sha256": sums_digest})
            published = {
                key: manifest[key]
                for key in (
                    "schemaVersion",
                    "project",
                    "repository",
                    "version",
                    "tag",
                    "revision",
                    "releaseId",
                    "publishedAt",
                    "draft",
                    "prerelease",
                    "verifiedAt",
                    "verificationSource",
                )
                if key in manifest
            }
            published["project"] = project
            published["channel"] = channel
            published["checksums"] = {
                "name": "SHA256SUMS",
                "key": sums_key,
                "sha256": sums_digest,
                "entries": {Path(entry["path"]).name: entry["sha256"] for entry in entries},
            }
            published["assets"] = {}
            for group in ("docker", "python"):
                grouped = [
                    {"name": Path(entry["path"]).name, "key": f"{immutable}/{entry['path']}", "size": entry["size"], "sha256": entry["sha256"]}
                    for entry in entries if entry["group"] == group
                ]
                if grouped:
                    published["assets"][group] = grouped[0] if len(grouped) == 1 else grouped
            published, manifest_body = self._put_release_manifest(manifest_key, published)
            # 用实际存储的时间计算发行摘要，首次发布和跨进程重试的输入由此保持一致。
            release_digest = safe_digest(json_bytes(self._publication_metadata(manifest, published)) + sums_bytes)
            release_pk = uuid.uuid4().hex
            for row in artifact_rows:
                row["release_id"] = release_pk
            # The latest pointer is only written after all immutable objects are verified.
            pointer_body = json_bytes(self._latest_pointer(published, manifest_key, safe_digest(manifest_body), channel=channel))
            release = {"id": release_pk, "project_id": project, "version": version, "channel": channel, "repository": published["repository"], "tag": published["tag"], "revision": published["revision"], "release_id": published["releaseId"], "published_at": published.get("publishedAt") or now_iso(), "digest": release_digest, "manifest_key": manifest_key, "status": "published", "manifest_json": json.dumps(published, sort_keys=True)}
            response = {"status": "published", "job": {"id": request_id, "operation": "publish", "status": "published", "progress": 100}, "release": self._public_release({**release, "manifest": published})}
            def finalize():
                self.repository.save_release(release, artifact_rows)
                self.repository.set_latest({"project_id": project, "channel": channel, "release_pk": release_pk, "version": version, "digest": release_digest, "pointer_key": latest_key, "updated_at": now_iso()})
                self.repository.audit_event("publish", project_id=project, version=version, channel=channel, actor=actor, request_id=request_id, details={"jobId": request_id, "status": "published", "progress": 100, "immutable_prefix": immutable, "manifest_key": manifest_key, "latest_key": latest_key, "digest": release_digest, "artifacts": [{"key": row["object_key"], "size": row["size"], "sha256": row["sha256"]} for row in artifact_rows]})
                self.repository.idempotency_put(request_id, "publish", 201, response, **{key: value for key, value in scope.items() if key != "operation"})
            self._finalize_pointer(latest_key, pointer_body, finalize, operation="publish", project=project, version=version, channel=channel, actor=actor, request_id=request_id)
            return 201, response
        except ReleaseError:
            self.repository.audit_event("publish_failed", project_id=project, version=version, channel=channel, actor=actor, request_id=request_id, details={"jobId": request_id, "status": "failed", "progress": 0, "digest": release_digest or safe_digest(json_bytes(manifest) + sums_bytes)})
            raise

    def rollback(self, request: Mapping[str, Any], *, actor: str, request_id: str) -> tuple[int, dict[str, Any]]:
        with self.mutation():
            return self._rollback(request, actor=actor, request_id=request_id)

    def _rollback(self, request: Mapping[str, Any], *, actor: str, request_id: str) -> tuple[int, dict[str, Any]]:
        allowed = {"project", "channel", "release_id", "version", "confirm", "reason", "requestId"}
        if not isinstance(request, Mapping) or set(request) - allowed:
            raise ReleaseError("invalid_rollback_request", "rollback request is invalid", 422)
        project = project_value(validate_project_id, request.get("project"))
        channel = validate_channel(request.get("channel", "stable"))
        scope = self._idempotency_scope("rollback", request, project=project, channel=channel, actor=actor)
        cached = self.repository.idempotency_get(request_id, **scope)
        if cached:
            _, response = cached
            return 200, response
        if request.get("confirm") is not True:
            raise ReleaseError("confirmation_required", "rollback confirmation is required", 400)
        reason = str(request.get("reason") or "").strip()
        if not reason:
            raise ReleaseError("invalid_reason", "rollback reason is required", 422)
        target = None
        if request.get("release_id"):
            target = self.repository.get_release_by_id(str(request["release_id"]))
        elif request.get("version"):
            target = self.repository.get_release(project, validate_version(request["version"]), channel)
        if not target or target["project_id"] != project or target["channel"] != channel or target["status"] != "published":
            raise ReleaseError("release_not_found", "target release was not found", 404)
        registered = self.repository.get_project(project)
        if not registered or not registered["active"]:
            raise ReleaseError("project_inactive", "project is inactive", 403)
        before = self.repository.get_latest(project, channel)
        manifest_key = target["manifest_key"]
        pointer_key = self._keys(project, target["version"], channel)[2]
        response = {"status": "rolled_back", "job": {"id": request_id, "operation": "rollback", "status": "rolled_back", "progress": 100}, "before": {"version": before["version"], "digest": before["digest"]} if before else None, "after": {"version": target["version"], "digest": target["digest"], "channel": channel}}
        def finalize():
            self.repository.set_latest({"project_id": project, "channel": channel, "release_pk": target["id"], "version": target["version"], "digest": target["digest"], "pointer_key": pointer_key, "updated_at": now_iso()})
            self.repository.audit_event("rollback", project_id=project, version=target["version"], channel=channel, actor=actor, request_id=request_id, details={"jobId": request_id, "status": "rolled_back", "progress": 100, "before": {"version": before["version"], "digest": before["digest"]} if before else None, "after": {"version": target["version"], "digest": target["digest"]}, "reason": reason[:500], "pointer_key": pointer_key})
            self.repository.idempotency_put(request_id, "rollback", 200, response, **{key: value for key, value in scope.items() if key != "operation"})
        try:
            manifest_body = self._verified_manifest(target, registered, verify_artifacts=True)
            pointer = json_bytes(self._latest_pointer(target["manifest"], manifest_key, safe_digest(manifest_body), channel=channel))
            self._finalize_pointer(pointer_key, pointer, finalize, operation="rollback", project=project, version=target["version"], channel=channel, actor=actor, request_id=request_id)
        except ReleaseError:
            self.repository.audit_event("rollback_failed", project_id=project, version=target["version"], channel=channel, actor=actor, request_id=request_id, details={"jobId": request_id, "status": "failed", "progress": 0, "before": response["before"], "after": response["after"], "pointer_key": pointer_key})
            raise
        return 200, response

    def status(self, project_id: str | None = None, channel: str | None = None) -> dict[str, Any]:
        if project_id is not None:
            project_id = project_value(validate_project_id, project_id)
        if channel is not None:
            channel = validate_channel(channel)
        projects = self.repository.list_projects([project_id] if project_id is not None else None)
        releases = self.repository.list_releases(project_id, channel)
        if project_id is None and channel is not None:
            release_project_ids = {release["project_id"] for release in releases}
            projects = [project for project in projects if project["id"] in release_project_ids]
        return {
            "provider": type(self.store).__name__,
            "prefix": self.prefix,
            "project": project_id,
            "channel": channel,
            "projects": len(projects),
            "releases": len(releases),
            "jobs": self._job_summaries(project_id, channel),
        }

    def _object_heads(self, keys: list[str]) -> dict[str, Mapping[str, Any] | None]:
        """跨渠道共享的对象只检查一次，各发行分别核对自己的预期值。"""
        def read_head(key: str) -> Mapping[str, Any] | None:
            try:
                if isinstance(self.store, S3ObjectStore):
                    return self.store.head_object(key, timeout=2.0)
                return self.store.head_object(key)
            except (ReleaseError, OSError, ValueError, TypeError):
                return None

        unique_keys = dict.fromkeys(keys)
        if not unique_keys:
            return {}
        with ThreadPoolExecutor(max_workers=min(16, len(unique_keys))) as executor:
            return dict(zip(unique_keys, executor.map(read_head, unique_keys), strict=True))

    def _release_objects_verified(
        self, release: Mapping[str, Any], artifacts: list[dict[str, Any]] | None = None,
        heads: Mapping[str, Mapping[str, Any] | None] | None = None,
    ) -> bool:
        if artifacts is None:
            artifacts = self.repository.list_artifacts(release["id"])
        manifest = release["manifest"]
        try:
            self._verify_artifact_index(release, artifacts)
        except ReleaseError:
            return False
        if heads is None:
            heads = self._object_heads([release["manifest_key"], *(item["object_key"] for item in artifacts)])
        body = json_bytes(manifest)
        return (
            self._head_matches(heads.get(release["manifest_key"]), safe_digest(body), len(body))
            and all(self._head_matches(heads.get(item["object_key"]), item["sha256"], item["size"])
                    for item in artifacts)
        )

    def releases(self, project_id: str | None = None, channel: str | None = None, *,
                 verify_objects: bool = True) -> list[dict[str, Any]]:
        if project_id is not None:
            project_id = project_value(validate_project_id, project_id)
        if channel is not None:
            channel = validate_channel(channel)
        records = self.repository.list_releases(project_id, channel)
        if not records:
            return []
        artifacts_by_release = self.repository.list_artifacts_for_releases(release["id"] for release in records)
        release_artifacts = [
            (release, artifacts_by_release.get(release["id"], []))
            for release in records
        ]
        latest_by_scope = {
            (item["project_id"], item["channel"]): item["release_pk"]
            for item in self.repository.list_latest([project_id] if project_id is not None else None, channel)
        }

        head_results = self._object_heads([
            key
            for release, artifacts in release_artifacts
            for key in [release["manifest_key"], *(artifact["object_key"] for artifact in artifacts)]
        ]) if verify_objects else {}

        result = []
        for release, artifacts in release_artifacts:
            item = {
                **self._public_release(release),
                "latest": latest_by_scope.get((release["project_id"], release["channel"])) == release["id"],
                "artifacts": [
                    {
                        "name": artifact["name"],
                        "key": artifact["object_key"],
                        "size": artifact["size"],
                        "sha256": artifact["sha256"],
                    }
                    for artifact in artifacts
                ],
            }
            if verify_objects:
                verified = self._release_objects_verified(release, artifacts, head_results)
                item["objectHeadStatus"] = "verified" if verified else "unverified"
            result.append(item)
        return result

    def _job_summaries(self, project_id: str | None = None, channel: str | None = None) -> dict[str, dict[str, Any]]:
        events = self.repository.list_audit(project_id, limit=500, channel=channel)
        latest: dict[str, Mapping[str, Any] | None] = dict.fromkeys(("validation", "publish", "rollback"))
        for event in events:
            base_type = event["event_type"].removesuffix("_failed")
            if base_type in latest and latest[base_type] is None:
                latest[base_type] = event
                if all(latest.values()):
                    break

        return {name: self._job_summary_from_event(event) for name, event in latest.items()}

    @staticmethod
    def _job_summary_from_event(event: Mapping[str, Any] | None) -> dict[str, Any]:
        details = event.get("details", {}) if event else {}
        return {
            "status": details.get("status") if event else "idle",
            "progress": details.get("progress", 0),
            "jobId": details.get("jobId"),
            "requestId": event.get("request_id") if event else None,
            "updatedAt": event.get("created_at") if event else None,
        }

    @staticmethod
    def _public_release(value: Mapping[str, Any]) -> dict[str, Any]:
        return {key: value[key] for key in ("id", "project_id", "version", "channel", "repository", "tag", "revision", "release_id", "published_at", "digest", "manifest_key", "status") if key in value}
