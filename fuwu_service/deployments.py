"""按服务器目标串行部署已发布制品，任务状态与审计持久化在发行数据库。"""

from __future__ import annotations

import hashlib
import re
import secrets
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from typing import Any, BinaryIO, Mapping

from .errors import ReleaseError
from .job_locks import acquire_job_lock
from .projects import validate_project_id
from .release_service import ReleaseService
from .repository import SQLiteRepository
from .ssh_deploy import DeployTarget, load_targets, send_artifact, validate_artifact_name
from .validation import now_iso, project_value, validate_channel, validate_version

_executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="fuwu-ssh-deploy")
_FIELDS = {"project", "channel", "version", "artifact", "targetId", "requestId"}
_ERRORS = {
    "deploy_worker_lost": "部署进程已中断，远端状态未确认，请先核实服务器。",
    "deploy_worker_unavailable": "部署任务未能启动。",
    "deploy_target_changed": "部署目标配置已变更，请重新选择服务器。",
    "invalid_deploy_config": "部署目标配置不可用，请检查服务端配置和文件权限。",
    "project_not_found": "项目已停用或不存在。",
    "release_not_found": "所选发行已不可用。",
    "invalid_deploy_artifact": "所选制品已不可用。",
    "storage_verification_failed": "发行清单或制品校验失败，已停止部署。",
    "deploy_download_failed": "读取或暂存制品失败，请检查存储和本机磁盘。",
    "deploy_ssh_unavailable": "无法启动 SSH 客户端。",
    "deploy_ssh_failed": "SSH 连接失败或未收到成功回执，请先核实服务器。",
    "deploy_ssh_timeout": "SSH 传输或执行超时，远端状态未确认，请先核实服务器。",
    "deploy_arguments_rejected": "目标机接收器拒绝了部署参数。",
    "deploy_target_busy": "目标机上已有同项目部署正在执行。",
    "deploy_artifact_mismatch": "目标机制品校验失败，未执行部署脚本。",
    "deploy_receiver_unavailable": "目标机接收器或项目部署脚本不可用。",
    "deploy_hook_failed": "项目部署脚本报告失败，请核实服务器上的版本和服务状态。",
    "deploy_hook_timeout": "项目部署脚本超时，请核实服务器上的版本和服务状态。",
    "deploy_failed": "部署异常中断，请先核实服务器。",
}


@contextmanager
def _repository(service: ReleaseService):
    # 后台进度写入不可复用正在发布的事务。内存仓库只在本地使用，短事务单独加锁。
    if service.repository.path == ":memory:":
        with service._mutation_lock:
            yield service.repository
    else:
        repo = SQLiteRepository(service.repository.path, migrate=False)
        with closing(repo.conn):
            yield repo


def deployment_targets(service: ReleaseService, project: str) -> list[dict[str, str]]:
    registered = service.repository.get_project(project)
    if not registered or not registered["active"]:
        raise ReleaseError("project_not_found", "project was not found", 404)
    return [target.public() for target in load_targets() if target.project == project]


def _target(job: Mapping[str, Any]) -> DeployTarget:
    for target in load_targets():
        if (target.id, target.project, target.channel) == (job["targetId"], job["project"], job["channel"]):
            return target
    raise ReleaseError("deploy_target_changed", "deployment target is unavailable", 409)


def _target_lock(target_id: str) -> BinaryIO:
    return acquire_job_lock("deploy-" + project_value(validate_project_id, target_id) + ".lock", blocking=False)


def _fail(job: dict[str, Any], code: str) -> None:
    job.update(status="failed", progress=100, errorCode=code, message=_ERRORS[code], updatedAt=now_iso())


def _reconcile(repo: SQLiteRepository, job: dict[str, Any]) -> dict[str, Any]:
    if job["status"] not in {"queued", "running"}:
        return job
    try:
        # 只有执行锁已释放且数据库仍显示未完成，才认定上个进程中断。绝不自动重发。
        with _target_lock(job["targetId"]):
            current = repo.list_deployments(job["project"], job["jobId"])[0]
            if current["status"] in {"queued", "running"}:
                _fail(current, "deploy_worker_lost")
                repo.save_deployment(current)
            return current
    except BlockingIOError:
        return job


def list_deployments(service: ReleaseService, project: str, job_id: str | None = None) -> list[dict[str, Any]]:
    with _repository(service) as repo:
        jobs = repo.list_deployments(project, job_id)
        if job_id and not jobs:
            raise ReleaseError("deployment_not_found", "deployment was not found", 404)
        if any(job["status"] in {"queued", "running"} for job in jobs):
            with repo.atomic():
                return [_reconcile(repo, job) for job in jobs]
        return jobs


def _artifact(service: ReleaseService, job: Mapping[str, Any], *, verify: bool = False) -> dict[str, Any]:
    artifact = service.deployment_artifact(job["project"], job["channel"], job["version"], job["artifact"],
                                           verify_storage=verify)
    if "sha256" in job and (artifact["sha256"], artifact["size"]) != (job["sha256"], job["size"]):
        raise ReleaseError("storage_verification_failed", "artifact changed", 502)
    return artifact


