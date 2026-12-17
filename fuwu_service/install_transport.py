"""通过受控 SSH 连接查询安装状态并交付单个已验证的发行制品。"""
from __future__ import annotations

import os
import re
import selectors
import subprocess
import time
from typing import BinaryIO

from .errors import ReleaseError
from .ssh_deploy import DeployTarget, _check_target, _config_error, _ssh_command, validate_artifact_name
from .validation import validate_revision, validate_version


_PROBE_TIMEOUT = 20
_INSTALL_TIMEOUT = 3600
_RECEIVER = "/usr/local/bin/fuwu-install"
_PROBE_REPLIES = {
    b"FUWU_FREE": "free",
    b"FUWU_OCCUPIED": "occupied",
    b"FUWU_INCOMPATIBLE": "incompatible",
    b"FUWU_BUSY": "busy",
}
_INSTALLED = b"FUWU_INSTALL_OK"
_MAX_REPLY = max(map(len, (*_PROBE_REPLIES, _INSTALLED))) + 2
_INSTALL_ERRORS = {
    21: ("install_target_busy", "目标服务器正在执行安装任务。", 409),
    22: ("install_artifact_mismatch", "目标服务器校验安装包失败。", 502),
    23: ("install_profile_unavailable", "目标服务器的安装配置不可用。", 409),
    24: ("install_hook_failed", "项目安装脚本执行失败，请检查服务器。", 502),
    25: ("install_health_failed", "项目安装后健康检查失败。", 502),
    26: ("install_already_present", "该服务器已安装此项目，请重新选择服务器。", 409),
}


def _failure(probing: bool) -> ReleaseError:
    if probing:
        return ReleaseError("install_probe_failed", "无法确认服务器的项目安装状态。", 502)
    return ReleaseError("install_ssh_failed", "未收到有效的安装结果，请先核对服务器。", 502)


def _read_reply(process: subprocess.Popen[bytes], timeout: int) -> bytes:
    # 同一截止时间涵盖回执和退出，避免对端提前关闭输出后一直占用任务。
    deadline = time.monotonic() + timeout
    reply = bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not selector.select(remaining):
                raise subprocess.TimeoutExpired(process.args, timeout)
            block = os.read(process.stdout.fileno(), _MAX_REPLY + 1 - len(reply))
            if not block:
                break
            reply.extend(block)
            if len(reply) > _MAX_REPLY:
                raise ValueError
    process.wait(timeout=max(0, deadline - time.monotonic()))
    # 只允许一个行尾，不能用 strip 把多行回执误判为安装成功。
    return bytes(reply).removesuffix(b"\r\n") if reply.endswith(b"\r\n") else bytes(reply).removesuffix(b"\n")


def _exchange(target: DeployTarget, profile_hash: str, *, source: BinaryIO | None = None,
              arguments: tuple[str, ...] = ()) -> tuple[int, bytes]:
    if not isinstance(profile_hash, str) or not re.fullmatch("[0-9a-f]{64}", profile_hash):
        raise ReleaseError("install_invalid", "安装配置摘要无效。", 422)
    try:
        _check_target(target)
    except (OSError, ValueError, RuntimeError):
        raise _config_error() from None

    probing = not arguments
    operation = "probe" if probing else "install"
    command = _ssh_command(target, 10 if probing else 15) + [
        _RECEIVER, operation, target.project, profile_hash, *arguments,
    ]
    try:
        with subprocess.Popen(
            command, stdin=subprocess.DEVNULL if probing else source, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            cwd=target.identity_file.parent, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "SSH_ASKPASS_REQUIRE": "never"},
        ) as process:
            try:
                reply = _read_reply(process, _PROBE_TIMEOUT if probing else _INSTALL_TIMEOUT)
            finally:
                if process.poll() is None:
                    process.kill()
            return process.returncode, reply
    except subprocess.TimeoutExpired:
        if probing:
            raise _failure(True) from None
        raise ReleaseError("install_ssh_timeout", "安装超时，服务器状态未确认，请先核实。", 504) from None
    except (OSError, ValueError):
        raise _failure(probing) from None


def probe(target: DeployTarget, profile_hash: str) -> str:
    """只有接收器明确确认空闲时才允许复用，旧机无接收器时标为不兼容。"""
    code, reply = _exchange(target, profile_hash)
    if code == 127 and not reply:
        return "incompatible"
    if code or reply not in _PROBE_REPLIES:
        raise _failure(True)
    return _PROBE_REPLIES[reply]


def install(target: DeployTarget, source: BinaryIO, *, version: str, artifact: str, sha256: str, size: int,
            revision: str, profile_hash: str) -> None:
    """通过标准输入发送已回卷的安装包，以回执及退出码共同确认健康检查成功。"""
    validate_version(version)
    validate_artifact_name(artifact)
    revision = validate_revision(revision)
    if (source is None or not isinstance(sha256, str) or not re.fullmatch("[0-9a-f]{64}", sha256)
            or type(size) is not int or not 0 < size <= 2**63 - 1):
        raise ReleaseError("invalid_deploy_artifact", "安装包信息无效。", 422)
    code, reply = _exchange(target, profile_hash, source=source,
                            arguments=(target.channel, version, artifact, sha256, str(size), revision))
    if code in _INSTALL_ERRORS:
        raise ReleaseError(*_INSTALL_ERRORS[code])
    if code or reply != _INSTALLED:
        raise _failure(False)
