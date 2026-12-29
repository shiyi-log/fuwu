"""SQLite persistence for projects, releases, latest pointers and audit."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from functools import wraps
from pathlib import Path
from typing import Any, Iterable, Mapping, NamedTuple

from .errors import ReleaseError
from .projects import normalize_repository, project_create_values, project_update_values, validate_project_id
from .validation import json_bytes, now_iso, project_value, safe_digest, validate_channel


class RepositoryHistory(NamedTuple):
    releases: list[dict[str, Any]]
    pointers: list[dict[str, Any]]
    artifacts: dict[str, list[dict[str, Any]]]


def release_source_digest(release: Mapping[str, Any]) -> str:
    """Bind an exception to this exact release, never to a whole former repository."""
    return safe_digest(json_bytes({k: release[k] for k in (
        "id", "project_id", "channel", "version", "repository", "digest", "manifest_key", "manifest",
    )}))


_RELEASE_QUERY = (
    "SELECT r.*, b.original_repository, b.source_digest FROM releases r "
    "LEFT JOIN release_source_bindings b ON b.release_pk=r.id"
)


def _serialized(method):
    """Keep reads of source, bindings and audit outside another thread's transaction."""
    @wraps(method)
    def locked(self, *args, **kwargs):
        with self._transaction_lock:
            return method(self, *args, **kwargs)
    return locked


