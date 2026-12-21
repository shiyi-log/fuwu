"""Lightweight HTTP adapter using the same API dispatcher as Django."""
from __future__ import annotations

import json
import logging
import mimetypes
import os
import re
import ssl
import sys
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from urllib.parse import parse_qs, quote, unquote, urlsplit

# The lightweight entry point uses Django's configured hash/mail settings too.
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

from .administration import administration_store
from .api import handle_api, requires_generated_request_id
from .bootstrap import (
    heyue_bootstrap_script,
    heyue_bootstrap_sha256,
    heyue_python_bootstrap_script,
    heyue_python_bootstrap_sha256,
)
from .errors import ReleaseError
from .historical_assets import read_historical_asset
from .object_store import MemoryObjectStore, S3ObjectStore
from .rbac import RBAC
from .release_polling import run_release_polling
from .release_service import ReleaseService
from .repository import SQLiteRepository
from .storage_settings import build_managed_store
from .system_update import protect_managed_uv_lock
from .transport import is_encrypted_transport, is_secure_transport


# 配置日志格式
def setup_logging():
    """配置带时间戳的日志"""
    log_format = "%(asctime)s [%(levelname)s] %(message)s"
    date_format = "%Y-%m-%d %H:%M:%S"

    # 配置根日志记录器
    logging.basicConfig(
        level=logging.INFO,
        format=log_format,
        datefmt=date_format,
        stream=sys.stdout,
        force=True,
    )

    return logging.getLogger(__name__)


def build_storage() -> tuple[object, str]:
    managed = build_managed_store(administration_store(), env=os.environ)
    if managed is not None:
        return managed
    store = S3ObjectStore.from_env() if os.environ.get("FUWU_STORAGE", "memory") == "s3" else MemoryObjectStore()
    return store, os.environ.get("FUWU_S3_PREFIX", "releases")


def build_service() -> ReleaseService:
    database = os.environ.get("FUWU_DATABASE", "fuwu.sqlite3")
    staging = os.environ.get("FUWU_STAGING_DIR", "staging")
    store, prefix = build_storage()
    return ReleaseService(SQLiteRepository(database), store, staging_dir=staging, prefix=prefix)


def request_identifier(value: str | None) -> str:
    if value and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", value) and not re.match(r"(?:AKIA|ASIA)[A-Z0-9]{16}$", value):
        return value
    return "req-" + os.urandom(12).hex()


def public_download_headers(descriptor: dict, *, mutable: bool) -> dict[str, str]:
    """两种 HTTP 适配器的 GET 和 HEAD 均使用同一份已发布制品元数据。"""
    name = descriptor["name"]
    return {
        "Content-Type": "application/json" if mutable else (mimetypes.guess_type(name)[0] or "application/octet-stream"),
        "Content-Length": str(descriptor["size"]),
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(name, safe=""),
        "Cache-Control": "no-store, max-age=0" if mutable else "public, max-age=31536000, immutable",
        "X-Fuwu-SHA256": descriptor["sha256"],
    }


