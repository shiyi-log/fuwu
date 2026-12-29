"""按服务器目标串行部署已发布制品，任务状态与审计持久化在发行数据库。"""

from __future__ import annotations

import hashlib
import re
import secrets
import tempfile
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import ExitStack, closing, contextmanager
from datetime import datetime, timezone
from typing import Any, BinaryIO, Mapping

from . import aws_accounts, managed_servers
from .errors import ReleaseError
from .job_locks import acquire_job_lock, machine_lock
from .projects import validate_project_id
from .release_service import ReleaseService
from .repository import SQLiteRepository
from .ssh_deploy import (
    DeployTarget, bind_profile, deployment_profiles, load_targets, login_ready, send_artifact, validate_artifact_name,
)
from .validation import json_bytes, now_iso, project_value, safe_digest, validate_channel, validate_version

_executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="fuwu-ssh-deploy")
_probes = ThreadPoolExecutor(max_workers=8, thread_name_prefix="fuwu-ssh-check")
_FIELDS = {"project", "channel", "version", "artifact", "targetId", "requestId"}
_IMPORT_FIELDS = {"project", "channel", "accountKey", "region", "instanceRef", "profileId"}
_MANAGED_PROFILE = re.compile(r"managed-[0-9a-f]{32}")
_ERRORS = {
    "deploy_worker_lost": "部署进程已中断，远端状态未确认，请先核实服务器。",
    "deploy_worker_unavailable": "部署任务未能启动。",
    "deploy_target_changed": "部署目标配置已变更，请重新选择服务器。",
    "deploy_target_conflict": "导入目标与现有部署配置冲突，请核对后重新导入。",
    "deploy_profile_unavailable": "服务器登录配置已失效，请核对凭据和项目授权。",
    "lightsail_credentials_unavailable": "服务器登录凭据不可用，请检查服务端权限与实例绑定。",
    "lightsail_instance_changed": "Lightsail 实例身份、地址或状态已变化，请核对服务器后重新导入。",
    "lightsail_verification_failed": "无法向 AWS 核实实例，请检查账号、权限和连接。",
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
        with service.mutation():
            yield service.repository
    else:
        repo = SQLiteRepository(service.repository.path, migrate=False)
        with closing(repo.conn):
            yield repo


def _require_active(repo: SQLiteRepository, project: str) -> None:
    registered = repo.get_project(project)
    if not registered or not registered["active"]:
        raise ReleaseError("project_not_found", "project was not found", 404)


def lightsail_profiles(service: ReleaseService, project: str, channel: str) -> list[dict[str, str]]:
    _require_active(service.repository, project)
    validate_channel(channel)
    return deployment_profiles(project, channel)


def _public_import(row: Mapping[str, str]) -> dict[str, str]:
    return {"source": "lightsail", **{key: row[key] for key in ("id", "name", "project", "channel")}}


def _conflict() -> ReleaseError:
    return ReleaseError("deploy_target_conflict", _ERRORS["deploy_target_conflict"], 409)


def _check_static(row: Mapping[str, str], targets: list[DeployTarget]) -> None:
    address = (row["project"], row["channel"], row["host"])
    if any(target.id == row["id"] or (target.project, target.channel, target.host) == address for target in targets):
        raise _conflict()


def _bind(row: Mapping[str, str]) -> DeployTarget:
    if _MANAGED_PROFILE.fullmatch(row["profileId"]):
        return managed_servers.bind_managed(row)
    return bind_profile(row)


def _managed_profile(row: Mapping[str, str], instance: Mapping[str, Any]) -> str:
    token = instance.get("managedToken")
    if (instance.get("managed") is not True or instance.get("loginReady") is not True
            or (instance.get("project"), instance.get("channel")) != (row["project"], row["channel"])
            or not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{32}", token)):
        raise ReleaseError("deploy_profile_unavailable", _ERRORS["deploy_profile_unavailable"], 409)
    return "managed-" + token


def import_lightsail_target(service: ReleaseService, body: Mapping[str, Any], *, actor: str,
                            request_id: str) -> dict[str, Any]:
    if set(body) != _IMPORT_FIELDS or not all(isinstance(value, str) for value in body.values()):
        raise ReleaseError("invalid_lightsail_instance", "请选择有效的实例和部署配置。", 422)
    project, channel = body["project"], validate_channel(body["channel"])
    _require_active(service.repository, project)
    profile = project_value(validate_project_id, body["profileId"])
    if profile != "managed" and profile not in {item["id"] for item in deployment_profiles(project, channel)}:
        raise ReleaseError("deploy_profile_unavailable", _ERRORS["deploy_profile_unavailable"], 409)
    # 云端查询、SSH 登录均在事务外完成，浏览器不能指定连接地址。
    instance = aws_accounts.deployment_instance(body["accountKey"], body["region"], body["instanceRef"], project=project)
    if profile == "managed":
        profile = _managed_profile(body, instance)
    elif instance.get("managed"):
        raise ReleaseError("deploy_profile_unavailable", _ERRORS["deploy_profile_unavailable"], 409)
    row = {**body, "id": "ls-" + secrets.token_hex(8), "host": instance["publicIpAddress"], "profileId": profile,
           "name": f'{instance["name"][:96]} · {body["region"]}'}
    target = _bind(row)
    if not instance.get("managed") and not login_ready(target):
        raise ReleaseError("deploy_login_failed", "SSH 登录验证未通过，请检查服务器和凭据。", 409)
    with _repository(service) as repo, repo.atomic():
        _require_active(repo, project)
        if _bind(row) != target:
            raise ReleaseError("deploy_target_changed", _ERRORS["deploy_target_changed"], 409)
        static = load_targets()
        _check_static(row, static)
        for previous in repo.lightsail_targets(project):
            if previous["channel"] != channel:
                continue
            if previous["instanceRef"] == row["instanceRef"] or previous["host"] == row["host"]:
                if any(previous[key] != row[key] for key in _IMPORT_FIELDS | {"host"}):
                    raise _conflict()
                _check_static(previous, static)
                return {"target": _public_import(previous), "created": False}
        repo.add_lightsail_target(row)
        repo.audit_event("lightsail_target_imported", project_id=project, channel=channel, version=None, actor=actor,
                         request_id=request_id, details={"targetId": row["id"]})
        return {"target": _public_import(row), "created": True}


def remove_lightsail_target(service: ReleaseService, project: str, target_id: str, *, actor: str,
                            request_id: str) -> dict[str, bool]:
    with _repository(service) as repo, repo.atomic():
        rows = repo.lightsail_targets(project, target_id)
        if not rows:
            raise ReleaseError("deploy_target_not_found", "导入的部署目标不存在。", 404)
        active = repo.active_deployment(target_id)
        if active and _reconcile(repo, active)["status"] in {"queued", "running"}:
            raise ReleaseError("deploy_target_busy", "服务器有部署任务正在执行。", 409)
        repo.remove_lightsail_target(project, target_id)
        repo.audit_event("lightsail_target_removed", project_id=project, channel=rows[0]["channel"], version=None,
                         actor=actor, request_id=request_id, details={"targetId": target_id})
    return {"deleted": True}


def deployment_inventory(service: ReleaseService, project: str) -> dict[str, list[dict[str, str]]]:
    with _repository(service) as repo:
        _require_active(repo, project)
        imported = repo.lightsail_targets(project)
    static = load_targets()
    ids = {row["id"] for row in imported}
    checks = [(_probes.submit(login_ready, target), target.public())
              for target in static if target.project == project and target.id not in ids]
    unavailable = []
    for row in imported:
        try:
            _check_static(row, static)
            checks.append((_probes.submit(login_ready, _bind(row)), _public_import(row)))
        except ReleaseError:
            unavailable.append(_public_import(row))
    # 登录探测与部署使用不同的线程池。列表只等待一个固定窗口，超时不展示为可部署。
    done, pending = wait([future for future, _ in checks], timeout=16)
    for future in pending:
        future.cancel()
    items = []
    for future, item in checks:
        if future in done and future.exception() is None and future.result():
            items.append(item)
        elif item.get("source") == "lightsail":
            unavailable.append(item)
    return {"items": items, **({"unavailable": unavailable} if unavailable else {})}


def _target(repo: SQLiteRepository, job: Mapping[str, Any]) -> tuple[DeployTarget, dict[str, str] | None]:
    targets = load_targets()
    imported = repo.lightsail_targets(job["project"], job["targetId"])
    if imported:
        row = imported[0]
        _check_static(row, targets)
        if row["channel"] == job["channel"]:
            return _bind(row), row
    for target in targets:
        if (target.id, target.project, target.channel) == (job["targetId"], job["project"], job["channel"]):
            return target, None
    raise ReleaseError("deploy_target_changed", "deployment target is unavailable", 409)


def _verify_instance(row: Mapping[str, str]) -> None:
    try:
        instance = aws_accounts.deployment_instance(row["accountKey"], row["region"], row["instanceRef"],
                                                    project=row["project"])
    except ReleaseError as exc:
        code = "lightsail_instance_changed" if exc.code == "lightsail_instance_changed" else "lightsail_verification_failed"
        raise ReleaseError(code, _ERRORS[code], 409) from None
    managed = _MANAGED_PROFILE.fullmatch(row["profileId"])
    if (instance["publicIpAddress"] != row["host"] or bool(managed) != bool(instance.get("managed"))
            or (managed and _managed_profile(row, instance) != row["profileId"])):
        raise ReleaseError("lightsail_instance_changed", _ERRORS["lightsail_instance_changed"], 409)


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


def register_manual_deployment(service: ReleaseService, body: Mapping[str, Any], *, actor: str) -> dict[str, Any]:
    """登记已完成的外部部署。只访问台账和项目权限，不解析 SSH 目标或创建任务。"""
    required = {"project", "channel", "version", "targetName", "deployedAt", "requestId"}
    invalid = ReleaseError("invalid_manual_deployment", "invalid manual deployment record", 422)
    if (not required <= body.keys() or body.keys() - required - {"artifact", "sha256"}
            or not all(isinstance(value, str) for value in body.values())):
        raise invalid
    request_id = body["requestId"]
    project = project_value(validate_project_id, body["project"])
    channel = validate_channel(body["channel"])
    version = validate_version(body["version"])
    target = body["targetName"].strip()
    artifact = body.get("artifact", "").strip()
    digest = body.get("sha256", "").lower()
    if (not re.fullmatch(r"[0-9a-f]{32}", request_id) or len(version) > 64
            or not re.fullmatch(r"[\w\u4e00-\u9fff.\-:()（）\[\] ]{1,128}", target)
            or not any(c.isalnum() for c in target)
            or (digest and not re.fullmatch(r"[0-9a-f]{64}", digest))):
        raise invalid
    if artifact:
        validate_artifact_name(artifact)
    try:
        if not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?"
            r"(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])", body["deployedAt"],
        ):
            raise invalid
        deployed = datetime.fromisoformat(body["deployedAt"])
        if deployed.tzinfo is None or deployed > datetime.now(timezone.utc):
            raise invalid
        when = deployed.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    except (ValueError, OverflowError):
        raise invalid from None
    fields = dict(project=project, channel=channel, version=version, targetName=target,
                  deployedAt=when, artifact=artifact, sha256=digest)
    scope = dict(project_id=project, channel=channel, actor=actor, fingerprint=safe_digest(json_bytes(fields)))
    with _repository(service) as repo, repo.atomic():
        _require_active(repo, project)
        cached = repo.idempotency_get(request_id, operation="manual_deployment", **scope)
        if cached:
            return cached[1]
        record_id = "manual-" + secrets.token_hex(16)
        now = now_iso()
        record = dict(fields, jobId=record_id, source="manual", deploymentDate=when[:10],
                      targetId="", status="succeeded", progress=100, size=None, errorCode=None,
                      message="手工补登记，未经自动部署核验", actor=actor, createdAt=now, updatedAt=now)
        repo.insert_manual_deployment(record)
        repo.audit_event("manual_deployment", project_id=project, version=version, channel=channel,
                         actor=actor, request_id=request_id, details={"recordId": record_id, "deployedAt": when})
        response = {"record": record}
        repo.idempotency_put(request_id, "manual_deployment", 201, response, **scope)
        return response


def list_deployment_records(
    service: ReleaseService,
    *,
    project: str | None = None,
    project_ids: list[str] | None = None,
    channel: str = "beta",
    date_from: str | None = None,
    date_to: str | None = None,
    status: str | None = None,
    include_manual: bool = False,
) -> list[dict[str, Any]]:
    with _repository(service) as repo:
        return repo.list_deployment_records(
            project_ids,
            project=project,
            channel=channel,
            date_from=date_from,
            date_to=date_to,
            status=status,
            include_manual=include_manual,
        )


def _artifact(service: ReleaseService, job: Mapping[str, Any], *, verify: bool = False,
              repository: SQLiteRepository | None = None) -> dict[str, Any]:
    artifact = service.deployment_artifact(job["project"], job["channel"], job["version"], job["artifact"],
                                           verify_storage=verify, repository=repository)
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
            target, imported = _target(repo, fields)
            # This transaction already holds SQLite's writer lock. Never wait on
            # a second connection that could itself be waiting for that lock.
            artifact = _artifact(service, fields, repository=repo)
            try:
                worker_lock = ExitStack()
                worker_lock.enter_context(_target_lock(target.id))
                if imported and imported["profileId"].startswith("managed-"):
                    worker_lock.enter_context(machine_lock(imported["profileId"][8:]))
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
            _executor.submit(_run, service, job.copy(), target, imported, worker_lock)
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


def _run(service: ReleaseService, job: dict[str, Any], target: DeployTarget,
         imported: dict[str, str] | None, worker_lock: ExitStack) -> None:
    with worker_lock:
        try:
            job.update(status="running", progress=10, message="正在校验发行清单并下载制品", updatedAt=now_iso())
            _persist(service, job)
            with tempfile.TemporaryFile(dir=service.staging_dir) as source:
                _stage(service, job, source)
                # 传输前再确认项目、发行和目标仍有效，配置变更不能使任务转投另一台服务器。
                if imported:
                    job.update(progress=55, message="正在向 AWS 核实目标实例", updatedAt=now_iso())
                    _persist(service, job)
                    _require_active(service.repository, job["project"])
                    _verify_instance(imported)
                with _repository(service) as repo:
                    if _target(repo, job) != (target, imported):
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