def queue_deployment(service: ReleaseService, body: Mapping[str, Any], *, actor: str) -> dict[str, Any]:
    if (set(body) != _FIELDS or not isinstance(body["requestId"], str) or not isinstance(body["targetId"], str)
            or not re.fullmatch(r"[0-9a-f]{32}", body["requestId"])):
        raise ReleaseError("invalid_deployment_request", "deployment request is invalid", 422)
    validate_channel(body["channel"])
    validate_version(body["version"])
    validate_artifact_name(body["artifact"])
    project_value(validate_project_id, body["project"])
    fields = {key: body[key] for key in _FIELDS - {"requestId"}}
    request_id = body["requestId"]
    worker_lock = None
    try:
        with _repository(service) as repo, repo.atomic():
            previous = repo.deployment_by_request(request_id)
            if previous:
                if previous["actor"] != actor or any(previous[key] != value for key, value in fields.items()):
                    raise ReleaseError("idempotency_conflict", "request identifier is already bound", 409)
                return _reconcile(repo, previous)
            target = _target(fields)
            artifact = _artifact(service, fields)
            try:
                worker_lock = _target_lock(target.id)
            except BlockingIOError:
                raise ReleaseError("deploy_target_busy", "deployment target is busy", 409) from None
            previous = repo.active_deployment(target.id)
            if previous:
                _fail(previous, "deploy_worker_lost")
                repo.save_deployment(previous)
            now = now_iso()
            job = {
                **fields, "jobId": secrets.token_hex(16), "targetName": target.name, "actor": actor,
                "sha256": artifact["sha256"], "size": artifact["size"], "createdAt": now, "updatedAt": now,
                "status": "queued", "progress": 0, "message": "等待部署", "errorCode": None,
            }
            repo.save_deployment(job, request_id=request_id)

        # 提交成功后才把目标锁移交给工作线程，避免重试或并发进程重复发送。
        try:
            _executor.submit(_run, service, job.copy(), target, worker_lock)
            worker_lock = None
        except RuntimeError:
            _fail(job, "deploy_worker_unavailable")
            _persist(service, job)
            raise ReleaseError("deploy_worker_unavailable", "deployment worker is unavailable", 503) from None
        return job
    finally:
        if worker_lock is not None:
            worker_lock.close()


def _persist(service: ReleaseService, job: dict[str, Any]) -> None:
    with _repository(service) as repo, repo.atomic():
        repo.save_deployment(job)


def _stage(service: ReleaseService, job: dict[str, Any], destination: BinaryIO) -> None:
    descriptor = _artifact(service, job, verify=True)
    checksum = hashlib.sha256()
    remaining = job["size"]
    with closing(service.open_public_download(descriptor)) as source:
        while remaining:
            chunk = source.read(min(1024 * 1024, remaining))
            if not chunk:
                break
            checksum.update(chunk)
            destination.write(chunk)
            remaining -= len(chunk)
            # 每完成五分之一更新一次，避免大制品逐块占用数据库写锁。
            received = job["size"] - remaining
            progress = 10 + 10 * (received * 5 // job["size"])
            if remaining and progress > job["progress"]:
                percent = received * 100 // job["size"]
                job.update(progress=progress, message=f"已读取制品的 {percent}%，正在校验 SHA-256", updatedAt=now_iso())
                _persist(service, job)
        if remaining or source.read(1) or checksum.hexdigest() != job["sha256"]:
            raise ReleaseError("storage_verification_failed", "artifact verification failed", 502)
    destination.seek(0)


def _run(service: ReleaseService, job: dict[str, Any], target: DeployTarget, worker_lock: BinaryIO) -> None:
    with worker_lock:
        try:
            job.update(status="running", progress=10, message="正在校验发行清单并下载制品", updatedAt=now_iso())
            _persist(service, job)
            with tempfile.TemporaryFile(dir=service.staging_dir) as source:
                _stage(service, job, source)
                # 传输前再确认项目、发行和目标仍有效，配置变更不能使任务转投另一台服务器。
                if _target(job) != target:
                    raise ReleaseError("deploy_target_changed", "deployment target changed", 409)
                _artifact(service, job)
                job.update(progress=60, message="制品校验通过，正在通过 SSH 传输并等待部署结果", updatedAt=now_iso())
                _persist(service, job)
                send_artifact(target, source, version=job["version"], artifact=job["artifact"],
                              sha256=job["sha256"], size=job["size"])
            job.update(status="succeeded", progress=100, message="目标机已确认项目部署脚本执行成功", updatedAt=now_iso())
        except ReleaseError as error:
            _fail(job, error.code if error.code in _ERRORS else "deploy_download_failed")
        except Exception:
            _fail(job, "deploy_download_failed" if job["progress"] < 60 else "deploy_failed")
        _persist(service, job)