class ApiHandler(BaseHTTPRequestHandler):
    service: ReleaseService
    rbac: RBAC

    def log_message(self, format: str, *args: object) -> None:
        """记录请求日志，带时间戳"""
        logger = logging.getLogger(__name__)
        # 只记录非健康检查的请求
        if "/health" not in str(args):
            logger.info(f"{self.client_address[0]} - {format % args}")

    def _send(self, status: int, body: dict[str, object]) -> None:
        payload = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command == "HEAD":
            return
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            # A synchronous remote staging request can finish after the
            # browser or proxy has timed out. The staging result and audit
            # record are already durable; a closed response socket is not a
            # server failure and should not produce a traceback.
            logging.getLogger(__name__).info("client disconnected before API response was written")

    def _body(self) -> dict[str, object]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 <= length <= 65536:
                raise ReleaseError("request_too_large", "request body is too large", 413)
            value = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            raise ReleaseError("invalid_json", "request body is invalid", 400) from None
        if not isinstance(value, dict):
            raise ReleaseError("invalid_json", "request body is invalid", 400)
        return value

    def _public_download(self, target: str) -> None:
        parts = [unquote(part) for part in target.split("/")]
        # /api/downloads/{project}/{version}/{filename}; filenames are rooted
        # release assets and are resolved against a published DB record.
        if len(parts) not in {5, 6} or parts[:3] != ["", "api", "downloads"] or any(not part for part in parts[3:]):
            raise ReleaseError("object_not_found", "download object was not found", 404)
        # /api/downloads/{project}/versions.json lists published stable versions
        # for the controlled downgrade picker; it is as mutable as latest.json.
        is_versions = len(parts) == 5
        if is_versions and parts[4] != "versions.json":
            raise ReleaseError("object_not_found", "download object was not found", 404)
        is_latest = not is_versions and parts[4] in {"stable", "beta"} and parts[5] == "latest.json"
        if is_versions:
            descriptor = self.service.public_versions(parts[3])
        elif is_latest:
            descriptor = self.service.public_latest_download(parts[3], parts[4])
        else:
            # Heyue object-storage keys carry a leading ``v`` in the
            # immutable version segment.  Keep the API download contract
            # numeric while accepting that existing client spelling.
            version = parts[4][1:] if parts[4].startswith("v") else parts[4]
            descriptor = self.service.public_download(parts[3], version, parts[5])
        self._send_public_download(descriptor, mutable=is_latest or is_versions)

    def _send_public_download(self, descriptor: dict, *, mutable: bool) -> None:
        headers = public_download_headers(descriptor, mutable=mutable)
        if self.command == "HEAD":
            self.service.verify_public_download_head(descriptor)
            response = None
        else:
            response = self.service.open_public_download(descriptor)
        try:
            self.send_response(200)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            if response is None:
                return
            while chunk := response.read(1024 * 1024):
                self.wfile.write(chunk)
        finally:
            close = getattr(response, "close", None)
            if callable(close):
                close()

    def _public_bootstrap(self) -> None:
        self._public_bootstrap_asset(
            heyue_bootstrap_script,
            heyue_bootstrap_sha256,
            content_type="text/x-shellscript; charset=utf-8",
            filename="install.sh",
        )

    def _public_python_bootstrap(self) -> None:
        self._public_bootstrap_asset(
            heyue_python_bootstrap_script,
            heyue_python_bootstrap_sha256,
            content_type="text/x-python; charset=utf-8",
            filename="heyue-bootstrap.py",
        )

    def _public_bootstrap_asset(self, loader, digest, *, content_type: str, filename: str) -> None:
        try:
            body = loader()
        except RuntimeError:
            raise ReleaseError("bootstrap_unavailable", "bootstrap asset is unavailable", 503) from None
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Disposition", "attachment; filename=" + filename)
        self.send_header("Cache-Control", "no-store, max-age=0")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Fuwu-SHA256", digest())
        self.end_headers()
        if self.command == "GET":
            self.wfile.write(body)

    def _public_storage_download(self, target: str) -> None:
        # Heyue's object-storage client appends manifest/asset keys directly
        # to its configured project prefix (for example
        # /releases/heyue/v1.0.3/manifest.json). Resolve through the same
        # published whitelist as the legacy /api/downloads route.
        parts = [unquote(part) for part in target.split("/")]
        if len(parts) < 2 or parts[0] != "" or parts[1] != "releases":
            raise ReleaseError("object_not_found", "download object was not found", 404)
        descriptor, mutable = self.service.public_storage_download("/".join(parts[1:]))
        self._send_public_download(descriptor, mutable=mutable)

    def _request_is_secure(self) -> bool:
        return is_secure_transport(
            self.client_address[0] if self.client_address else "",
            self.headers,
            tls=isinstance(self.connection, ssl.SSLSocket),
            trust_forwarded_proto=os.environ.get("FUWU_TRUST_X_FORWARDED_PROTO", "").strip().casefold()
            in {"1", "true", "yes", "on"},
        )

    def _historical_asset(self, path: str) -> None:
        data = read_historical_asset(path)
        if data is None:
            self._send(404, {"code": "not_found", "message": "asset not found"})
            return
        self.send_response(200)
        media_type = "text/css" if path.endswith(".css") else "application/javascript"
        self.send_header("Content-Type", media_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Fuwu-Asset", "historical")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _request_is_https(self) -> bool:
        return is_encrypted_transport(
            self.headers,
            tls=isinstance(self.connection, ssl.SSLSocket),
            trust_forwarded_proto=os.environ.get("FUWU_TRUST_X_FORWARDED_PROTO", "").strip().casefold()
            in {"1", "true", "yes", "on"},
        )

    def _dispatch(self) -> None:
        header_request_id = self.headers.get("Idempotency-Key") or self.headers.get("X-Request-ID")
        request_id = request_identifier(header_request_id)
        try:
            parsed = urlsplit(self.path)
            if self.command in {"GET", "HEAD"} and parsed.path.startswith(("/js/", "/jse/", "/css/")):
                self._historical_asset(parsed.path)
                return
            if parsed.path.startswith(("/api/downloads/", "/releases/")) and self.command not in {"GET", "HEAD"}:
                payload = json.dumps({"code": "method_not_allowed", "message": "method not allowed"}).encode()
                self.send_response(405)
                self.send_header("Allow", "GET, HEAD")
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(payload)
                return
            if parsed.path == "/api/downloads/heyue/bootstrap.py":
                self._public_python_bootstrap()
                return
            if parsed.path == "/api/downloads/heyue/bootstrap/install.sh":
                self._public_bootstrap()
                return
            if parsed.path.startswith("/api/downloads/"):
                self._public_download(parsed.path)
                return
            if parsed.path.startswith("/releases/"):
                self._public_storage_download(parsed.path)
                return
            # Generate before reading a sensitive body.  Keep URL parsing in
            # this guarded block so malformed request targets still receive a
            # structured error instead of terminating the handler thread.
            if requires_generated_request_id(parsed.path):
                request_id = "req-" + os.urandom(12).hex()
            # DELETE requests are parsed too so the shared dispatcher can
            # enforce the endpoint's empty-body contract.  Previously the
            # lightweight adapter discarded a DELETE body before dispatch,
            # which made a malformed revoke request look valid.
            body = self._body() if self.command in {"POST", "PATCH", "DELETE"} else {}
            body_request_id = None if parsed.path == "/api/settings/storage" else body.get("requestId")
            if not requires_generated_request_id(parsed.path):
                request_id = request_identifier(header_request_id or str(body_request_id or request_id))
            status, response = handle_api(self.service, self.rbac, method=self.command, path=parsed.path,
                query={key: values[0] for key, values in parse_qs(parsed.query).items()}, body=body,
                authorization=self.headers.get("Authorization"), request_id=request_id,
                client_id=self.client_address[0], request_secure=self._request_is_secure(),
                request_https=self._request_is_https())
        except ReleaseError as error:
            status, response = error.status, {"code": error.code, "message": error.message, "request_id": request_id}
        except Exception:
            status, response = 500, {"code": "internal_error", "message": "internal server error", "request_id": request_id}
        self._send(status, response)

    do_GET = _dispatch
    do_HEAD = _dispatch
    do_POST = _dispatch
    do_PATCH = _dispatch
    do_DELETE = _dispatch


def serve(host: str | None = None, port: int | None = None) -> None:
    logger = setup_logging()
    try:
        protect_managed_uv_lock()
    except (OSError, RuntimeError, ReleaseError):
        # 保持当前版本可用，后续升级仍须通过完整目录预检。
        logger.warning("无法确认托管虚拟环境锁文件权限，请在下次系统更新前检查")
    host = host or os.environ.get("FUWU_HOST", "0.0.0.0")
    port = port or int(os.environ.get("FUWU_PORT", "8088"))
    service = build_service()
    handler = type("FuwuApiHandler", (ApiHandler,), {"service": service, "rbac": RBAC.from_env()})

    try:
        with ThreadingHTTPServer((host, port), handler) as httpd:
            logger.info(f"fuwu release service listening on {host}:{port}")
            logger.info(f"API endpoints available at http://{host}:{port}/api/")
            stop_polling = Event()
            poller = Thread(
                target=run_release_polling,
                args=(service, stop_polling),
                name="github-release-poller",
                daemon=True,
            )
            poller.start()
            try:
                httpd.serve_forever()
            finally:
                stop_polling.set()
    except OSError as e:
        if e.errno == 98:  # Address already in use
            logger.error(f"Port {port} is already in use. Please:")
            logger.error(f"  1. Check for other processes: lsof -ti:{port}")
            logger.error(f"  2. Kill them: kill -9 $(lsof -ti:{port})")
            logger.error(f"  3. Or set a different port: FUWU_PORT=8089 fuwu-server")
            sys.exit(1)
        else:
            raise


if __name__ == "__main__":
    serve()
