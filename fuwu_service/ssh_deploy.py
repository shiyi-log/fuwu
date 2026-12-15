"""从服务端目标清单选择主机，通过 OpenSSH 交付已校验的制品。"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import selectors
import stat
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO, Mapping

from .errors import ReleaseError
from .projects import validate_project_id
from .runtime_config import runtime_root
from .validation import CHANNELS, validate_version


_TARGET_FIELDS = {
    "id", "name", "project", "channel", "host", "port", "user", "identityFile", "knownHostsFile",
}
_DNS_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")
_FILE_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,254}")
_SSH_TIMEOUT = 600
_REPLIES = {b"FUWU_DEPLOY_OK", b"FUWU_DEPLOY_OK\n", b"FUWU_DEPLOY_OK\r\n"}
_MAX_REPLY = max(map(len, _REPLIES))
_RECEIVER_ERRORS = {
    20: ("deploy_arguments_rejected", "deployment receiver rejected the arguments", 502),
    21: ("deploy_target_busy", "deployment target is busy", 409),
    22: ("deploy_artifact_mismatch", "deployment receiver could not verify the artifact", 502),
    23: ("deploy_receiver_unavailable", "deployment receiver is unavailable", 502),
    24: ("deploy_hook_failed", "deployment hook failed", 502),
    25: ("deploy_hook_timeout", "deployment hook timed out", 504),
}


@dataclass(frozen=True)
class DeployTarget:
    id: str
    name: str
    project: str
    channel: str
    host: str = field(repr=False)
    port: int = field(repr=False)
    user: str = field(repr=False)
    identity_file: Path = field(repr=False)
    known_hosts_file: Path = field(repr=False)

    def public(self) -> dict[str, str]:
        return {"id": self.id, "name": self.name, "project": self.project, "channel": self.channel}


def validate_artifact_name(value: str) -> str:
    """远端 SSH 命令会经登录 shell 解释，只接受单个可移植文件名。"""
    if (not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,254}", value)
            or value in {"SHA256SUMS", "manifest.json"}):
        raise ReleaseError("invalid_deploy_artifact", "deployment artifact is invalid", 422)
    return value


def _valid_host(host: str) -> bool:
    if not isinstance(host, str) or not host or len(host) > 253 or "%" in host:
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return not re.fullmatch(r"[0-9.]+", host) and all(_DNS_LABEL.fullmatch(part) for part in host.split("."))


def _check_file(info: os.stat_result, *, private: bool = False) -> None:
    if not stat.S_ISREG(info.st_mode) or info.st_uid not in {0, os.geteuid()}:
        raise ValueError
    mode = stat.S_IMODE(info.st_mode)
    if mode & 0o022 or (private and mode not in {0o400, 0o600}):
        raise ValueError


def _check_target(target: DeployTarget) -> None:
    validate_project_id(target.id)
    validate_project_id(target.project)
    if (not isinstance(target.name, str) or not target.name.strip() or len(target.name) > 120
            or not target.name.isprintable() or not isinstance(target.channel, str) or target.channel not in CHANNELS
            or not _valid_host(target.host) or type(target.port) is not int or not 1 <= target.port <= 65535
            or not isinstance(target.user, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}", target.user)):
        raise ValueError
    identity, hosts = target.identity_file, target.known_hosts_file
    directory = identity.parent
    if (not directory.is_absolute() or directory.resolve(strict=True) != directory
            or hosts.parent != directory or hosts == identity
            or not _FILE_NAME.fullmatch(identity.name) or not _FILE_NAME.fullmatch(hosts.name)):
        raise ValueError
    # 凭据和指纹均由 SSH 按文件名打开，目录也不能允许其他用户替换其中的文件。
    info = directory.stat()
    if info.st_uid not in {0, os.geteuid()} or info.st_mode & 0o022:
        raise ValueError
    _check_file(identity.lstat(), private=True)
    _check_file(hosts.lstat())


def _parse_target(row: dict, directory: Path) -> DeployTarget:
    if not isinstance(row, dict) or set(row) != _TARGET_FIELDS:
        raise ValueError
    for key in ("identityFile", "knownHostsFile"):
        if not isinstance(row[key], str) or not _FILE_NAME.fullmatch(row[key]):
            raise ValueError
    target = DeployTarget(
        id=row["id"], name=row["name"], project=row["project"], channel=row["channel"],
        host=row["host"], port=row["port"], user=row["user"],
        identity_file=directory / row["identityFile"], known_hosts_file=directory / row["knownHostsFile"],
    )
    _check_target(target)
    return target


def _config_error() -> ReleaseError:
    return ReleaseError("invalid_deploy_config", "deployment target configuration is invalid", 503)


def _target_path() -> Path:
    override = os.environ.get("FUWU_DEPLOY_TARGETS_FILE")
    return Path(override) if override else runtime_root() / "secrets" / "deploy" / "targets.json"


def _read_config(path: Path, collection: str) -> list[dict]:
    if not path.is_absolute() or path.resolve() != path:
        raise ValueError
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return []
    with os.fdopen(descriptor, "rb") as stream:
        _check_file(os.fstat(descriptor))
        raw = stream.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise ValueError
        data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict) or set(data) != {collection} or not isinstance(data[collection], list):
        raise ValueError
    return data[collection]


def load_targets() -> list[DeployTarget]:
    """没有静态清单时仍可使用独立导入的目标。"""
    try:
        path = _target_path()
        targets = [_parse_target(row, path.parent) for row in _read_config(path, "targets")]
        if len({target.id for target in targets}) != len(targets):
            raise ValueError
        return targets
    except (OSError, ValueError, RecursionError, ReleaseError):
        raise _config_error() from None


def _profiles(project: str, channel: str) -> tuple[Path, dict[str, dict]]:
    """配置仅提供连接参数，地址由已经核实的 Lightsail 实例决定。"""
    try:
        path = _target_path().with_name("profiles.json")
        profiles: dict[str, dict] = {}
        for row in _read_config(path, "profiles"):
            if not isinstance(row, dict) or set(row) != _TARGET_FIELDS - {"host"}:
                raise ValueError
            if (row["project"], row["channel"]) != (project, channel):
                continue
            key = validate_project_id(row["id"])
            if key == "managed" or key.startswith("managed-") or key in profiles:
                raise ValueError
            profiles[key] = row
        return path.parent, profiles
    except (OSError, ValueError, RecursionError, ReleaseError):
        raise _config_error() from None


def deployment_profiles(project: str, channel: str) -> list[dict[str, str]]:
    directory, profiles = _profiles(project, channel)
    try:
        # 借用原目标解析器校验用户名、端口、两份文件的属主和权限，不发起连接。
        targets = [_parse_target({**row, "host": "unbound.invalid"}, directory) for row in profiles.values()]
        return [{"id": target.id, "name": target.name} for target in targets]
    except (OSError, ValueError, RuntimeError, ReleaseError):
        raise _config_error() from None


def bind_profile(row: Mapping[str, str]) -> DeployTarget:
    directory, profiles = _profiles(row["project"], row["channel"])
    profile = profiles.get(row["profileId"])
    if profile is None:
        raise ReleaseError("deploy_profile_unavailable", "SSH 配置不可用，请核对项目和渠道。", 409)
    try:
        return _parse_target({**profile, "id": row["id"], "name": row["name"], "host": row["host"]}, directory)
    except (OSError, ValueError, RuntimeError, ReleaseError):
        raise _config_error() from None


def _ssh_error() -> ReleaseError:
    return ReleaseError("deploy_ssh_failed", "deployment over SSH failed", 502)


def _read_reply(process: subprocess.Popen[bytes]) -> bytes:
    """读取回执和等待退出共用一个截止时间，超出预期长度立即停止。"""
    deadline = time.monotonic() + _SSH_TIMEOUT
    reply = bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not selector.select(remaining):
                raise subprocess.TimeoutExpired(process.args, _SSH_TIMEOUT)
            block = os.read(process.stdout.fileno(), _MAX_REPLY + 1 - len(reply))
            if not block:
                break
            reply.extend(block)
            if len(reply) > _MAX_REPLY:
                raise _ssh_error()
    process.wait(timeout=max(0, deadline - time.monotonic()))
    return bytes(reply)


def _ssh_command(target: DeployTarget, timeout: int) -> list[str]:
    # 使用同目录相对文件名，避免 SSH 将父目录中的空格、百分号等解释为配置语法。
    return [
        "/usr/bin/ssh", "-F", "/dev/null", "-T",
        "-o", "BatchMode=yes", "-o", f"ConnectTimeout={timeout}", "-o", "PreferredAuthentications=publickey",
        "-o", "IdentitiesOnly=yes", "-o", "IdentityAgent=none", "-o", "ForwardAgent=no",
        "-o", "ForwardX11=no", "-o", "ClearAllForwardings=yes", "-o", "StrictHostKeyChecking=yes",
        "-o", "UpdateHostKeys=no", "-o", "GlobalKnownHostsFile=/dev/null",
        "-o", f"UserKnownHostsFile=./{target.known_hosts_file.name}", "-i", f"./{target.identity_file.name}",
        "-p", str(target.port), "-l", target.user, target.host,
    ]


def login_ready(target: DeployTarget) -> bool:
    """用部署时的同一把私钥和可信主机公钥验证非交互登录。"""
    try:
        _check_target(target)
        result = subprocess.run(
            [*_ssh_command(target, 10), "true"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, cwd=target.identity_file.parent, timeout=15,
            env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "SSH_ASKPASS_REQUIRE": "never"},
        )
        return result.returncode == 0
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False


def send_artifact(
    target: DeployTarget, source: BinaryIO, *, version: str, artifact: str, sha256: str, size: int,
) -> None:
    """把已回卷的制品文件接到 SSH 标准输入，只接受接收器约定的成功回执。"""
    validate_version(version)
    validate_artifact_name(artifact)
    if (not isinstance(sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", sha256)
            or type(size) is not int or not 0 < size <= 2**63 - 1):
        raise ReleaseError("invalid_deploy_artifact", "deployment artifact is invalid", 422)
    try:
        # 制品下载可能耗时较长，发起连接前重新确认文件与权限。
        _check_target(target)
    except (OSError, ValueError):
        raise _config_error() from None

    command = _ssh_command(target, 15) + [
        "/usr/local/bin/fuwu-deploy", target.project, target.channel, version, artifact, sha256, str(size),
    ]
    try:
        with subprocess.Popen(
            command, stdin=source, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            cwd=target.identity_file.parent, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "SSH_ASKPASS_REQUIRE": "never"},
        ) as process:
            try:
                reply = _read_reply(process)
            finally:
                # 超时或异常回执时先终止 SSH，随后由上下文管理器回收进程。
                if process.poll() is None:
                    process.kill()
    except subprocess.TimeoutExpired:
        raise ReleaseError("deploy_ssh_timeout", "deployment over SSH timed out", 504) from None
    except (OSError, ValueError):
        raise ReleaseError("deploy_ssh_unavailable", "deployment over SSH is unavailable", 503) from None
    if process.returncode in _RECEIVER_ERRORS:
        raise ReleaseError(*_RECEIVER_ERRORS[process.returncode])
    if process.returncode or reply not in _REPLIES:
        raise _ssh_error()
