"""管理用于 Lightsail 的独立 AWS 账号，不访问发行存储的凭据。"""

from __future__ import annotations

import fcntl
import json
import os
import re
import secrets
import stat
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Mapping

from . import aws_client
from .errors import ReleaseError
from .runtime_config import runtime_root

_FILE = "accounts.json"
_MAX_BYTES = 4 * 1024 * 1024
_PUBLIC = ("id", "name", "region", "accountId", "arn", "verifiedAt", "updatedAt")
_KEYS = {"accessKeyId", "secretAccessKey", "sessionToken"}


def _invalid() -> ReleaseError:
    return ReleaseError("aws_account_invalid", "请检查账号名称、区域和 AWS 凭据。", 422)


def _unavailable() -> ReleaseError:
    return ReleaseError("aws_accounts_unavailable", "AWS 账号存储不可用，请检查目录权限或配置文件。", 503)


def _region(value: Any) -> str:
    if not isinstance(value, str) or value not in aws_client.LIGHTSAIL_REGIONS:
        raise ReleaseError("aws_region_invalid", "请选择支持 Lightsail 的 AWS 区域。", 422)
    return value


def _credentials(body: Mapping[str, Any]) -> dict[str, str]:
    access, secret, token = body.get("accessKeyId"), body.get("secretAccessKey"), body.get("sessionToken", "")
    if (not isinstance(access, str) or not re.fullmatch(r"[A-Z0-9]{16,128}", access)
            or not isinstance(secret, str) or not re.fullmatch(r"[!-~]{16,128}", secret)
            or not isinstance(token, str) or not re.fullmatch(r"[!-~]{0,16384}", token)):
        raise _invalid()
    return {"accessKeyId": access, "secretAccessKey": secret, **({"sessionToken": token} if token else {})}


def _public(record: Mapping[str, Any]) -> dict[str, Any]:
    return {**{k: record[k] for k in _PUBLIC}, "temporary": bool(record["credentials"].get("sessionToken"))}


def _check_permissions(fd: int, *, directory: bool) -> None:
    info = os.fstat(fd)
    proper_type = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    if (not proper_type or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != (0o700 if directory else 0o600)):
        raise _unavailable()


