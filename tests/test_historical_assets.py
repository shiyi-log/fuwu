"""跨代标签页通过历史清单只读获取指纹资源。"""
import hashlib
import http.client
import json
from http.server import ThreadingHTTPServer
from threading import Thread

import pytest

from fuwu_service.historical_assets import read_historical_asset
from fuwu_service.server import ApiHandler

BUTTON = "js/button-CQhgJOzw.js"
STYLE = "css/basic-AAAABBBB.css"
DIST = "frontend/apps/web-antd/dist"
DATA = b"export const Button = 1;"


def create_version(root, version, assets):
    directory = root / "releases" / ("v" + version)
    dist = directory / DIST
    dist.mkdir(parents=True)
    for path, content in assets.items():
        (dist / path).parent.mkdir(parents=True, exist_ok=True)
        (dist / path).write_bytes(content)
    meta = dict(project="fuwu", formatVersion=1, version=version, tag="v" + version,
                revision="a" * 40, frontendAssets={k: hashlib.sha256(v).hexdigest() for k, v in assets.items()})
    (directory / "fuwu-update.json").write_text(json.dumps(meta))
    return directory


@pytest.fixture()
def layout(tmp_path, monkeypatch):
    current = create_version(tmp_path, "0.3.1", {"js/button-BBBBCCCC.js": b"current"})
    (tmp_path / "current").symlink_to(current, target_is_directory=True)
    monkeypatch.setenv("FUWU_INSTALL_ROOT", str(tmp_path))
    monkeypatch.setattr("fuwu_service.historical_assets.__version__", "0.3.1")
    historical = create_version(tmp_path, "0.2.9", {BUTTON: DATA, STYLE: b"body{}"})
    create_version(tmp_path, "0.3.0", {"js/button-FFFFCCCC.js": b"prev"})
    return historical


def test_on_demand_is_read_only(layout, tmp_path):
    active = tmp_path / "current" / DIST
    before = set(active.rglob("*"))
    assert read_historical_asset("/" + BUTTON) == DATA
    assert read_historical_asset("/" + STYLE) == b"body{}"
    assert set(active.rglob("*")) == before
    (layout / DIST / BUTTON).unlink()
    assert read_historical_asset("/" + BUTTON) is None


@pytest.mark.parametrize("case", ["unindexed", "hash", "link", "dir-link", "wrong-tag",
                                  "writable", "missing-root", "current", "future", "no-manifest"])
def test_only_authorized_historical_bytes(layout, tmp_path, monkeypatch, case):
    asset = layout / DIST / BUTTON
    manifest = layout / "fuwu-update.json"
    if case == "hash":
        asset.write_bytes(b"other")
    elif case == "link":
        asset.rename(tmp_path / "another")
        asset.symlink_to(tmp_path / "another")
    elif case == "dir-link":
        asset.parent.rename(tmp_path / "elsewhere")
        asset.parent.symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    elif case == "writable":
        asset.chmod(0o666)
    elif case == "missing-root":
        monkeypatch.delenv("FUWU_INSTALL_ROOT")
    elif case == "current":
        (tmp_path / "current" / DIST / BUTTON).write_bytes(b"active")
    elif case == "future":
        asset.unlink()
        create_version(tmp_path, "0.3.2", {BUTTON: DATA})
    elif case == "no-manifest":
        manifest.unlink()
    else:
        m = json.loads(manifest.read_text())
        if case == "unindexed":
            del m["frontendAssets"][BUTTON]
        else:
            m["tag"] = "v0.2.8"
        manifest.write_text(json.dumps(m))
    assert read_historical_asset("/" + BUTTON) is None


def test_http_get_and_head(layout):
    server = ThreadingHTTPServer(("127.0.0.1", 0), ApiHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        for method, key, status in [("GET", BUTTON, 200), ("HEAD", BUTTON, 200), ("GET", STYLE, 200),
                                    ("GET", "js/unknown-AAAAAAAA.js", 404), ("GET", "js/button.js", 404)]:
            conn = http.client.HTTPConnection(*server.server_address, timeout=5)
            conn.request(method, "/" + key)
            response = conn.getresponse()
            assert response.status == status
            if status == 200:
                assert response.getheader("Content-Type").startswith("text/css" if key == STYLE else "application/javascript")
                assert int(response.getheader("Content-Length")) == (6 if key == STYLE else len(DATA))
                assert response.read() == (b"" if method == "HEAD" else b"body{}" if key == STYLE else DATA)
            conn.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.mark.parametrize("path", ["/index.html", "/_app.config.js", "/js/app.js", "/js/a-12345678.js.map",
                                  "/js/../config", "//js/button-CQhgJOzw.js", "/js/sub/a-12345678.js"])
def test_non_fingerprinted_or_nested_files_are_excluded(layout, path):
    assert read_historical_asset(path) is None


def test_historical_versions_use_numeric_order(tmp_path, monkeypatch):
    monkeypatch.setenv("FUWU_INSTALL_ROOT", str(tmp_path))
    monkeypatch.setattr("fuwu_service.historical_assets.__version__", "0.11.0")
    current = create_version(tmp_path, "0.11.0", {})
    (tmp_path / "current").symlink_to(current, target_is_directory=True)
    create_version(tmp_path, "0.9.9", {STYLE: b"older"})
    create_version(tmp_path, "0.10.0", {BUTTON: DATA})
    create_version(tmp_path, "0.12.0", {BUTTON: b"future"})
    assert read_historical_asset("/" + BUTTON) == DATA
    assert read_historical_asset("/" + STYLE) == b"older"


def test_repeated_scan_does_not_evict_older_indexes(tmp_path, monkeypatch):
    monkeypatch.setenv("FUWU_INSTALL_ROOT", str(tmp_path))
    monkeypatch.setattr("fuwu_service.historical_assets.__version__", "0.4.0")
    current = create_version(tmp_path, "0.4.0", {})
    (tmp_path / "current").symlink_to(current, target_is_directory=True)
    oldest = create_version(tmp_path, "0.2.9", {BUTTON: DATA})
    for patch in range(10):
        create_version(tmp_path, f"0.3.{patch}", {STYLE: b"style"})
    reads = []
    path_type = type(tmp_path)
    original_read = path_type.read_bytes

    def read(path):
        if path.name == "fuwu-update.json":
            reads.append(path)
        return original_read(path)

    monkeypatch.setattr(path_type, "read_bytes", read)
    for _ in range(3):
        assert read_historical_asset("/" + BUTTON) == DATA
        assert read_historical_asset("/js/unknown-AAAA0000.js") is None
    assert len(reads) == 11
    manifest = oldest / "fuwu-update.json"
    manifest.write_text(json.dumps({"frontendAssets": {}}))
    assert read_historical_asset("/" + BUTTON) is None
