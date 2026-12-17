"""新建 Lightsail 服务器，并在发行目录之外保管每台服务器独立的 SSH 凭据。"""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
from pathlib import Path
from typing import Any, Mapping

from . import aws_accounts, aws_client
from .errors import ReleaseError
from .server_bootstrap import startup_script
from .ssh_deploy import DeployTarget, _check_target, bind_profile, login_ready
from .validation import validate_channel


_CREATE_FIELDS = {"region", "project", "channel", "name", "zone", "blueprint", "bundle", "price", "requestId"}
_CHECKS = concurrent.futures.ThreadPoolExecutor(max_workers=6, thread_name_prefix="fuwu-login")


def _unavailable():
    return ReleaseError("lightsail_credentials_unavailable", "无法使用服务器登录凭据，请检查服务端权限与绑定。", 503)


def _uncertain():
    return ReleaseError("lightsail_create_uncertain", "创建结果待确认，请先刷新核对同名云实例，勿重复创建。", 409)


def _private(path: Path, *, directory: bool = False):
    info = path.lstat()
    if (path.resolve(strict=True) != path or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != (0o700 if directory else 0o600)
            or not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1)):
        raise _unavailable()


def _directory(token: str, *, create: bool = False) -> Path:
    if not re.fullmatch("[0-9a-f]{32}", token):
        raise _unavailable()
    base = aws_accounts.accounts_directory()
    _private(base, directory=True)
    root = base / "servers"
    if create:
        root.mkdir(mode=0o700, exist_ok=True)
    _private(root, directory=True)
    directory = root / token
    if not create:
        _private(directory, directory=True)
    return directory


