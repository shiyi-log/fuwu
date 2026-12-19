"""在授权的 Lightsail 机器上先找空位，再按确认的方案执行一次初装。"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from dataclasses import replace
from typing import Any, Mapping

from . import aws_accounts, aws_client, install_transport, managed_servers
from .deployments import _reconcile as _reconcile_deployment
from .deployments import _repository, _require_active
from .errors import ReleaseError
from .install_profiles import load_profiles
from .job_locks import acquire_job_lock, machine_key, machine_lock
from .projects import validate_project_id
from .ssh_deploy import DeployTarget, validate_artifact_name
from .validation import json_bytes, now_iso, project_value, safe_digest, validate_channel, validate_version


_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="fuwu-install")
_FIELDS = {"accountKey", "region", "project", "channel", "version", "artifact"}
_SUBMIT = _FIELDS | {"action", "instanceRef", "serverName", "planId", "requestId"}
_BILLING = {"zone", "bundle", "blueprint", "price", "confirmBilling"}
_ACTIVE = ("queued", "running")
_READY_TIMEOUT = 600


def _invalid():
    return ReleaseError("install_invalid", "请检查安装参数。", 422)


def _changed():
    return ReleaseError("install_plan_changed", "安装配置或可用服务器已变化，请重新预览。", 409)


def _busy():
    return ReleaseError("install_target_busy", "服务器正忙，请稍后重新预览。", 409)


def _machine_busy(token: str) -> bool:
    try:
        with machine_lock(token):
            return False
    except BlockingIOError:
        return True


def _validate(body: Mapping[str, Any], submit: bool):
    fields = _FIELDS
    if submit:
        if body.get("action") not in ("reuse", "create"):
            raise _invalid()
        fields = _SUBMIT
        if body["action"] == "create":
            if body.get("confirmBilling") is not True:
                raise ReleaseError("install_billing_required", "新建实例需要确认计费。", 422)
            fields = fields | _BILLING
            if (type(body.get("price")) not in (int, float) or not 0 < body["price"] < 1000000
                    or body.get("blueprint") != "ubuntu_24_04"):
                raise _invalid()
    if set(body) != fields or any(not isinstance(body[k], str) for k in fields - {"price", "confirmBilling"}):
        raise _invalid()
    if not re.fullmatch("[0-9a-f]{32}", body["accountKey"]):
        raise _invalid()
    if submit and (not re.fullmatch("[0-9a-f]{32}", body["requestId"])
                   or not re.fullmatch("[0-9a-f]{64}", body["planId"])
                   or (body["action"] == "create" and (body["instanceRef"]
                       or not re.fullmatch("fuwu-[a-f0-9]{16}", body["serverName"])))):
        raise _invalid()
    project_value(validate_project_id, body["project"])
    aws_accounts._region(body["region"])
    validate_version(body["version"])
    validate_artifact_name(body["artifact"])
    validate_channel(body["channel"])


def _approved(service, selection, scope):
    project = selection["project"]
    if scope is not None and project not in scope:
        raise ReleaseError("forbidden", "项目未授权。", 403)
    profiles = load_profiles()
    if project not in profiles:
        raise ReleaseError("install_profile_unavailable", "此项目尚未配置经核准的安装脚本。", 409)
    profile = profiles[project]
    repo = service.repository
    _require_active(repo, project)
    record = repo.get_release(project, selection["version"], selection["channel"])
    if (not record or record["status"] != "published"
            or any(profile[k] != selection[k] for k in ("version", "channel", "artifact"))
            or record["revision"] != profile["revision"]
            or record["repository"] != profile["repository"]):
        raise ReleaseError("install_artifact_unsupported", "请选择管理员核准的仓库、版本、渠道和安装制品。", 409)
    _descriptor(service, project, profile)
    # 新机只预装已启用并授权给本次操作人的项目规则，不传送任何运行凭据。
    active = {p["id"]: p["repository"] for p in repo.list_projects(scope) if p["active"]}
    if active.get(project) != profile["repository"]:
        raise _changed()
    return {p: v for p, v in profiles.items() if active.get(p) == v["repository"]}


def _descriptor(service, project, profile):
    record = service.repository.get_release(project, profile["version"], profile["channel"])
    if not record or record["revision"] != profile["revision"] or record["repository"] != profile["repository"]:
        raise _changed()
    item = service.deployment_artifact(project, profile["channel"], profile["version"], profile["artifact"],
                                       verify_storage=True)
    if item["sha256"] != profile["sha256"] or item["size"] != profile["size"]:
        raise ReleaseError("install_artifact_unsupported", "安装制品的大小或摘要与审批记录不符。", 409)
    return item


def _job_lock(job_id):
    return acquire_job_lock(f"install-{job_id}.lock", blocking=False)


def _save(repo, job):
    repo.conn.execute("UPDATE installation_jobs SET status=?,job_json=? WHERE job_id=?",
                      (job["status"], json.dumps(job, ensure_ascii=False), job["jobId"]))


def _read(repo, row):
    job = json.loads(row["job_json"])
    if job["status"] in _ACTIVE:
        try:
            with _job_lock(job["jobId"]):
                job.update(status="failed", errorCode="install_worker_lost", progress=100, updatedAt=now_iso(),
                           message="安装进程中断，请先核对云端计费、实例和安装状态，任务不会自动重发。")
                _save(repo, job)
        except BlockingIOError:
            pass
    return job


def list_jobs(service, project_id, job_id=None):
    with _repository(service) as repo, repo.atomic():
        query = "SELECT job_json FROM installation_jobs WHERE project_id=?"
        if job_id:
            row = repo.conn.execute(query + " AND job_id=?", (project_id, job_id)).fetchone()
            if row is None:
                raise ReleaseError("install_not_found", "未找到该安装任务。", 404)
            return [_read(repo, row)]
        return [_read(repo, r) for r in repo.conn.execute(query + " ORDER BY rowid DESC LIMIT 100", (project_id,))]


def _slots(service, scope):
    occupied, busy, excluded = set(), set(), set()
    with _repository(service) as repo, repo.atomic():
        for row in repo.conn.execute("SELECT machine,project_id,status,job_json FROM installation_jobs "
                                     "WHERE status IN ('queued','running','succeeded')"):
            machine = row["machine"]
            if row["status"] in _ACTIVE and _read(repo, row)["status"] not in _ACTIVE:
                continue
            if scope is not None and row["project_id"] not in scope:
                excluded.add(machine)
            if row["status"] in _ACTIVE:
                busy.add(machine)
            occupied.add((machine, row["project_id"]))
        # 旧手动任务与新流程共用机器。成功交付过同一项目的实例不能再作为空机初装。
        rows = repo.conn.execute(
            "SELECT DISTINCT t.profile_id,t.project_id,d.status,d.job_json FROM lightsail_targets t "
            "JOIN deployment_jobs d ON t.id=d.target_id "
            "WHERE d.status IN ('queued','running','succeeded','failed')"
        ).fetchall()
        for row in rows:
            if row["profile_id"].startswith("managed-"):
                key = machine_key(row["profile_id"][8:])
                if _machine_busy(row["profile_id"][8:]):
                    occupied.add((key, row["project_id"]))
                    busy.add(key)
                    continue
                if row["status"] == "failed":
                    # 中断的远端结果未知。同项目不能因此被当作空机重新初装，但其他项目可以复用。
                    job = json.loads(row["job_json"])
                    if job.get("errorCode") == "deploy_worker_lost":
                        occupied.add((key, row["project_id"]))
                    continue
                # 手动部署进程可能已中断。先按执行锁核实，避免其他项目一直等到有人打开部署历史。
                if row["status"] in _ACTIVE:
                    job = _reconcile_deployment(repo, json.loads(row["job_json"]))
                    if job["status"] == "failed":
                        occupied.add((key, row["project_id"]))
                        continue
                occupied.add((key, row["project_id"]))
                if row["status"] in _ACTIVE:
                    busy.add(key)
    return occupied, busy, excluded


def _target(account, region, item, selection) -> DeployTarget:
    # 先用登记时的原项目验证账号、主机地址、云实例和主机公钥。跨项目能力仅限专用安装接收器。
    bound = managed_servers.bind_managed({
        "id": "ls-" + item["instanceRef"][:16], "name": item["name"], "host": item["publicIpAddress"],
        "instanceRef": item["instanceRef"], "accountKey": account["id"], "region": region,
        "profileId": "managed-" + item["managedToken"], "project": item["project"], "channel": item["channel"],
    })
    return replace(bound, project=selection["project"], channel=selection["channel"])


def _instances(account, region, scope, *, name=None):
    items = aws_client.list_instances(account["credentials"], region)
    items = [i for i in items if i.get("managedToken") and i.get("instanceRef") and (not name or i["name"] == name)]
    managed_servers.enrich(account, region, items, scope=scope)
    if aws_accounts._account(account["id"]) != account:
        raise _changed()
    return sorted(items, key=lambda i: (i["name"], i["instanceRef"]))


def _select(service, body, scope, profiles, account, *, skipped=None):
    region, project = body["region"], body["project"]
    occupied, busy, excluded = _slots(service, scope)
    deferred = None
    active = [r["id"] for r in service.repository.list_projects(scope) if r["active"]]
    for item in _instances(account, region, active):
        machine = machine_key(item["managedToken"])
        if machine in excluded:
            continue
        if machine in busy:
            deferred = _busy()
            continue
        if (machine, project) in occupied:
            continue
        if not item.get("loginReady"):
            if skipped is not None and item.get("project") in active:
                skipped.add("部分受管机器尚未通过登录检查")
            continue
        target = _target(account, region, item, body)
        try:
            state = install_transport.probe(target, profiles[project]["hash"])
        except ReleaseError as error:
            deferred = error
            continue
        if state == "free":
            return item
        if state == "busy":
            deferred = _busy()
        if state == "incompatible" and skipped is not None:
            skipped.add("部分机器未接入安装服务或规则与所选版本不匹配")
    if deferred:
        raise deferred
    return None


def _preview(service, body, scope):
    profiles = _approved(service, body, scope)
    account = aws_accounts._account(body["accountKey"])
    skipped = set()
    item = _select(service, body, scope, profiles, account, skipped=skipped)
    profile = profiles[body["project"]]
    result = {
        "action": "reuse" if item else "create",
        "instanceRef": item["instanceRef"] if item else "",
        "serverName": item["name"] if item else body.get("serverName", "fuwu-" + secrets.token_hex(8)),
        "profileName": profile["name"], "port": profile["port"], "healthPath": profile["healthPath"],
    }
    if not item and skipped:
        result["notice"] = "，".join(sorted(skipped)) + "。可先处理旧机再重新预览，避免额外计费。"
    result["planId"] = safe_digest(json_bytes({
        "selection": {k: body[k] for k in _FIELDS}, "account": account["accountId"], "plan": result,
        "profiles": {p: v["hash"] for p, v in profiles.items()},
    }))
    return result, item, profiles, account["accountId"]


def plan(service, body, *, scope):
    _validate(body, False)
    return _preview(service, body, scope)[0]


def _previous(repo, request_id, fingerprint):
    row = repo.conn.execute("SELECT fingerprint,job_json FROM installation_jobs WHERE request_id=?",
                            (request_id,)).fetchone()
    if row:
        if row["fingerprint"] != fingerprint:
            raise ReleaseError("idempotency_conflict", "请求编号已绑定其他安装任务。", 409)
        return _read(repo, row)


def queue(service, body, *, actor, scope):
    _validate(body, True)
    fingerprint = safe_digest(json_bytes({"actor": actor, "request": dict(body)}))
    request_id = body["requestId"]
    with _repository(service) as repo, repo.atomic():
        previous = _previous(repo, request_id, fingerprint)
        if previous:
            return previous
    try:
        preview, item, profiles, account_id = _preview(service, body, scope)
        if any(body[k] != preview[k] for k in ("planId", "action", "instanceRef", "serverName")):
            raise _changed()
    except ReleaseError:
        # 两个并行重试可能跨过第一笔事务的提交时刻，返回已登记任务而非报告计划变化。
        with _repository(service) as repo, repo.atomic():
            previous = _previous(repo, request_id, fingerprint)
            if previous:
                return previous
        raise
    job_id = secrets.token_hex(16)
    token = item["managedToken"] if item else hashlib.sha256(f"{account_id}:{job_id}".encode()).hexdigest()[:32]
    machine = machine_key(token)
    now = now_iso()
    job = {k: body[k] for k in ("project", "channel", "version", "artifact", "region", "serverName", "action")}
    job.update(jobId=job_id, status="queued", message="等待安装", createdAt=now, updatedAt=now, progress=0, errorCode=None)
    lock = ExitStack()
    region_key = safe_digest(f"{account_id}:{job['region']}".encode()) if not item else None
    try:
        with _repository(service) as repo, repo.atomic():
            previous = _previous(repo, request_id, fingerprint)
            if previous:
                return previous
            _require_active(repo, job["project"])
            try:
                lock.enter_context(_job_lock(job_id))
                lock.enter_context(machine_lock(token))
                repo.conn.execute(
                    "INSERT INTO installation_jobs(job_id,request_id,fingerprint,project_id,machine,status,job_json,creating_in,creation_plan) "
                    "VALUES(?,?,?,?,?,?,?,?,?)",
                    (job_id, request_id, fingerprint, job["project"], machine, job["status"], json.dumps(job),
                     region_key, None if item else body["planId"]),
                )
            except (sqlite3.IntegrityError, BlockingIOError):
                raise _busy() from None
            repo.audit_event("installation_requested", project_id=job["project"], channel=job["channel"],
                             version=job["version"], actor=actor, request_id=job_id,
                             details={"action": job["action"], "region": job["region"], "jobId": job_id})
        try:
            _POOL.submit(_run, service, job.copy(), dict(body), profiles, account_id, token, actor, scope, lock)
            lock = None
        except RuntimeError:
            _progress(service, job, 100, "安装任务未能启动。", error="install_worker_unavailable")
            raise ReleaseError("install_worker_unavailable", "安装任务未能启动。", 503) from None
        return job
    finally:
        if lock:
            lock.close()


def _progress(service, job, progress, message, *, error=None):
    job.update(progress=progress, message=message, errorCode=error, updatedAt=now_iso(),
               status="failed" if error else ("succeeded" if progress == 100 else "running"))
    with _repository(service) as repo, repo.atomic():
        _save(repo, job)


def _download(service, descriptor, destination):
    remaining = descriptor["size"]
    digest = hashlib.sha256()
    with closing(service.open_public_download(descriptor)) as source:
        while remaining:
            data = source.read(min(remaining, 1024 * 1024))
            if not data:
                break
            remaining -= len(data)
            digest.update(data)
            destination.write(data)
        if remaining or source.read(1) or digest.hexdigest() != descriptor["sha256"]:
            raise ReleaseError("storage_verification_failed", "制品校验失败，未发送到服务器。", 502)
    destination.seek(0)


def _ready(body, account_id, token, scope, profile):
    deadline = time.monotonic() + _READY_TIMEOUT
    while True:
        account = aws_accounts._account(body["accountKey"])
        if account["accountId"] != account_id:
            raise _changed()
        items = _instances(account, body["region"], scope, name=body["serverName"])
        for item in items:
            if not item.get("loginReady"):
                continue
            if (item["managedToken"] != token
                    or (body["instanceRef"] and item["instanceRef"] != body["instanceRef"])):
                raise _changed()
            target = _target(account, body["region"], item, body)
            state = install_transport.probe(target, profile["hash"])
            if state != "free":
                raise _changed()
            return target
        if body["action"] != "create":
            raise _changed()
        if time.monotonic() >= deadline:
            raise ReleaseError("install_server_timeout", "新机尚未就绪，请先在 AWS 核对实例和计费。", 504)
        time.sleep(8)


def _run(service, job, body, profiles, account_id, token, actor, scope, lock):
    project = job["project"]
    profile = profiles[project]
    with lock:
        try:
            _progress(service, job, 5, "正在核对发行清单并下载制品")
            with tempfile.TemporaryFile(dir=service.staging_dir) as source:
                _download(service, _descriptor(service, project, profile), source)
                current = _approved(service, body, scope)
                if profiles != current:
                    raise _changed()
                if body["action"] == "create":
                    # 即将产生费用时再次检查。预览后若出现可复用的实例，停止并让用户重新确认。
                    account = aws_accounts._account(body["accountKey"])
                    if account["accountId"] != account_id or _select(service, body, scope, profiles, account):
                        raise _changed()
                    _progress(service, job, 20, "正在核对套餐和价格并提交创建请求")
                    create = {k: body[k] for k in ("region", "project", "channel", "zone", "blueprint", "bundle", "price")}
                    create.update(name=job["serverName"], requestId=job["jobId"])
                    managed_servers.create_server(service, body["accountKey"], create, actor=actor,
                                                  request_id=job["jobId"], install_profiles=profiles,
                                                  expected_account=account_id)
                    _progress(service, job, 35, "已提交创建，等待系统初始化和 SSH 就绪")
                else:
                    _progress(service, job, 35, "正在复核已选机器、项目占用和登录状态")
                target = _ready(body, account_id, token, scope, profile)
                if _approved(service, body, scope) != profiles:
                    raise _changed()
                _progress(service, job, 65, "正在传输制品、安装依赖、启动服务并检查本机健康状态")
                install_transport.install(
                    target, source, version=job["version"], artifact=job["artifact"], sha256=profile["sha256"],
                    size=profile["size"], revision=profile["revision"], profile_hash=profile["hash"],
                )
            job["accessUrl"] = f'http://127.0.0.1:{profile["port"]}/'
            _progress(service, job, 100, "安装完成，目标机本地健康检查通过")
        except ReleaseError as error:
            # 云服务和子进程的原始响应一律不存入任务。
            message = error.message if error.code.startswith(("install_", "lightsail_")) else "安装已停止，请核对发行及云端状态。"
            _progress(service, job, 100, message, error=error.code)
        except Exception:
            _progress(service, job, 100, "安装进程异常，请核实实例和服务状态。", error="install_failed")
