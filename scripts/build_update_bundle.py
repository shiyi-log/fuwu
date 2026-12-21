#!/usr/bin/env python3
"""使用精确提交和上一正式版的指纹资源构建 Fuwu 在线更新包。"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import tomllib
from pathlib import Path
from typing import BinaryIO


ROOT = Path(__file__).resolve().parents[1]
VERSION_RE = re.compile(r"^[0-9]\.[0-9]\.[0-9]$")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
SOURCE_FILES = (".python-version", "manage.py", "pyproject.toml", "uv.lock",
                "scripts/fuwu-deploy", "scripts/examples/deploy-release-file")
SOURCE_DIRS = ("config", "fuwu_service", "release_api")
FRONTEND_DIST = "frontend/apps/web-antd/dist"


# Vite 输出的指纹文件可以跨版本并存。入口 HTML、固定名称配置和源码映射只取本次构建。
ASSET_RE = re.compile(r"(?:(?:js|jse)/[\w.-]+-[\w-]{8}\.js|css/[\w.-]+-[\w-]{8}\.css)", re.ASCII)
MAX_ASSET_BYTES = 64 * 1024 * 1024
MAX_BUNDLE_BYTES = 1 << 30


def previous_version(version: str) -> str:
    if not VERSION_RE.fullmatch(version) or version == "0.0.0":
        raise ValueError("invalid release version")
    return ".".join(f"{int(version.replace('.', '')) - 1:03d}")


def include_previous_assets(dist: Path, previous: Path, version: str, revision: str) -> dict[str, str]:
    """校验上一正式包并复用它自身构建的资源，返回本代清单供下一次升级使用。"""
    old = previous_version(version)
    archive_name = f"fuwu-update-{old}.tar.gz"
    release = json.loads((previous / "release.json").read_text(encoding="utf-8"))
    if (release.get("tagName") != f"v{old}" or release.get("isDraft") is not False
            or release.get("isPrerelease") is not False or not SHA_RE.fullmatch(revision)):
        raise ValueError("expected the previous stable release")
    assets = [item for item in release["assets"] if item.get("name") == archive_name]
    path = previous / archive_name
    if len(assets) != 1 or not 0 < path.stat().st_size == assets[0]["size"] <= MAX_BUNDLE_BYTES:
        raise ValueError("previous update bundle size does not match the release")
    with path.open("rb") as stream:
        if assets[0]["digest"] != "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest():
            raise ValueError("previous update bundle does not match the release")

    native = {}
    native_bytes = 0
    for entry in dist.rglob("*"):
        if entry.is_symlink():
            raise ValueError("frontend assets cannot contain symlinks")
        key = entry.relative_to(dist).as_posix()
        if entry.is_file() and ASSET_RE.fullmatch(key):
            native_bytes += entry.stat().st_size
            if native_bytes > MAX_ASSET_BYTES:
                raise ValueError("current frontend exceeds asset budget")
            native[key] = hashlib.sha256(entry.read_bytes()).hexdigest()
    if not native:
        raise ValueError("current frontend asset list is empty")

    with tarfile.open(path, "r:gz") as archive:
        manifest = archive.getmember("fuwu-update.json")
        if not manifest.isfile() or not 0 < manifest.size <= 1024 * 1024:
            raise ValueError("invalid previous update manifest")
        meta = json.load(archive.extractfile(manifest))
        if (meta.get("formatVersion") != 1 or meta.get("project") != "fuwu"
                or meta.get("version") != old or meta.get("tag") != f"v{old}"
                or meta.get("revision") != revision):
            raise ValueError("previous update manifest does not match the tag")
        # 0.2.8 尚未携带兼容资源。后续只读取索引内的本代文件，避免将更早的版本继续带入。
        members = {}
        for item in archive:
            if not item.name.startswith(FRONTEND_DIST + "/"):
                continue
            key = item.name.removeprefix(FRONTEND_DIST + "/")
            if not ASSET_RE.fullmatch(key):
                continue
            if not item.isfile() or key in members or item.size <= 0:
                raise ValueError("invalid previous frontend asset")
            members[key] = item
        index = dict.fromkeys(members) if old == "0.2.8" else meta.get("frontendAssets")
        if not isinstance(index, dict) or not index or not index.keys() <= members.keys():
            raise ValueError("invalid previous frontend asset index")
        # 单代限额只约束本次会读取的文件，已淘汰的一代不参与累加。
        if sum(members[key].size for key in index) > MAX_ASSET_BYTES:
            raise ValueError("previous frontend exceeds asset budget")
        for key, expected in index.items():
            data = archive.extractfile(members[key]).read()
            actual = hashlib.sha256(data).hexdigest()
            if old != "0.2.8" and expected != actual:
                raise ValueError(f"previous frontend asset digest mismatch: {key}")
            if key in native:
                if native[key] != actual:
                    raise ValueError(f"frontend asset name collision: {key}")
                continue
            target = dist / key
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                stream.write(data)
    return native


def run(
    command: list[str],
    *,
    cwd: Path,
    stdout: BinaryIO | None = None,
    env: dict[str, str] | None = None,
) -> None:
    subprocess.run(command, cwd=cwd, check=True, stdout=stdout, env=env)


def git_text(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def source_version(source_sha: str) -> str:
    raw = subprocess.check_output(
        ["git", "show", f"{source_sha}:pyproject.toml"], cwd=ROOT
    )
    return tomllib.loads(raw.decode("utf-8"))["project"]["version"]


def normalize_tarinfo(info: tarfile.TarInfo) -> tarfile.TarInfo:
    info.uid = 0
    info.gid = 0
    info.uname = ""
    info.gname = ""
    info.mtime = 0
    info.pax_headers = {}
    return info


def add_tree(archive: tarfile.TarFile, bundle_root: Path, relative: str) -> None:
    source = bundle_root / relative
    paths = [source]
    if source.is_dir():
        paths = [source]
        for current, directories, files in os.walk(source):
            directories.sort()
            files.sort()
            current_path = Path(current)
            paths.extend(current_path / name for name in directories)
            paths.extend(current_path / name for name in files)

    for path in paths:
        if path.is_symlink():
            raise ValueError(f"update bundle cannot contain symlinks: {path}")
        arcname = path.relative_to(bundle_root).as_posix()
        info = normalize_tarinfo(archive.gettarinfo(str(path), arcname=arcname))
        info.mode = stat.S_IMODE(path.stat().st_mode)
        if path.is_file():
            with path.open("rb") as stream:
                archive.addfile(info, stream)
        else:
            archive.addfile(info)


def validate_bundle(bundle_path: Path, expected: dict[str, object]) -> None:
    required = {
        "fuwu-update.json",
        *SOURCE_FILES,
        *SOURCE_DIRS,
        f"{FRONTEND_DIST}/index.html",
    }
    with tarfile.open(bundle_path, "r:gz") as archive:
        members = archive.getmembers()
        names = {member.name for member in members}
        if not required.issubset(names):
            missing = sorted(required - names)
            raise ValueError(f"update bundle is incomplete: {', '.join(missing)}")
        if any(member.issym() or member.islnk() for member in members):
            raise ValueError("update bundle cannot contain links")
        metadata = json.load(archive.extractfile("fuwu-update.json"))
        if metadata != expected:
            raise ValueError("update bundle metadata did not match the selected source")


def build(args: argparse.Namespace) -> Path:
    source_sha = args.source_sha
    if not SHA_RE.fullmatch(source_sha):
        raise ValueError("source SHA must be a full lowercase commit SHA")
    if git_text("rev-parse", "--verify", f"{source_sha}^{{commit}}") != source_sha:
        raise ValueError("source SHA did not resolve to the requested commit")
    if git_text("rev-parse", "HEAD") != source_sha:
        raise ValueError("build checkout HEAD does not match the requested source SHA")

    version = source_version(source_sha)
    if not VERSION_RE.fullmatch(version) or args.version != version:
        raise ValueError("requested version does not match the source pyproject.toml")
    if args.tag != f"v{version}":
        raise ValueError("release tag must exactly match v<source version>")

    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    archive_name = f"fuwu-update-{version}.tar.gz"
    bundle_path = output_dir / archive_name
    expected_metadata: dict[str, object] = {
        "formatVersion": 1,
        "project": "fuwu",
        "version": version,
        "tag": args.tag,
        "revision": source_sha,
    }

    with tempfile.TemporaryDirectory(prefix="fuwu-update-build-") as temporary:
        temporary_path = Path(temporary)
        checkout = temporary_path / "source"
        checkout.mkdir()
        source_tar = temporary_path / "source.tar"
        with source_tar.open("wb") as stream:
            run(["git", "archive", "--format=tar", source_sha], cwd=ROOT, stdout=stream)
        with tarfile.open(source_tar, "r:") as source_archive:
            source_archive.extractall(checkout, filter="data")

        for relative in (*SOURCE_FILES, *SOURCE_DIRS):
            if not (checkout / relative).exists():
                raise ValueError(f"required source path is missing: {relative}")

        built_dist = checkout / FRONTEND_DIST
        if args.frontend_dist:
            frontend_dist = args.frontend_dist.resolve()
            if not (frontend_dist / "index.html").is_file():
                raise ValueError("provided frontend build is missing dist/index.html")
            if built_dist.exists():
                shutil.rmtree(built_dist)
            shutil.copytree(frontend_dist, built_dist)
        else:
            frontend = checkout / "frontend"
            install_env = os.environ.copy()
            install_env["CI"] = "true"
            run(
                ["pnpm", "install", "--frozen-lockfile"],
                cwd=frontend,
                env=install_env,
            )
            run(["pnpm", "--filter", "@vben/web-antd", "build"], cwd=frontend)

        if not (built_dist / "index.html").is_file():
            raise ValueError("frontend build did not produce dist/index.html")

        bundle_root = temporary_path / "bundle"
        bundle_root.mkdir()
        for relative in SOURCE_FILES:
            (bundle_root / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(checkout / relative, bundle_root / relative)
        for relative in SOURCE_DIRS:
            shutil.copytree(checkout / relative, bundle_root / relative, symlinks=True)
        shutil.copytree(built_dist, bundle_root / FRONTEND_DIST, symlinks=True)
        old_tag = "v" + previous_version(version)
        previous_sha = git_text("rev-parse", "--verify", f"refs/tags/{old_tag}^{{commit}}")
        run(["git", "merge-base", "--is-ancestor", previous_sha, source_sha], cwd=ROOT)
        expected_metadata["frontendAssets"] = include_previous_assets(
            bundle_root / FRONTEND_DIST, args.previous_release_dir, version, previous_sha,
        )
        (bundle_root / "fuwu-update.json").write_text(
            json.dumps(expected_metadata, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )

        with bundle_path.open("wb") as raw_stream:
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw_stream, mtime=0) as gzip_stream:
                with tarfile.open(fileobj=gzip_stream, mode="w|", format=tarfile.PAX_FORMAT) as archive:
                    for relative in ("fuwu-update.json", *SOURCE_FILES, *SOURCE_DIRS, FRONTEND_DIST):
                        add_tree(archive, bundle_root, relative)

    validate_bundle(bundle_path, expected_metadata)
    digest = hashlib.sha256(bundle_path.read_bytes()).hexdigest()
    (output_dir / "SHA256SUMS").write_text(
        f"{digest}  {archive_name}\n", encoding="ascii"
    )
    print(f"Built {bundle_path} ({bundle_path.stat().st_size} bytes)")
    print(f"SHA256 {digest}")
    return bundle_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument(
        "--frontend-dist",
        type=Path,
        help="Reuse a frontend dist directory built for the exact source commit",
    )
    parser.add_argument("--previous-release-dir", type=Path, required=True,
                        help="Directory containing release.json and the previous official update archive")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist")
    return parser.parse_args()


if __name__ == "__main__":
    try:
        build(parse_args())
    except (OSError, subprocess.CalledProcessError, KeyError, ValueError, tarfile.TarError) as error:
        raise SystemExit(f"update bundle build failed: {error}") from None
