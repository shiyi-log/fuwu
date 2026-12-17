#!/usr/bin/python3 -I
"""目标机初装入口。只执行管理员预置的脚本，制品、项目和端口均须与本机配置一致。"""

import fcntl
import hashlib
import http.client
import json
import os
import re
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path


CONFIG = Path("/etc/fuwu-install/profiles.json")
STATE = Path("/var/lib/fuwu-install")
OLD_RELEASES = Path("/srv/fuwu-releases")
ROOT_BASE = Path("/opt")
OWNER = 0
INSTALL_TIMEOUT = 2400
HEALTH_TIMEOUT = 120
BUSY, MISMATCH, UNAVAILABLE, FAILED, UNHEALTHY, OCCUPIED = range(21, 27)
PROBES = {0: "FUWU_FREE", OCCUPIED: "FUWU_OCCUPIED", BUSY: "FUWU_BUSY", UNAVAILABLE: "FUWU_INCOMPATIBLE"}
FIELDS = ("channel", "version", "artifact", "sha256", "size", "revision")


def private(path, directory):
    info = path.lstat()
    if (path.resolve(strict=True) != path or info.st_uid != OWNER
            or stat.S_IMODE(info.st_mode) != (0o700 if directory else 0o600)
            or not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1)):
        raise ValueError


def load_profile(project, digest):
    private(CONFIG.parent, True)
    private(CONFIG, False)
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    profile = config[project]
    if (not isinstance(profile, dict)
            or set(profile) - {"rollback"} != {*FIELDS, "hash", "root", "port", "healthPath", "install"}
            or any(not isinstance(v, str) or "\0" in v for k, v in profile.items() if k not in ("size", "port"))
            or profile["hash"] != digest
            or profile["channel"] not in ("stable", "beta")
            or not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", profile["version"])
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,254}", profile["artifact"])
            or profile["artifact"] in ("SHA256SUMS", "manifest.json")
            or not re.fullmatch("[0-9a-f]{64}", profile["sha256"])
            or not re.fullmatch("[0-9a-f]{40}", profile["revision"])
            or type(profile["size"]) is not int or not 0 < profile["size"] < 2**63
            or type(profile["port"]) is not int or not 1 <= profile["port"] <= 65535
            or not re.fullmatch(r"/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]*", profile["healthPath"])
            or ".." in profile["healthPath"] or "//" in profile["healthPath"]
            or not re.fullmatch(re.escape(str(ROOT_BASE)) + r"/[a-zA-Z0-9][a-zA-Z0-9._-]*", profile["root"])
            or ".." in Path(profile["root"]).name or not profile["install"].strip()):
        raise ValueError
    return profile


def port_free(port):
    try:
        with socket.socket() as sock:
            sock.bind(("0.0.0.0", port))
        return True
    except OSError:
        return False


def occupied(project, profile):
    root = Path(profile["root"])
    if os.path.lexists(STATE / (project + ".json")):
        return True
    if os.path.lexists(root):
        return True
    old = OLD_RELEASES / project
    if old.exists() and any(os.path.lexists(item / "current") for item in old.iterdir()):
        return True
    return not port_free(profile["port"]) or (project == "heyue" and not port_free(2221))


def receive(source, artifact, profile):
    remaining = profile["size"]
    checksum = hashlib.sha256()
    with artifact.open("xb") as output:
        while remaining:
            data = source.read(min(1024 * 1024, remaining))
            if not data:
                return False
            checksum.update(data)
            output.write(data)
            remaining -= len(data)
    return not source.read(1) and checksum.hexdigest() == profile["sha256"]


def healthy(profile):
    # 只探测目标机自身。代理、跳转以及未返回 200 的初始化页面不能代替本地服务。
    deadline = time.monotonic() + HEALTH_TIMEOUT
    while True:
        conn = http.client.HTTPConnection("127.0.0.1", profile["port"], timeout=3)
        try:
            conn.request("GET", profile["healthPath"])
            if conn.getresponse().status == 200:
                return True
        except (OSError, http.client.HTTPException):
            pass
        finally:
            conn.close()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(2, remaining))


def run_script(script, artifact, profile, lock, timeout):
    # 参数与脚本分离，调用方只能提交与本机配置相同的元数据。子进程继承全机锁。
    try:
        # 脚本不出现在进程参数中，也不占用安装程序的标准输入。
        with tempfile.NamedTemporaryFile(dir=artifact.parent, delete=False) as hook:
            hook.write(script.encode("utf-8"))
        args = ["/bin/sh", "-e", hook.name, artifact, profile["version"], profile["channel"],
                profile["revision"], profile["root"], str(profile["port"])]
        with subprocess.Popen(
            args, cwd=artifact.parent, env={"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
                                           "HOME": "/root", "LANG": "C.UTF-8"},
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True, pass_fds=(lock.fileno(),),
        ) as process:
            try:
                return process.wait(timeout=timeout) == 0
            except subprocess.TimeoutExpired:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGKILL)
    except OSError:
        pass
    return False


def mark(project, profile, status):
    # 在执行脚本前落盘。异常退出或回滚后仍保留记录，需先人工核实才能再次使用该项目槽位。
    with tempfile.NamedTemporaryFile(dir=STATE, mode="w", delete=False) as output:
        json.dump({"status": status, "version": profile["version"], "hash": profile["hash"]}, output)
        output.flush()
        os.fsync(output.fileno())
    os.replace(output.name, STATE / (project + ".json"))
    directory = os.open(STATE, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def execute(args, source):
    operation, project, digest, *fields = args
    if (os.geteuid() != OWNER or (operation, len(fields)) not in (("probe", 0), ("install", 6))
            or not re.fullmatch("[a-z0-9][a-z0-9._-]{0,62}", project)
            or ".." in project or project.endswith((".", "-", "_")) or not re.fullmatch("[0-9a-f]{64}", digest)):
        return UNAVAILABLE
    profile = load_profile(project, digest)
    if fields and fields != [str(profile[key]) for key in FIELDS]:
        return UNAVAILABLE
    STATE.mkdir(mode=0o700, exist_ok=True)
    private(STATE, True)
    fd = os.open(STATE / "install.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+b") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return BUSY
        if occupied(project, profile):
            return OCCUPIED
        if operation == "probe":
            return 0
        with tempfile.TemporaryDirectory(dir=STATE) as directory:
            artifact = Path(directory) / profile["artifact"]
            if not receive(source, artifact, profile):
                return MISMATCH
            if occupied(project, profile):
                return OCCUPIED
            mark(project, profile, "uncertain")
            if not run_script(profile["install"], artifact, profile, lock, INSTALL_TIMEOUT):
                result = FAILED
            elif not healthy(profile):
                result = UNHEALTHY
            else:
                mark(project, profile, "installed")
                return 0
            if profile.get("rollback"):
                run_script(profile["rollback"], artifact, profile, lock, 300)
            return result


def main(args, source):
    try:
        result = execute(args, source)
    except (OSError, LookupError, TypeError, ValueError, RuntimeError):
        result = UNAVAILABLE
    if args[:1] == ["probe"]:
        print(PROBES[result])
        return 0
    if result == 0:
        print("FUWU_INSTALL_OK")
    return result


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(main(sys.argv[1:], sys.stdin.buffer))
