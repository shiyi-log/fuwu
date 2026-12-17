"""读取服务端批准的安装规则，按项目固定制品、安装脚本和本机健康检查。"""

from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path
from typing import Any

from .errors import ReleaseError
from .projects import normalize_repository, validate_project_id
from .runtime_config import runtime_root
from .ssh_deploy import validate_artifact_name
from .validation import json_bytes, safe_digest, validate_channel, validate_revision, validate_version


_EXAMPLES = Path(__file__).resolve().with_name("install_examples")
_BUILTINS = {"heyue-nile.sh", "tron.sh", "python-web.sh"}
_REQUIRED = {"name", "repository", "channel", "version", "revision", "artifact", "sha256",
             "size", "port", "healthPath", "root", "install"}


def _read(path: Path, *, config: bool = False) -> str:
    # 通过打开的描述符核对文件和权限，避免把配置外的文件当作安装脚本。
    if not path.is_absolute() or path.resolve() != path:
        raise ValueError
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        parent, info = path.parent.stat(), os.fstat(fd)
        if (parent.st_uid not in {0, os.geteuid()} or parent.st_mode & 0o022
                or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid not in {0, os.geteuid()} or info.st_mode & 0o022
                or (config and stat.S_IMODE(info.st_mode) != 0o600)):
            raise ValueError
        limit = 1024 * 1024 if config else 64 * 1024
        data = stream.read(limit + 1)
    if not data.strip() or b"\x00" in data or len(data) > limit:
        raise ValueError
    return data.decode("utf-8")


def _unique(pairs):
    # JSON 重复键会静默覆盖首条授权，项目 ID 和配置字段都必须唯一。
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def _script(directory: Path, name: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,251}\.sh", name):
        raise ValueError
    return _read((_EXAMPLES if name in _BUILTINS else directory) / name)


def _profile(project: str, row: dict, directory: Path) -> dict[str, Any]:
    validate_project_id(project)
    if (not isinstance(row, dict) or set(row) - {"rollback"} != _REQUIRED
            or any(not isinstance(v, str) for k, v in row.items() if k not in {"port", "size"})
            or not row["name"].strip() or len(row["name"]) > 120 or not row["name"].isprintable()
            or type(row["size"]) is not int or not 0 < row["size"] < 2**63
            or type(row["port"]) is not int or not 1 <= row["port"] <= 65535
            or not re.fullmatch("[0-9a-f]{64}", row["sha256"])
            or not re.fullmatch(r"/opt/[a-zA-Z0-9][a-zA-Z0-9._-]{0,254}", row["root"]) or ".." in row["root"]
            or not re.fullmatch(r"/(?:[a-zA-Z0-9_.-]+/)*[a-zA-Z0-9_.-]*", row["healthPath"])
            or ".." in row["healthPath"] or "//" in row["healthPath"]):
        raise ValueError
    version = validate_version(row["version"])
    validate_channel(row["channel"])
    validate_artifact_name(row["artifact"])
    record = {**row, "repository": normalize_repository(row["repository"]),
              "revision": validate_revision(row["revision"])}
    if row["install"] in {"heyue-nile.sh", "tron.sh"}:
        heyue = row["install"] == "heyue-nile.sh"
        expected = "heyue" if heyue else "tron"
        if (project != expected or record["repository"] != f"shiyi-log/{expected}"
                or row["channel"] != "stable" or row["artifact"] != f"{expected}-python-{version}.tar.gz"
                or (not heyue and "." in row["root"])
                or (row["port"], row["healthPath"]) != ((2222, "/api/health") if heyue else (18080, "/"))):
            raise ValueError
        if heyue:
            record["name"] += "（仅限 Nile 测试网）"
    if row["install"] == "python-web.sh" and (row["port"] < 1024 or not row["artifact"].endswith(".pyz")):
        raise ValueError
    record["install"] = _script(directory, row["install"])
    if "rollback" in row:
        if row["rollback"] in _BUILTINS:
            raise ValueError
        record["rollback"] = _script(directory, row["rollback"])
    # 同名脚本内容变更也要重新审批，不能用旧机器上的脚本执行新的安装计划。
    record["hash"] = safe_digest(json_bytes({"project": project, **record}))
    return record