def _store(path: Path, text: str):
    # 用独占创建和硬链接实现只写一次，其他进程只会读到完整文件。
    temporary = path.with_name(".new-" + secrets.token_hex(12))
    with os.fdopen(os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as stream:
        try:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
            os.link(temporary, path)
        finally:
            temporary.unlink()


def _load(path: Path) -> dict:
    _private(path)
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise _unavailable()
    return value


def _generate_key(directory: Path) -> str:
    subprocess.run(
        ["/usr/bin/ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "fuwu", "-f", "identity"],
        cwd=directory, env={"PATH": "/usr/bin:/bin"}, stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=10,
    )
    _private(directory / "identity")
    return (directory / "identity.pub").read_text().strip()


def options(key: str, region: str):
    account = aws_accounts._account(key)
    return aws_client.creation_options(account["credentials"], region)


def create_server(service, key: str, body: Mapping[str, Any], *, actor: str, request_id: str,
                  install_profiles: dict | None = None, expected_account: str | None = None) -> dict:
    if (set(body) != _CREATE_FIELDS or type(body["price"]) not in (int, float)
            or not all(isinstance(body[k], str) for k in _CREATE_FIELDS - {"price"})
            or not re.fullmatch("[A-Za-z0-9][A-Za-z0-9-]{0,61}[A-Za-z0-9]", body["name"])
            or not re.fullmatch("[0-9a-f]{32}", body["requestId"])):
        raise ReleaseError("lightsail_create_invalid", "请检查创建服务器的参数。", 422)
    region, name = aws_accounts._region(body["region"]), body["name"]
    project, channel = body["project"], validate_channel(body["channel"])
    from .deployments import _repository

    with _repository(service) as repo:
        record = repo.get_project(project)
    if not record or not record["active"]:
        raise ReleaseError("project_not_found", "项目不存在或已停用。", 404)
    account = aws_accounts._account(key)
    if expected_account is not None and account["accountId"] != expected_account:
        raise ReleaseError("install_plan_changed", "AWS 账号已变化，请重新预览。", 409)
    # 同一请求只允许发出一次创建操作。AWS 超时或服务中断后保留私钥，等待从实例标签确认。
    token = hashlib.sha256((account["accountId"] + ":" + body["requestId"]).encode()).hexdigest()[:32]
    registration = {**body, "accountId": account["accountId"], "actor": actor}
    result = {"name": name, "region": region, "status": "submitted"}
    submitted = False
    try:
        directory = _directory(token, create=True)
        if directory.exists():
            _private(directory, directory=True)
            if not (directory / "registration").exists():
                raise _uncertain()
            if _load(directory / "registration") != registration:
                raise ReleaseError("lightsail_create_conflict", "创建请求编号已用于另一组参数。", 409)
            if (directory / "submitted").exists():
                return result
            raise _uncertain()
        available = aws_client.creation_options(account["credentials"], region)
        if (body["zone"] not in available["zones"]
                or not any(item["id"] == body["blueprint"] for item in available["blueprints"])
                or not any((item["id"], item["price"]) == (body["bundle"], body["price"])
                           for item in available["bundles"])):
            raise ReleaseError("lightsail_options_changed", "区域、镜像或套餐价格已变更，请重新确认。", 409)
        try:
            directory.mkdir(mode=0o700)
        except FileExistsError:
            raise _uncertain() from None
        _store(directory / "registration", json.dumps(registration))
        script = startup_script(_generate_key(directory), project, channel)
        if install_profiles:
            from .install_bootstrap import with_installer
            script = with_installer(script, install_profiles)
        # 计费请求的审计必须在独立事务中提交，不能随另一线程的发行事务回滚。
        with _repository(service) as repo, repo.atomic():
            if aws_accounts._account(key) != account or not (repo.get_project(project) or {}).get("active"):
                raise ReleaseError("lightsail_create_conflict", "账号或项目已变更，请刷新后重试。", 409)
            repo.audit_event("lightsail_create_requested", project_id=project, version=None,
                             channel=channel, actor=actor, request_id=request_id,
                             details={k: body[k] for k in ("region", "zone", "bundle", "blueprint", "price")})
        submitted = True
        aws_client.create_instance(account["credentials"], region, name=name, zone=body["zone"],
                                   blueprint=body["blueprint"], bundle=body["bundle"], user_data=script, token=token)
        _store(directory / "submitted", "1")
        return result
    except ReleaseError as error:
        if submitted and error.status >= 500:
            raise _uncertain() from None
        raise
    except (OSError, ValueError, subprocess.SubprocessError):
        raise (_uncertain() if submitted else _unavailable()) from None


def bind_managed(row: Mapping[str, str]) -> DeployTarget:
    try:
        directory = _directory(row["profileId"].removeprefix("managed-"))
        record = _load(directory / "registration")
        binding = _load(directory / "binding")
        if (record["accountId"] != aws_accounts._account(row["accountKey"])["accountId"]
                or any(record[k] != row[k] for k in ("region", "project", "channel"))
                or binding != {"host": row["host"], "instanceRef": row["instanceRef"]}):
            raise _unavailable()
        target = DeployTarget(row["id"], row["name"], row["project"], row["channel"], row["host"], 22,
                              "fuwudeploy", directory / "identity", directory / "known_hosts")
        _private(target.identity_file)
        _private(target.known_hosts_file)
        _check_target(target)
        return target
    except (OSError, KeyError, ValueError, ReleaseError):
        raise _unavailable() from None


def _status(account: dict, region: str, item: dict, scope: list | None, known: list) -> dict:
    token = item.get("managedToken")
    if not token:
        for row in known:
            try:
                if login_ready(bind_profile(row)):
                    return {"loginReady": True}
            except ReleaseError:
                continue
        return {}
    result = {"managed": True, "loginReady": False}
    try:
        directory = _directory(token)
        registration = _load(directory / "registration")
        if (registration["accountId"] != account["accountId"] or registration["region"] != region
                or registration["name"] != item["name"] or (scope is not None and registration["project"] not in scope)):
            return result
        result.update(project=registration["project"], channel=registration["channel"])
        if not item.get("instanceRef"):
            return result
        host = item["publicIpAddress"]
        # 仅首次取 AWS 返回的主机公钥。之后拒绝更换指纹、实例身份或地址。
        if not (directory / "known_hosts").exists():
            hosts = aws_client.instance_hosts(account["credentials"], region, item["name"], host)
            _store(directory / "known_hosts", hosts)
        if not (directory / "binding").exists():
            _store(directory / "binding", json.dumps({"host": host, "instanceRef": item["instanceRef"]}))
        target = bind_managed({
            **result, "id": "probe", "name": item["name"], "profileId": "managed-" + token,
            "accountKey": account["id"], "region": region, "host": host, "instanceRef": item["instanceRef"],
        })
        result["loginReady"] = login_ready(target)
    except (ReleaseError, OSError, ValueError, KeyError):
        pass
    return result


def enrich(account: dict, region: str, items: list, *, scope: list | None = None, imported: list = ()):
    known = {}
    for row in imported:
        if row["accountKey"] == account["id"] and row["region"] == region and not row["profileId"].startswith("managed-"):
            known.setdefault(row["instanceRef"], []).append(row)
    tasks = {}
    for item in items:
        rows = known.get(item.get("instanceRef"), [])
        if item.get("managedToken") or rows:
            tasks[_CHECKS.submit(_status, account, region, item, scope, rows)] = item
    if tasks:
        done, pending = concurrent.futures.wait(tasks, timeout=28)
        for task in done:
            tasks[task].update(task.result())
        for task in pending:
            task.cancel()
            tasks[task].update(managed=bool(tasks[task].get("managedToken")), loginReady=False)
