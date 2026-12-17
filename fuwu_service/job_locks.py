"""发行同步与服务器部署使用同一个持久化目录，按任务类型分别加锁。"""

import fcntl
import hashlib
import os
import stat
from typing import BinaryIO

from .errors import ReleaseError
from .runtime_config import release_sync_directory


def acquire_job_lock(name: str = "jobs.lock", *, blocking: bool = True) -> BinaryIO:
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


def machine_key(token: str) -> str:
    """使用稳定的托管实例绑定，导入目标、渠道或项目的变化不影响机器锁。"""
    return hashlib.sha256(token.encode()).hexdigest()


def machine_lock(token: str) -> BinaryIO:
    return acquire_job_lock("machine-" + machine_key(token) + ".lock", blocking=False)