def _read(directory: int) -> dict[str, dict[str, Any]]:
    try:
        fd = os.open(_FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    except FileNotFoundError:
        return {}
    with os.fdopen(fd, "rb") as stream:
        _check_permissions(fd, directory=False)
        data = stream.read(_MAX_BYTES + 1)
    if len(data) > _MAX_BYTES:
        raise _unavailable()
    try:
        records = json.loads(data)
        if not isinstance(records, dict):
            raise _unavailable()
        for key, row in records.items():
            if (not re.fullmatch(r"[a-f0-9]{32}", key) or not isinstance(row, dict)
                    or not all(isinstance(row.get(k), str) for k in _PUBLIC) or row["id"] != key
                    or not isinstance(row.get("credentials"), dict)):
                raise _unavailable()
            _region(row["region"])
            _credentials(row["credentials"])
    except (ValueError, RecursionError, ReleaseError):
        raise _unavailable() from None
    return records


def _write(directory: int, records: dict) -> None:
    data = json.dumps(records, separators=(",", ":")).encode()
    if len(data) > _MAX_BYTES:
        raise _unavailable()
    temporary = ".pending-" + secrets.token_hex(16)
    fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(fd, 0o600)
            stream.write(data)
            stream.flush()
            os.fsync(fd)
        os.replace(temporary, _FILE, src_dir_fd=directory, dst_dir_fd=directory)
    finally:
        try:
            os.unlink(temporary, dir_fd=directory)
        except FileNotFoundError:
            pass


def accounts_directory() -> Path:
    configured = os.environ.get("FUWU_AWS_ACCOUNTS_DIR")
    path = Path(configured) if configured else runtime_root() / "data" / "aws-accounts"
    if not path.is_absolute():
        raise _unavailable()
    return path


@contextmanager
def _records(*, write: bool = False):
    # 打开目录后所有文件操作都相对此描述符，替换文件时也保持同一把目录锁。
    path = accounts_directory()
    try:
        if write:
            path.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            directory = os.open(path, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            if write:
                raise
            yield {}
            return
        try:
            _check_permissions(directory, directory=True)
            fcntl.flock(directory, fcntl.LOCK_EX if write else fcntl.LOCK_SH)
            records = _read(directory)
            yield records
            if write:
                _write(directory, records)
        finally:
            os.close(directory)
    except OSError:
        raise _unavailable() from None


def _account(key: str) -> dict[str, Any]:
    with _records() as records:
        if key not in records:
            raise ReleaseError("aws_account_not_found", "AWS 账号不存在，请刷新列表。", 404)
        return records[key]


def list_accounts() -> dict[str, Any]:
    with _records() as records:
        return {"items": [_public(row) for row in records.values()], "regions": list(aws_client.LIGHTSAIL_REGIONS)}


def _commit_verified(key: str, previous: dict | None, name: str, region: str, credentials: dict,
                     *, verify_only: bool = False) -> dict[str, Any]:
    # 网络操作在锁外执行。写入前复查原记录，防止慢请求覆盖新的凭据或恢复已删除账号。
    identity = aws_client.verify_identity(credentials, region)
    if previous and identity["accountId"] != previous["accountId"]:
        raise ReleaseError("aws_account_mismatch", "新凭据属于其他 AWS 账号，请单独添加。", 409)
    now = datetime.now(UTC).isoformat()
    record = {
        "id": key, "name": name, "region": region, "credentials": credentials,
        "accountId": identity["accountId"], "arn": identity["arn"], "verifiedAt": now,
        "updatedAt": previous["updatedAt"] if verify_only and previous else now,
    }
    with _records(write=True) as records:
        if records.get(key) != previous:
            raise ReleaseError("aws_account_conflict", "账号已变更，请刷新后重试。", 409)
        if any(k != key and r["name"].casefold() == name.casefold() for k, r in records.items()):
            raise ReleaseError("aws_account_name_conflict", "AWS 账号名称已存在。", 409)
        records[key] = record
    return _public(record)


def save_account(body: Mapping[str, Any], key: str | None = None) -> dict[str, Any]:
    name = body.get("name")
    if (set(body) - {"name", "region"} - _KEYS or not isinstance(name, str)
            or not 1 <= len(name.strip()) <= 64 or not name.isprintable()):
        raise _invalid()
    region = _region(body.get("region"))
    previous = _account(key) if key else None
    credentials = previous["credentials"] if previous and not _KEYS.intersection(body) else _credentials(body)
    if any(len(value) >= 16 and value in name for value in credentials.values()):
        raise _invalid()
    return _commit_verified(key or secrets.token_hex(16), previous, name.strip(), region, credentials)


def verify_account(key: str) -> dict[str, Any]:
    row = _account(key)
    return _commit_verified(key, row, row["name"], row["region"], row["credentials"], verify_only=True)


def remove_account(key: str) -> dict[str, bool]:
    with _records(write=True) as records:
        if key not in records:
            raise ReleaseError("aws_account_not_found", "AWS 账号不存在，请刷新列表。", 404)
        del records[key]
    return {"deleted": True}


def instances(key: str, region: str, *, service=None, scope: list[str] | None = None) -> dict[str, Any]:
    from .managed_servers import enrich

    row = _account(key)
    items = aws_client.list_instances(row["credentials"], _region(region))
    if service is not None:
        # 即使操作者拥有全部项目权限，也不得为停用或未登记的项目绑定凭据、发起登录。
        active = [project["id"] for project in service.repository.list_projects(scope) if project["active"]]
        imported = [target for project in active for target in service.repository.lightsail_targets(project)]
        enrich(row, region, items, scope=active, imported=imported)
    if _account(key) != row:
        raise ReleaseError("aws_account_conflict", "账号已变更，请刷新后重试。", 409)
    return {"items": [{k: value for k, value in item.items() if k != "managedToken"} for item in items]}


def deployment_instance(key: str, region: str, instance_ref: str, *, project: str | None = None) -> dict[str, Any]:
    """导入及发送前都重新向 AWS 核对目标，不信任浏览器提供的地址或历史快照。"""
    if (not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key)
            or not isinstance(instance_ref, str) or not re.fullmatch(r"[0-9a-f]{64}", instance_ref)):
        raise ReleaseError("invalid_lightsail_instance", "请选择有效的 Lightsail 实例。", 422)
    from .managed_servers import enrich

    account = _account(key)
    rows = aws_client.list_instances(account["credentials"], _region(region))
    matches = [row for row in rows if row.get("instanceRef") == instance_ref]
    if len(matches) != 1:
        raise ReleaseError("lightsail_instance_changed", "实例状态、身份或地址已变化，请刷新实例列表并重新导入。", 409)
    # 云端实例标识可见不代表有权登录，首次绑定主机公钥之前就要限制项目。
    enrich(account, region, matches, scope=[project] if project else [])
    if _account(key) != account:
        raise ReleaseError("aws_account_conflict", "账号已变更，请刷新后重试。", 409)
    return matches[0]