def load_profiles() -> dict[str, dict[str, Any]]:
    try:
        override = os.environ.get("FUWU_INSTALL_PROFILES")
        path = Path(override) if override else runtime_root() / "secrets" / "install-profiles.json"
        try:
            raw = _read(path, config=True)
        except FileNotFoundError:
            return {}
        data = json.loads(raw, object_pairs_hook=_unique)
        if not isinstance(data, dict):
            raise ValueError
        profiles = {}
        roots, ports = set(), set()
        for project, row in data.items():
            profile = _profile(project, row, path.parent)
            # Heyue 的 API 和 Web 监听不同端口，两者均不能与其他项目重叠。
            reserved = {profile["port"]}
            if row["install"] == "heyue-nile.sh":
                reserved.add(2221)
            if profile["root"] in roots or ports & reserved:
                raise ValueError
            roots.add(profile["root"])
            ports.update(reserved)
            profiles[project] = profile
        return profiles
    except (OSError, ValueError, RuntimeError, ReleaseError):
        raise ReleaseError("install_profile_unavailable", "请检查服务端安装配置、脚本和文件权限。", 503) from None


def receiver_profiles(profiles: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """只下发执行所需字段，保留控制端计算的配置摘要。"""
    return {project: {k: v for k, v in profile.items() if k not in {"name", "repository"}}
            for project, profile in profiles.items()}


def draft_profiles(database: Path, versions: dict[str, str]) -> dict:
    """从已发布记录生成待审核草稿，不写入配置目录，也不改变安装授权。"""
    import sqlite3
    from contextlib import closing

    result = {}
    with closing(sqlite3.connect(database.resolve(strict=True).as_uri() + "?mode=ro", uri=True)) as conn:
        for project, version in versions.items():
            if project not in {"heyue", "tron"}:
                raise ValueError
            validate_version(version)
            artifact = f"{project}-python-{version}.tar.gz"
            repository = "shiyi-log/" + project
            row = conn.execute(
                "SELECT r.revision,a.size,a.sha256 FROM releases r JOIN projects p ON r.project_id=p.id "
                "JOIN artifacts a ON r.id=a.release_id WHERE r.project_id=? AND r.repository=? AND p.active=1 "
                "AND p.repository=r.repository AND r.status='published' AND r.channel='stable' AND r.version=? AND a.name=?",
                (project, repository, version, artifact),
            ).fetchone()
            if not row:
                raise ValueError
            heyue = project == "heyue"
            result[project] = {
                "name": "Heyue" if heyue else "TRON", "repository": repository, "version": version,
                "channel": "stable", "revision": row[0], "size": row[1], "sha256": row[2], "artifact": artifact,
                "root": "/opt/heyue-python" if heyue else "/opt/tron-fuwu", "port": 2222 if heyue else 18080,
                "healthPath": "/api/health" if heyue else "/", "install": "heyue-nile.sh" if heyue else "tron.sh",
            }
    return result


if __name__ == "__main__":
    import argparse
    import sqlite3

    parser = argparse.ArgumentParser(description="只读生成指定版本的安装规则草稿，结果须人工审阅。")
    parser.add_argument("--database", type=Path, required=True, help="Fuwu 发行数据库")
    parser.add_argument("--heyue-nile", metavar="版本", help="仅供 Heyue 专用测试机")
    parser.add_argument("--tron", metavar="版本", help="TRON 本机 Docker 安装")
    args = parser.parse_args()
    selected = {k: v for k, v in {"heyue": args.heyue_nile, "tron": args.tron}.items() if v}
    if not selected:
        parser.error("至少指定一个项目的数字版本。")
    try:
        print(json.dumps(draft_profiles(args.database, selected), ensure_ascii=False, indent=2))
    except (OSError, sqlite3.Error, ReleaseError, ValueError):
        parser.error("无法读取指定的 stable 发行，请检查数据库、项目、版本和制品。")
