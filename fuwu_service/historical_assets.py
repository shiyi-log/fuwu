"""旧管理台的按需资源读取，仅使用主机上已安装版本的本代清单。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from functools import lru_cache
from pathlib import Path

from .validation import VERSION_RE
from .version import __version__

_DIST = Path("frontend/apps/web-antd/dist")
_ASSET = re.compile(r"/(?:(?:js|jse)/[\w.-]+-[\w-]{8}\.js|css/[\w.-]+-[\w-]{8}\.css)", re.ASCII)


def _version_key(tag: str) -> tuple[int, ...]:
    # 历史安装目录沿用更新器的三段版本规则，多位数字不能按文件名排序。
    if not tag.startswith("v") or len(tag) > 255 or not VERSION_RE.fullmatch(tag[1:]):
        return ()
    return tuple(int(part) for part in tag[1:].split("."))


def _protected(path: Path, *, limit: int = 0) -> os.stat_result:
    info = path.lstat()
    if info.st_uid != os.geteuid() or info.st_mode & 0o022:
        raise OSError
    if limit:
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
            raise OSError
    elif not stat.S_ISDIR(info.st_mode):
        raise OSError
    return info


def _index(manifest: Path) -> dict[str, str]:
    meta = json.loads(manifest.read_bytes())
    tag = manifest.parent.name
    if (not isinstance(meta, dict) or meta.get("formatVersion") != 1 or meta.get("project") != "fuwu"
            or meta.get("tag") != tag or meta.get("version") != tag[1:]
            or not isinstance(meta.get("revision"), str) or not re.fullmatch("[0-9a-f]{40}", meta["revision"])
            or not isinstance(meta.get("frontendAssets"), dict)):
        return {}
    return meta["frontendAssets"]


@lru_cache(maxsize=1)
def _catalog(snapshot: tuple[tuple[Path, int, int, int, int], ...]) -> dict[str, tuple[Path, str]]:
    # 只保留当前清单集合的索引。顺序查找不会互相驱逐，文件内容不进缓存。
    catalog: dict[str, tuple[Path, str]] = {}
    for manifest, *_ in snapshot:
        try:
            for key, digest in _index(manifest).items():
                if (len(key) <= 254 and _ASSET.fullmatch("/" + key)
                        and isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest)):
                    catalog.setdefault(key, (manifest.parent, digest))
        except (OSError, ValueError, RecursionError):
            continue
    return catalog


def read_historical_asset(path: str) -> bytes | None:
    """活动目录未命中时按原指纹查找。禁止复制历史目录或发布未列入索引的继承文件。"""
    configured = os.environ.get("FUWU_INSTALL_ROOT")
    if not configured or len(path) > 255 or not _ASSET.fullmatch(path):
        return None
    key = path[1:]
    root = Path(configured)
    releases = root / "releases"
    current = "v" + __version__
    current_key = _version_key(current)
    try:
        if not root.is_absolute() or root.resolve(strict=True) != root or not current_key:
            return None
        _protected(root)
        _protected(releases)
        active = releases / current
        _protected(active)
        if (root / "current").resolve(strict=True) != active or (active / _DIST / key).exists():
            return None
        versions = sorted(
            ((version, v) for v in releases.iterdir() if (version := _version_key(v.name)) and version < current_key),
            reverse=True,
        )
    except (OSError, RuntimeError):
        return None
    snapshot = []
    for _, release in versions:
        try:
            _protected(release)
            manifest = release / "fuwu-update.json"
            info = _protected(manifest, limit=1024 * 1024)
            snapshot.append((manifest, info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size))
        except OSError:
            continue
    match = _catalog(tuple(snapshot)).get(key)
    if match is None:
        return None
    release, digest = match
    try:
        parent = release
        for part in (_DIST / key).parent.parts:
            parent = parent / part
            _protected(parent)
        asset = release / _DIST / key
        _protected(asset, limit=64 * 1024 * 1024)
        data = asset.read_bytes()
        return data if hashlib.sha256(data).hexdigest() == digest else None
    except OSError:
        return None