class SQLiteRepository:
    """Repository boundary. Replace this class with MySQL/Redis adapters later."""

    def __init__(self, path: str | Path = ":memory:", *, migrate: bool = True):
        self.path = str(path)
        self._transaction_lock = threading.RLock()
        self._atomic_depth = 0
        # HTTP 线程和部署任务会并发读同一连接，不能复用尚在取行的预编译语句。
        self.conn = sqlite3.connect(self.path, check_same_thread=False, cached_statements=0, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA busy_timeout=30000")
        if migrate:
            self._migrate()

    def _commit(self) -> None:
        if not self._atomic_depth:
            self.conn.commit()

    def probe_database(self, *, timeout: float = 0.1) -> dict[str, Any]:
        started = time.monotonic()
        status = "unavailable"
        try:
            if self.path == ":memory:":
                self.conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
            else:
                uri = Path(self.path).resolve().as_uri() + "?mode=ro"
                connection = sqlite3.connect(uri, uri=True, timeout=timeout)
                try:
                    connection.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
                finally:
                    connection.close()
            status = "healthy"
        except sqlite3.Error:
            pass
        return {"status": status, "latencyMs": max(0, round((time.monotonic() - started) * 1000))}

    @contextmanager
    def atomic(self):
        """Group final release, pointer, audit and idempotency rows locally.

        Object storage is a separate system: callers must compensate its writes
        if this transaction fails. The service serializes mutations per process.
        """
        with self._transaction_lock:
            if self._atomic_depth:
                raise RuntimeError("nested repository transaction")
            self.conn.execute("BEGIN IMMEDIATE")
            self._atomic_depth = 1
            try:
                yield
                self.conn.commit()
            except BaseException:
                self.conn.rollback()
                raise
            finally:
                self._atomic_depth = 0

    def _migrate(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, repository TEXT NOT NULL, created_at TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', public_api TEXT NOT NULL DEFAULT '', build_instructions TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1);
            CREATE TABLE IF NOT EXISTS releases (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, version TEXT NOT NULL, channel TEXT NOT NULL, repository TEXT NOT NULL, tag TEXT NOT NULL, revision TEXT NOT NULL, release_id TEXT NOT NULL, published_at TEXT NOT NULL, digest TEXT NOT NULL, manifest_key TEXT NOT NULL, status TEXT NOT NULL, manifest_json TEXT NOT NULL, UNIQUE(project_id, version, channel), FOREIGN KEY(project_id) REFERENCES projects(id));
            CREATE TABLE IF NOT EXISTS release_source_bindings (
                release_pk TEXT PRIMARY KEY NOT NULL REFERENCES releases(id),
                original_repository TEXT NOT NULL,
                source_digest TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS releases_by_project_channel_published
                ON releases(project_id, channel, published_at DESC, version);
            CREATE TABLE IF NOT EXISTS artifacts (release_id TEXT NOT NULL, name TEXT NOT NULL, object_key TEXT NOT NULL, size INTEGER NOT NULL, sha256 TEXT NOT NULL, PRIMARY KEY(release_id, name), FOREIGN KEY(release_id) REFERENCES releases(id));
            CREATE TABLE IF NOT EXISTS latest (project_id TEXT NOT NULL, channel TEXT NOT NULL, release_pk TEXT NOT NULL, version TEXT NOT NULL, digest TEXT NOT NULL, pointer_key TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY(project_id, channel), FOREIGN KEY(release_pk) REFERENCES releases(id));
            CREATE TABLE IF NOT EXISTS audit (id INTEGER PRIMARY KEY AUTOINCREMENT, event_type TEXT NOT NULL, project_id TEXT, version TEXT, channel TEXT, actor TEXT NOT NULL, request_id TEXT NOT NULL, details_json TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS audit_by_project_channel_id
                ON audit(project_id, channel, id DESC);
            CREATE INDEX IF NOT EXISTS audit_by_channel_id
                ON audit(channel, id DESC);
            CREATE TABLE IF NOT EXISTS idempotency (request_id TEXT PRIMARY KEY, operation TEXT NOT NULL, status_code INTEGER NOT NULL, response_json TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS deployment_jobs (
                job_id TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL,
                project_id TEXT NOT NULL REFERENCES projects(id), target_id TEXT NOT NULL,
                status TEXT NOT NULL, job_json TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS deployments_by_project ON deployment_jobs(project_id);
            CREATE UNIQUE INDEX IF NOT EXISTS deployments_active_target
                ON deployment_jobs(target_id) WHERE status IN ('queued', 'running');
            CREATE TABLE IF NOT EXISTS deployment_records (
                job_id TEXT PRIMARY KEY,
                deployment_date TEXT NOT NULL,
                project_id TEXT NOT NULL REFERENCES projects(id),
                channel TEXT NOT NULL,
                version TEXT NOT NULL,
                artifact TEXT NOT NULL,
                target_id TEXT NOT NULL,
                target_name TEXT NOT NULL,
                status TEXT NOT NULL,
                progress INTEGER NOT NULL,
                message TEXT NOT NULL,
                error_code TEXT,
                sha256 TEXT NOT NULL,
                size INTEGER NOT NULL,
                actor TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS deployment_records_by_date
                ON deployment_records(deployment_date, channel, project_id);
            CREATE INDEX IF NOT EXISTS deployment_records_by_project
                ON deployment_records(project_id, deployment_date);
            CREATE TABLE IF NOT EXISTS manual_deployment_records (
                record_id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
                channel TEXT NOT NULL, version TEXT NOT NULL, deployed_at TEXT NOT NULL,
                target_name TEXT NOT NULL, artifact TEXT NOT NULL, sha256 TEXT NOT NULL,
                actor TEXT NOT NULL, created_at TEXT NOT NULL,
                UNIQUE(project_id, channel, version, target_name, deployed_at)
            );
            CREATE TABLE IF NOT EXISTS installation_jobs (
                job_id TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL, fingerprint TEXT NOT NULL,
                project_id TEXT NOT NULL REFERENCES projects(id), machine TEXT NOT NULL,
                creating_in TEXT, creation_plan TEXT UNIQUE,
                status TEXT NOT NULL, job_json TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS installs_by_project ON installation_jobs(project_id);
            CREATE UNIQUE INDEX IF NOT EXISTS installs_per_machine_project
                ON installation_jobs(machine,project_id) WHERE status IN ('queued','running','succeeded');
            CREATE UNIQUE INDEX IF NOT EXISTS installs_active_region
                ON installation_jobs(creating_in) WHERE status IN ('queued','running');
            CREATE UNIQUE INDEX IF NOT EXISTS installs_active_machine
                ON installation_jobs(machine) WHERE status IN ('queued','running');
            CREATE TABLE IF NOT EXISTS lightsail_targets (
                id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
                channel TEXT NOT NULL, account_key TEXT NOT NULL, region TEXT NOT NULL,
                instance_ref TEXT NOT NULL, profile_id TEXT NOT NULL, host TEXT NOT NULL, name TEXT NOT NULL,
                UNIQUE(project_id, channel, instance_ref), UNIQUE(project_id, channel, host)
            );
            """
        )
        project_columns = {row["name"] for row in self.conn.execute("PRAGMA table_info(projects)")}
        for name, definition in (
            ("description", "TEXT NOT NULL DEFAULT ''"),
            ("public_api", "TEXT NOT NULL DEFAULT ''"),
            ("build_instructions", "TEXT NOT NULL DEFAULT ''"),
            ("active", "INTEGER NOT NULL DEFAULT 1"),
        ):
            if name not in project_columns:
                self.conn.execute(f"ALTER TABLE projects ADD COLUMN {name} {definition}")
        idempotency_columns = {row["name"] for row in self.conn.execute("PRAGMA table_info(idempotency)")}
        for name in ("project_id", "channel", "actor", "fingerprint"):
            if name not in idempotency_columns:
                self.conn.execute(f"ALTER TABLE idempotency ADD COLUMN {name} TEXT")
        self._backfill_deployment_records()
        self._commit()

    @staticmethod
    def _deployment_record_values(job: Mapping[str, Any]) -> tuple[Any, ...] | None:
        required = (
            "jobId", "project", "channel", "version", "artifact", "targetId", "targetName",
            "status", "progress", "message", "sha256", "size", "actor", "createdAt", "updatedAt",
        )
        if any(key not in job for key in required):
            return None
        updated_at = str(job["updatedAt"])
        deployment_date = updated_at[:10]
        if len(deployment_date) != 10 or deployment_date[4] != "-" or deployment_date[7] != "-":
            deployment_date = str(job["createdAt"])[:10]
        return (
            str(job["jobId"]), deployment_date, str(job["project"]), str(job["channel"]),
            str(job["version"]), str(job["artifact"]), str(job["targetId"]), str(job["targetName"]),
            str(job["status"]), int(job["progress"]), str(job["message"]), job.get("errorCode"),
            str(job["sha256"]), int(job["size"]), str(job["actor"]), str(job["createdAt"]), updated_at,
        )

    def _upsert_deployment_record(self, job: Mapping[str, Any]) -> None:
        values = self._deployment_record_values(job)
        if values is None:
            return
        self.conn.execute(
            "INSERT INTO deployment_records(job_id,deployment_date,project_id,channel,version,artifact,target_id,target_name,status,progress,message,error_code,sha256,size,actor,created_at,updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(job_id) DO UPDATE SET deployment_date=excluded.deployment_date,project_id=excluded.project_id,channel=excluded.channel,version=excluded.version,artifact=excluded.artifact,target_id=excluded.target_id,target_name=excluded.target_name,status=excluded.status,progress=excluded.progress,message=excluded.message,error_code=excluded.error_code,sha256=excluded.sha256,size=excluded.size,actor=excluded.actor,created_at=excluded.created_at,updated_at=excluded.updated_at",
            values,
        )

    def _backfill_deployment_records(self) -> None:
        rows = self.conn.execute("SELECT job_json FROM deployment_jobs")
        for row in rows:
            try:
                job = json.loads(row["job_json"])
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
            if isinstance(job, Mapping):
                self._upsert_deployment_record(job)

    def ensure_project(self, project_id: str, *, name: str | None = None, repository: str = "") -> dict[str, Any]:
        project_id = project_value(validate_project_id, project_id)
        normalized_repository = project_value(normalize_repository, repository)
        row = self.get_project(project_id)
        if row:
            if not row["active"]:
                raise ReleaseError("project_inactive", "project is inactive", 403)
            if project_value(normalize_repository, row["repository"]) != normalized_repository:
                raise ReleaseError("project_repository_mismatch", "repository does not match registered project", 409)
            return row
        # Legacy automation can still register on its first validated publish.
        return self.create_project({"id": project_id, "name": name or project_id, "repository": normalized_repository})

    @staticmethod
    def _project_dict(row: sqlite3.Row) -> dict[str, Any]:
        result = dict(row)
        result["active"] = bool(result["active"])
        return result

    @_serialized
    def get_project(self, project_id: str) -> dict[str, Any] | None:
        project_id = project_value(validate_project_id, project_id)
        row = self.conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        return self._project_dict(row) if row else None

    def create_project(self, request: Mapping[str, Any]) -> dict[str, Any]:
        value = project_value(project_create_values, request)
        if self.get_project(value["id"]):
            raise ReleaseError("project_conflict", "project already exists", 409)
        value.update({"created_at": now_iso(), "active": True})
        try:
            self.conn.execute("INSERT INTO projects(id,name,repository,created_at,description,public_api,build_instructions,active) VALUES (:id,:name,:repository,:created_at,:description,:public_api,:build_instructions,:active)", value)
            self._commit()
        except sqlite3.IntegrityError:
            if not self._atomic_depth:
                self.conn.rollback()
            raise ReleaseError("project_conflict", "project already exists", 409) from None
        return value

    def update_project(self, project_id: str, request: Mapping[str, Any]) -> dict[str, Any]:
        project_id = project_value(validate_project_id, project_id)
        changes = project_value(project_update_values, request)
        if self.get_project(project_id) is None:
            raise ReleaseError("project_not_found", "project was not found", 404)
        assignments = ",".join(name + "=?" for name in changes)
        self.conn.execute("UPDATE projects SET " + assignments + " WHERE id=?", [*changes.values(), project_id])
        self._commit()
        return self.get_project(project_id)

    def migration_target(self, project_id: str, from_repository: str, to_repository: str) -> tuple[dict[str, Any], str]:
        source = project_value(normalize_repository, from_repository)
        target = project_value(normalize_repository, to_repository)
        project = self.get_project(project_id)
        if project is None:
            raise ReleaseError("project_not_found", "project was not found", 404)
        if project_value(normalize_repository, project["repository"]) != source:
            raise ReleaseError("project_repository_mismatch", "repository does not match registered project", 409)
        # Older builds could persist repeated ".GIT" suffixes. Collapse those
        # aliases only for conflict detection, never for accepting new input.
        others = self.conn.execute("SELECT repository FROM projects WHERE id<>?", (project_id,))
        for row in others:
            stored = row["repository"]
            while stored.lower().endswith(".git.git"):
                stored = stored[:-4]
            if project_value(normalize_repository, stored) == target:
                raise ReleaseError("project_repository_conflict", "repository is already registered to another project", 409)
        return project, target

    def repository_history(self, project_id: str) -> RepositoryHistory:
        releases = self.list_releases(project_id)
        pointers = self.conn.execute("SELECT * FROM latest WHERE project_id=? ORDER BY channel", (project_id,))
        artifacts = self.list_artifacts_for_releases(r["id"] for r in releases)
        return RepositoryHistory(releases, [dict(row) for row in pointers], artifacts)

    @_serialized
    def migrate_project_repository(
        self, project_id: str, from_repository: str, to_repository: str,
        *, verified: RepositoryHistory | None = None,
    ) -> dict[str, Any]:
        """Recheck the preflight snapshot under the same write transaction as the audit."""
        if not self._atomic_depth:
            raise RuntimeError("repository migration requires a transaction")
        project, target = self.migration_target(project_id, from_repository, to_repository)
        if verified is None:
            if self.conn.execute(
                "SELECT 1 FROM releases WHERE project_id=? UNION ALL SELECT 1 FROM latest WHERE project_id=? LIMIT 1",
                (project_id, project_id),
            ).fetchone():
                raise ReleaseError("project_repository_migration_conflict", "project has release history", 409)
        else:
            # Python treats 1, 1.0 and True as equal. A manifest digest does not.
            current = self.repository_history(project_id)
            if verified != current or any(
                json_bytes(before["manifest"]) != json_bytes(after["manifest"])
                for before, after in zip(verified.releases, current.releases, strict=True)
            ):
                raise ReleaseError("project_repository_migration_conflict", "release history changed", 409)
            self.conn.executemany(
                "INSERT INTO release_source_bindings(release_pk, original_repository, source_digest) VALUES(?,?,?)",
                ((r["id"], project_value(normalize_repository, r["repository"]), release_source_digest(r))
                 for r in verified.releases if r["original_repository"] is None),
            )
        if project_value(normalize_repository, project["repository"]) != target:
            self.conn.execute("UPDATE projects SET repository=? WHERE id=?", (target, project_id))
        return self.get_project(project_id)

    @_serialized
    def list_projects(self, project_ids: Iterable[str] | None = None) -> list[dict[str, Any]]:
        if project_ids is None:
            rows = self.conn.execute("SELECT * FROM projects ORDER BY id")
        else:
            ids = sorted({project_value(validate_project_id, project_id) for project_id in project_ids})
            if not ids:
                return []
            rows = self.conn.execute("SELECT * FROM projects WHERE id IN (" + ",".join("?" for _ in ids) + ") ORDER BY id", ids)
        return [self._project_dict(row) for row in rows]

    @_serialized
    def get_release(self, project_id: str, version: str, channel: str) -> dict[str, Any] | None:
        row = self.conn.execute(_RELEASE_QUERY + " WHERE project_id=? AND version=? AND channel=?", (project_id, version, channel)).fetchone()
        return self._release_dict(row) if row else None

    @_serialized
    def get_release_by_id(self, release_pk: str) -> dict[str, Any] | None:
        row = self.conn.execute(_RELEASE_QUERY + " WHERE r.id=?", (release_pk,)).fetchone()
        return self._release_dict(row) if row else None

    def save_release(self, value: Mapping[str, Any], artifacts: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
        self.conn.execute("INSERT INTO releases VALUES (:id,:project_id,:version,:channel,:repository,:tag,:revision,:release_id,:published_at,:digest,:manifest_key,:status,:manifest_json)", value)
        for artifact in artifacts:
            self.conn.execute("INSERT INTO artifacts VALUES (:release_id,:name,:object_key,:size,:sha256)", artifact)
        self._commit()
        return dict(value)

    def update_release_status(self, release_pk: str, status: str) -> None:
        self.conn.execute("UPDATE releases SET status=? WHERE id=?", (status, release_pk))
        self._commit()

    def set_latest(self, value: Mapping[str, Any]) -> None:
        self.conn.execute("INSERT INTO latest(project_id,channel,release_pk,version,digest,pointer_key,updated_at) VALUES (:project_id,:channel,:release_pk,:version,:digest,:pointer_key,:updated_at) ON CONFLICT(project_id,channel) DO UPDATE SET release_pk=excluded.release_pk,version=excluded.version,digest=excluded.digest,pointer_key=excluded.pointer_key,updated_at=excluded.updated_at", value)
        self._commit()

    def get_latest(self, project_id: str, channel: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM latest WHERE project_id=? AND channel=?", (project_id, channel)).fetchone()
        return dict(row) if row else None

    def list_latest(self, project_ids: Iterable[str] | None = None, channel: str | None = None) -> list[dict[str, Any]]:
        """按发行列表的项目和渠道范围一次读取指针。"""
        predicates: list[str] = []
        args: list[Any] = []
        if project_ids is not None:
            ids = sorted({project_value(validate_project_id, project_id) for project_id in project_ids})
            if not ids:
                return []
            predicates.append("project_id IN (" + ",".join("?" for _ in ids) + ")")
            args.extend(ids)
        if channel is not None:
            predicates.append("channel=?")
            args.append(validate_channel(channel))
        where = " WHERE " + " AND ".join(predicates) if predicates else ""
        rows = self.conn.execute("SELECT project_id, channel, release_pk FROM latest" + where, args)
        return [dict(row) for row in rows]

    def has_releases_or_pointers(self) -> bool:
        """存储目标全局共用，只检查是否有记录，不加载各项目的发行清单。"""
        row = self.conn.execute(
            "SELECT EXISTS(SELECT 1 FROM releases) OR EXISTS(SELECT 1 FROM latest)"
        ).fetchone()
        return bool(row[0])

    def list_published_versions(self, project_id: str, channel: str) -> list[str]:
        rows = self.conn.execute(
            "SELECT version FROM releases WHERE project_id=? AND channel=? AND status='published'",
            (project_id, channel),
        )
        return [row["version"] for row in rows]

    @_serialized
    def list_releases(self, project_id: str | None = None, channel: str | None = None) -> list[dict[str, Any]]:
        query = _RELEASE_QUERY
        args: list[Any] = []
        where = []
        if project_id:
            where.append("project_id=?"); args.append(project_id)
        if channel:
            where.append("channel=?"); args.append(channel)
        if where:
            query += " WHERE " + " AND ".join(where)
        query += " ORDER BY published_at DESC"
        if project_id:
            # 同一时间发布的记录保留原项目唯一索引的顺序，避免按随机发行 ID 排列。
            query += ", version, channel"
        return [self._release_dict(row) for row in self.conn.execute(query, args)]

    def list_artifacts(self, release_id: str) -> list[dict[str, Any]]:
        return [dict(row) for row in self.conn.execute("SELECT * FROM artifacts WHERE release_id=? ORDER BY name", (release_id,))]

    def list_artifacts_for_releases(self, release_ids: Iterable[str]) -> dict[str, list[dict[str, Any]]]:
        """分批查询制品，各版本内仍按文件名排序。"""
        ids = sorted({str(release_id) for release_id in release_ids})
        if not ids:
            return {}
        artifacts = {release_id: [] for release_id in ids}
        # 为发行历史较长的项目限制单条 SQL 的参数数量。
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            rows = self.conn.execute(
                "SELECT * FROM artifacts WHERE release_id IN (" + ",".join("?" for _ in chunk) + ") "
                "ORDER BY release_id, name",
                chunk,
            )
            for row in rows:
                artifacts[row["release_id"]].append(dict(row))
        return artifacts

    def deployment_by_request(self, request_id: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT job_json FROM deployment_jobs WHERE request_id=?", (request_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def lightsail_targets(self, project: str, target_id: str | None = None) -> list[dict[str, str]]:
        rows = self.conn.execute(
            "SELECT id, project_id AS project, channel, account_key AS accountKey, region, "
            "instance_ref AS instanceRef, profile_id AS profileId, host, name FROM lightsail_targets "
            "WHERE project_id=? AND (? IS NULL OR id=?) ORDER BY rowid",
            (project, target_id, target_id),
        )
        return [dict(row) for row in rows]

    def add_lightsail_target(self, target: Mapping[str, str]) -> None:
        self.conn.execute(
            "INSERT INTO lightsail_targets(id,project_id,channel,account_key,region,instance_ref,profile_id,host,name) "
            "VALUES(:id,:project,:channel,:accountKey,:region,:instanceRef,:profileId,:host,:name)", target,
        )
        self._commit()

    def remove_lightsail_target(self, project: str, target_id: str) -> None:
        self.conn.execute("DELETE FROM lightsail_targets WHERE project_id=? AND id=?", (project, target_id))
        self._commit()

    def active_deployment(self, target_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT job_json FROM deployment_jobs WHERE target_id=? AND status IN ('queued', 'running')",
            (target_id,),
        ).fetchone()
        return json.loads(row[0]) if row else None

    def list_deployments(self, project: str, job_id: str | None = None) -> list[dict[str, Any]]:
        if job_id:
            rows = self.conn.execute(
                "SELECT job_json FROM deployment_jobs WHERE project_id=? AND job_id=?", (project, job_id),
            )
        else:
            rows = self.conn.execute(
                "SELECT job_json FROM deployment_jobs WHERE project_id=? "
                "ORDER BY status IN ('queued', 'running') DESC, rowid DESC LIMIT 50", (project,),
            )
        return [json.loads(row[0]) for row in rows]

    def save_deployment(self, job: Mapping[str, Any], *, request_id: str | None = None) -> None:
        data = json.dumps(job, ensure_ascii=False)
        if request_id is not None:
            self.conn.execute(
                "INSERT INTO deployment_jobs(job_id,request_id,project_id,target_id,status,job_json) VALUES (?,?,?,?,?,?)",
                (job["jobId"], request_id, job["project"], job["targetId"], job["status"], data),
            )
        else:
            cursor = self.conn.execute(
                "UPDATE deployment_jobs SET status=?,job_json=? WHERE job_id=? AND status IN ('queued', 'running')",
                (job["status"], data, job["jobId"]),
            )
            if cursor.rowcount != 1:
                raise ReleaseError("deployment_inactive", "deployment is no longer active", 409)
        self._upsert_deployment_record(job)
        if job["status"] != "running":
            self.audit_event(
                "deploy", project_id=job["project"], version=job["version"], channel=job["channel"],
                actor=job["actor"], request_id="deploy-" + job["jobId"],
                details={key: job[key] for key in ("jobId", "artifact", "sha256", "status", "progress", "errorCode")},
            )
        self._commit()

    def insert_manual_deployment(self, record: Mapping[str, Any]) -> None:
        cursor = self.conn.execute(
            "INSERT INTO manual_deployment_records(record_id,project_id,channel,version,deployed_at,"
            "target_name,artifact,sha256,actor,created_at) "
            "VALUES (:jobId,:project,:channel,:version,:deployedAt,:targetName,:artifact,:sha256,:actor,:createdAt) "
            "ON CONFLICT(project_id,channel,version,target_name,deployed_at) DO NOTHING", record,
        )
        if cursor.rowcount != 1:
            raise ReleaseError("deployment_record_exists", "deployment record already exists", 409)
        self._commit()

    def list_deployment_records(
        self,
        project_ids: Iterable[str] | None = None,
        *,
        project: str | None = None,
        channel: str = "beta",
        date_from: str | None = None,
        date_to: str | None = None,
        status: str | None = None,
        include_manual: bool = False,
    ) -> list[dict[str, Any]]:
        predicates: list[str] = ["channel=?"]
        args: list[Any] = [validate_channel(channel)]
        if project is not None:
            predicates.append("project_id=?")
            args.append(project_value(validate_project_id, project))
        elif project_ids is not None:
            ids = sorted({project_value(validate_project_id, value) for value in project_ids})
            if not ids:
                return []
            predicates.append("project_id IN (" + ",".join("?" for _ in ids) + ")")
            args.extend(ids)
        if date_from is not None:
            predicates.append("deployment_date>=?")
            args.append(date_from)
        if date_to is not None:
            predicates.append("deployment_date<=?")
            args.append(date_to)
        if status is not None:
            predicates.append("status=?")
            args.append(status)
        # 旧客户端仅理解自动任务，只有显式请求时才合并手工登记并标识来源。
        source = "deployment_records"
        extra = ""
        order = "updated_at"
        if include_manual:
            source = """(
                SELECT job_id, deployment_date, project_id, channel, version, artifact, target_id,
                       target_name, status, progress, message, error_code, sha256, size, actor,
                       created_at, updated_at, 'automatic' AS source, updated_at AS deployed_at
                  FROM deployment_records
                UNION ALL
                SELECT record_id, substr(deployed_at,1,10), project_id, channel, version, artifact, '',
                       target_name, 'succeeded', 100, '手工补登记，未经自动部署核验', NULL, sha256, NULL,
                       actor, created_at, created_at, 'manual', deployed_at
                  FROM manual_deployment_records
            )"""
            extra = ",source,deployed_at AS deployedAt"
            order = "deployed_at"
        rows = self.conn.execute(
            "SELECT job_id AS jobId, deployment_date AS deploymentDate, project_id AS project, channel, version, artifact, "
            "target_id AS targetId, target_name AS targetName, status, progress, message, error_code AS errorCode, "
            "sha256, size, actor, created_at AS createdAt, updated_at AS updatedAt" + extra +
            " FROM " + source + " WHERE " + " AND ".join(predicates) +
            " ORDER BY deployment_date DESC, " + order + " DESC, job_id DESC",
            args,
        )
        return [dict(row) for row in rows]

    @_serialized
    def list_audit(self, project_id: str | None = None, limit: int = 100, channel: str | None = None) -> list[dict[str, Any]]:
        predicates, args = [], []
        if project_id is not None:
            predicates.append("project_id=?")
            args.append(project_value(validate_project_id, project_id))
        if channel is not None:
            predicates.append("channel=?")
            args.append(validate_channel(channel))
        where = " WHERE " + " AND ".join(predicates) if predicates else ""
        rows = self.conn.execute("SELECT * FROM audit" + where + " ORDER BY id DESC LIMIT ?", [*args, min(max(limit, 1), 500)])
        output = []
        for row in rows:
            item = dict(row)
            item["details"] = json.loads(item.pop("details_json"))
            output.append(item)
        return output

    @_serialized
    def audit_event(self, event_type: str, *, project_id: str | None, version: str | None, channel: str | None, actor: str, request_id: str, details: Mapping[str, Any]) -> None:
        # Details are intentionally supplied by the service after sensitive fields have been removed.
        self.conn.execute("INSERT INTO audit(event_type,project_id,version,channel,actor,request_id,details_json,created_at) VALUES (?,?,?,?,?,?,?,?)", (event_type, project_id, version, channel, actor, request_id, json.dumps(details, sort_keys=True), now_iso()))
        self._commit()

    def idempotency_get(self, request_id: str, *, operation: str | None = None, project_id: str | None = None, channel: str | None = None, actor: str | None = None, fingerprint: str | None = None) -> tuple[int, dict[str, Any]] | None:
        row = self.conn.execute("SELECT * FROM idempotency WHERE request_id=?", (request_id,)).fetchone()
        if row and operation is not None:
            expected = {"operation": operation, "project_id": project_id, "channel": channel, "actor": actor, "fingerprint": fingerprint}
            if any(row[key] != value for key, value in expected.items()):
                raise ReleaseError("idempotency_conflict", "request identifier is already bound to a different operation", 409)
        return (int(row["status_code"]), json.loads(row["response_json"])) if row else None

    def idempotency_put(self, request_id: str, operation: str, status_code: int, response: Mapping[str, Any], *, project_id: str | None = None, channel: str | None = None, actor: str | None = None, fingerprint: str | None = None) -> None:
        self.conn.execute("INSERT INTO idempotency(request_id,operation,status_code,response_json,created_at,project_id,channel,actor,fingerprint) VALUES (?,?,?,?,?,?,?,?,?)", (request_id, operation, status_code, json.dumps(response, sort_keys=True), now_iso(), project_id, channel, actor, fingerprint))
        self._commit()

    @staticmethod
    def _release_dict(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["manifest"] = json.loads(item.pop("manifest_json"))
        return item
