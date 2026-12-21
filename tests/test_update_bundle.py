"""验证发布包在切换版本后仍能服务上一版已打开的标签页。"""
import hashlib
import io
import json
import tarfile

import pytest

from scripts import build_update_bundle as bundle

BUTTON = "js/button-CCt6yGUk.js"
SCRIPT = "jse/index-index-BDsawGRw.js"
STYLE = "css/theme-toggle-BKQ46UDU.css"
CURRENT = "js/button-ffT8aJGr.js"
OLD_SHA = "a" * 40


def digest(content):
    return hashlib.sha256(content).hexdigest()


def previous(tmp_path, files, version="0.2.8", **metadata):
    name = f"fuwu-update-{version}.tar.gz"
    manifest = dict(formatVersion=1, project="fuwu", tag=f"v{version}", version=version, revision=OLD_SHA)
    manifest.update(metadata)
    with tarfile.open(tmp_path / name, "w:gz") as ar:
        for path, data in [("fuwu-update.json", json.dumps(manifest).encode()),
                           *((f"{bundle.FRONTEND_DIST}/{key}", value) for key, value in files.items())]:
            entry = tarfile.TarInfo(path)
            if data is None:
                entry.type = tarfile.SYMTYPE
                entry.linkname = "index.html"
                ar.addfile(entry)
            else:
                entry.size = len(data)
                ar.addfile(entry, io.BytesIO(data))
    raw = (tmp_path / name).read_bytes()
    release = dict(tagName=f"v{version}", isDraft=False, isPrerelease=False,
                   assets=[dict(name=name, size=len(raw), digest="sha256:" + digest(raw))])
    (tmp_path / "release.json").write_text(json.dumps(release))
    return tmp_path


@pytest.fixture
def dist(tmp_path):
    root = tmp_path / "dist"
    (root / "js").mkdir(parents=True)
    (root / "index.html").write_bytes(b"current")
    (root / CURRENT).write_bytes(b"current-button")
    return root


def test_previous_lazy_chunks_survive_without_replacing_entrypoints(tmp_path, dist):
    old = previous(tmp_path, {BUTTON: b"old", SCRIPT: b"entry", STYLE: b"css", CURRENT: b"current-button",
                              "index.html": b"old", "_app.config.js": b"config", "js/dev.js": b"dev",
                              BUTTON + ".map": b"map", "js/../../unsafe-AAAA1234.js": b"outside"})
    native = bundle.include_previous_assets(dist, old, "0.2.9", OLD_SHA)
    assert native == {CURRENT: digest(b"current-button")}
    assert (dist / BUTTON).read_bytes() == b"old"
    assert (dist / SCRIPT).read_bytes() == b"entry"
    assert (dist / STYLE).read_bytes() == b"css"
    assert (dist / "index.html").read_bytes() == b"current"
    assert not (dist / "_app.config.js").exists()
    assert not (dist / (BUTTON + ".map")).exists()
    assert not (dist / "js/dev.js").exists()
    assert not (tmp_path / "unsafe-AAAA1234.js").exists()


def test_rollover_keeps_only_one_generation(tmp_path, dist):
    old = previous(tmp_path, {BUTTON: b"old", SCRIPT: b"older"}, "0.2.9",
                   frontendAssets={BUTTON: digest(b"old")})
    bundle.include_previous_assets(dist, old, "0.3.0", OLD_SHA)
    assert (dist / BUTTON).read_bytes() == b"old"
    assert not (dist / SCRIPT).exists()


@pytest.mark.parametrize("failure", ["collision", "link", "sha", "revision", "wrong-tag",
                                     "prerelease", "missing-index", "bad-index", "empty"])
