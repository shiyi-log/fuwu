"""在 API 进程中执行 GitHub 发行同步，持久化任务进度和结果。"""

from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
import json
import os
import secrets
import stat
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, BinaryIO, Mapping

from .errors import ReleaseError
from .github_auth import get_github_authorization_store
from .release_service import ReleaseService
from .runtime_config import release_sync_directory


JOB_ID_LENGTH = 32
TERMINAL_STATUSES = {"succeeded", "failed"}
MAX_COMPLETED_JOBS = 100
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fuwu-release-sync")


def _state_path() -> Path:
    return release_sync_directory() / "jobs.json"


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _job_id(value: str) -> bool:
    return len(value) == JOB_ID_LENGTH and all(char in "0123456789abcdef" for char in value)


def _lock(name: str = "jobs.lock", *, blocking: bool = True) -> BinaryIO:
    path = release_sync_directory() / name
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.parent.lstat()
    if (not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
            or (os.geteuid() == 0 and (info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o700))):
        raise ReleaseError("release_job_unavailable", "release job storage is unavailable", 503)
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    info = os.fstat(descriptor)
    if (not stat.S_ISREG(info.st_mode)
            or (os.geteuid() == 0 and (info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o600))):
        os.close(descriptor)
        raise ReleaseError("release_job_unavailable", "release job storage is unavailable", 503)
    handle = os.fdopen(descriptor, "r+b")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
    except BaseException:
        handle.close()
        raise
    return handle


def _read() -> dict[str, Any]:
    try:
        path = _state_path()
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode):
            raise ReleaseError("release_job_unavailable", "release job storage is unavailable", 503)
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"activeJobId": None, "jobs": {}}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise ReleaseError("release_job_unavailable", "release job storage is unavailable", 503) from None
    if not _protected_storage(_state_path()):
        raise ReleaseError("release_job_unavailable", "release job storage is unavailable", 503)
    if not isinstance(value, dict) or not isinstance(value.get("jobs"), dict):
        raise ReleaseError("release_job_unavailable", "release job storage is unavailable", 503)
    return value


def _write(value: Mapping[str, Any]) -> None:
    jobs = value["jobs"]
    completed = sorted(
        (key for key, job in jobs.items() if job.get("status") in TERMINAL_STATUSES),
        key=lambda key: jobs[key]["updatedAt"],
    )
    for key in completed[:-MAX_COMPLETED_JOBS]:
        del jobs[key]
    path = _state_path()
    fd, temporary = tempfile.mkstemp(prefix="release-sync-", suffix=".json", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
        directory_fd = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temporary)


def _public(job: Mapping[str, Any]) -> dict[str, Any]:
    return {key: job.get(key) for key in (
        "jobId", "status", "progress", "message", "errorCode", "project", "channel",
        "startedAt", "updatedAt", "result",
    )}


def _protected_storage(path: Path) -> bool:
    if os.geteuid() != 0:
        return True
    try:
        parent = path.parent.lstat()
        info = path.lstat()
    except OSError:
        return False
    return (stat.S_ISDIR(parent.st_mode) and parent.st_uid == 0 and stat.S_IMODE(parent.st_mode) == 0o700
            and stat.S_ISREG(info.st_mode) and info.st_uid == 0 and stat.S_IMODE(info.st_mode) == 0o600)


def _reconcile(state: dict[str, Any]) -> bool:
    job_id = state.get("activeJobId")
    job = state["jobs"].get(job_id)
    if not isinstance(job, dict) or job.get("status") not in {"queued", "running"}:
        return False
    # 入队前就会获取执行锁。能重新获得锁，说明上个进程或线程已中断。
    try:
        with _lock("worker.lock", blocking=False):
            job.update({"status": "failed", "progress": 100, "message": "release worker stopped unexpectedly",
                        "errorCode": "release_worker_lost", "updatedAt": _now()})
            state["activeJobId"] = None
            return True
    except BlockingIOError:
        return False


def queue_release_sync(project: str, channel: str, *, actor: str, service: ReleaseService) -> dict[str, Any]:
    job_id = secrets.token_hex(JOB_ID_LENGTH // 2)
    now = _now()
    job = {"jobId": job_id, "status": "queued", "progress": 0, "message": "release sync queued",
           "errorCode": None, "project": project, "channel": channel, "actor": actor,
           "startedAt": None, "updatedAt": now, "result": None}
    with _lock():
        state = _read()
        if _reconcile(state):
            _write(state)
        active_id = state.get("activeJobId")
        active = state.get("jobs", {}).get(active_id) if active_id else None
        if isinstance(active, Mapping) and active.get("status") in {"queued", "running"}:
            if active.get("project") == project and active.get("channel") == channel:
                return _public(active)
            raise ReleaseError("release_sync_in_progress", "another release sync is already running", 409)
        state.setdefault("jobs", {})[job_id] = job
        state["activeJobId"] = job_id
        _write(state)
        try:
            # 锁从入队一直持有到结果落盘，其他进程可读进度但不能重复启动。
            worker_lock = _lock("worker.lock", blocking=False)
            try:
                _executor.submit(_run_worker, job_id, service, worker_lock)
            except BaseException:
                worker_lock.close()
                raise
        except Exception:
            job.update({"status": "failed", "progress": 100, "message": "release worker could not be started",
                        "errorCode": "release_worker_unavailable", "updatedAt": _now()})
            state["activeJobId"] = None
            _write(state)
            raise ReleaseError("release_worker_unavailable", "release worker is unavailable", 503) from None
    return _public(job)


def get_release_sync_job(job_id: str, *, project: str) -> dict[str, Any]:
    if not _job_id(job_id):
        raise ReleaseError("release_job_not_found", "release job was not found", 404)
    with _lock():
        state = _read()
        changed = _reconcile(state)
        job = state.get("jobs", {}).get(job_id)
        if changed:
            _write(state)
    if not isinstance(job, Mapping) or job.get("project") != project:
        raise ReleaseError("release_job_not_found", "release job was not found", 404)
    return _public(job)


def _run_worker(job_id: str, service: ReleaseService, worker_lock: BinaryIO) -> None:
    with worker_lock:
        with _lock():
            state = _read()
            job = state["jobs"].get(job_id)
            if state.get("activeJobId") != job_id or not isinstance(job, dict) or job.get("status") != "queued":
                return
            job.update({"status": "running", "progress": 10, "message": "downloading and validating release",
                        "startedAt": _now(), "updatedAt": _now()})
            _write(state)

        try:
            project = job["project"]
            record = service.repository.get_project(project)
            if not record or not record["active"]:
                raise ReleaseError("project_not_found", "project was not found", 404)
            code, result = service.sync_latest_github_release(
                project, record["repository"], job["channel"], actor=job["actor"], request_id="req-" + job_id,
                github_token=get_github_authorization_store().get_token(),
            )
            job.update(status="succeeded", message="release sync completed", result={"statusCode": code, **result})
        except Exception as error:
            job.update(status="failed", message="release sync failed",
                       errorCode=error.code if isinstance(error, ReleaseError) else "internal_error")

        with _lock():
            state = _read()
            if state.get("activeJobId") != job_id:
                return
            job.update(progress=100, updatedAt=_now())
            state["jobs"][job_id] = job
            state["activeJobId"] = None
            _write(state)
            # 在释放状态锁之前移交执行权，避免下一次入队读到终态却拿不到执行锁。
            worker_lock.close()