def test_refuse_unverified_or_conflicting_assets(tmp_path, dist, failure):
    files = {BUTTON: b"old"}
    if failure == "link":
        files[BUTTON] = None
    if failure == "collision":
        files[CURRENT] = b"different"
    if failure == "empty":
        files.clear()
    indexed = failure in ("missing-index", "bad-index")
    options = {"frontendAssets": {BUTTON: digest(b"incorrect")}} if failure == "bad-index" else {}
    old = previous(tmp_path, files, "0.2.9" if indexed else "0.2.8", **options)
    path = old / "release.json"
    data = json.loads(path.read_text())
    if failure == "sha":
        data["assets"][0]["digest"] = "sha256:" + "0" * 64
    if failure == "prerelease":
        data["isPrerelease"] = True
    if failure == "wrong-tag":
        data["tagName"] = "v0.2.7"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        bundle.include_previous_assets(dist, old, "0.3.0" if indexed else "0.2.9",
                                       "b" * 40 if failure == "revision" else OLD_SHA)
    assert (dist / CURRENT).read_bytes() == b"current-button"


def test_budget_excludes_inherited_files(tmp_path, dist, monkeypatch):
    monkeypatch.setattr(bundle, "MAX_ASSET_BYTES", 32)
    files = {BUTTON: b"a" * 24, SCRIPT: b"b" * 24}
    old = previous(tmp_path, files, "0.2.9", frontendAssets={BUTTON: digest(files[BUTTON])})
    bundle.include_previous_assets(dist, old, "0.3.0", OLD_SHA)
    assert (dist / BUTTON).read_bytes() == files[BUTTON]
    assert not (dist / SCRIPT).exists()


def test_budget_rejects_oversized_native_set(tmp_path, dist, monkeypatch):
    monkeypatch.setattr(bundle, "MAX_ASSET_BYTES", 32)
    files = {BUTTON: b"a" * 17, SCRIPT: b"b" * 16}
    old = previous(tmp_path, files, "0.2.9", frontendAssets={k: digest(v) for k, v in files.items()})
    with pytest.raises(ValueError, match="asset budget"):
        bundle.include_previous_assets(dist, old, "0.3.0", OLD_SHA)
    assert not (dist / BUTTON).exists()
    assert not (dist / SCRIPT).exists()


def test_budget_limits_current_build_independently(tmp_path, dist, monkeypatch):
    monkeypatch.setattr(bundle, "MAX_ASSET_BYTES", 32)
    (dist / CURRENT).write_bytes(b"x" * 33)
    old = previous(tmp_path, {BUTTON: b"old"})
    with pytest.raises(ValueError, match="current frontend exceeds asset budget"):
        bundle.include_previous_assets(dist, old, "0.2.9", OLD_SHA)


def test_three_releases_keep_only_native_and_immediate_predecessor(tmp_path, dist):
    """连续打包两次，检查实际输出和下一轮索引，避免把继承资源再次发布。"""
    (dist / "css").mkdir()
    (dist / STYLE).write_bytes(b"shared")
    old = previous(tmp_path, {BUTTON: b"old", SCRIPT: b"old-entry", STYLE: b"shared"})
    index = bundle.include_previous_assets(dist, old, "0.2.9", OLD_SHA)
    assert index == {CURRENT: digest(b"current-button"), STYLE: digest(b"shared")}

    def files(root):
        return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}

    middle = files(dist)
    assert middle[BUTTON] == b"old" and middle[SCRIPT] == b"old-entry"
    previous(tmp_path, middle, "0.2.9", frontendAssets=index)
    new = tmp_path / "next"
    (new / "js").mkdir(parents=True)
    (new / "css").mkdir()
    (new / "index.html").write_bytes(b"new")
    (new / STYLE).write_bytes(b"shared")
    latest = "js/button-Xy123456.js"
    (new / latest).write_bytes(b"new-button")
    native = bundle.include_previous_assets(new, tmp_path, "0.3.0", OLD_SHA)
    assert files(new) == {"index.html": b"new", latest: b"new-button",
                          CURRENT: b"current-button", STYLE: b"shared"}
    assert native == {latest: digest(b"new-button"), STYLE: digest(b"shared")}
