"""Django adapter for the shared lightweight service API."""
from __future__ import annotations

import json
import os
from functools import lru_cache

from django.conf import settings
from django.http import HttpResponse, JsonResponse, StreamingHttpResponse
from django.views.decorators.csrf import csrf_exempt

from fuwu_service.api import handle_api, requires_generated_request_id
from fuwu_service.bootstrap import (
    heyue_bootstrap_script,
    heyue_bootstrap_sha256,
    heyue_python_bootstrap_script,
    heyue_python_bootstrap_sha256,
)
from fuwu_service.errors import ReleaseError
from fuwu_service.rbac import RBAC
from fuwu_service.release_service import ReleaseService
from fuwu_service.repository import SQLiteRepository
from fuwu_service.server import build_storage, public_download_headers, request_identifier
from fuwu_service.transport import is_encrypted_transport, is_secure_transport


@lru_cache(maxsize=1)
def get_service() -> ReleaseService:
    database = os.environ.get("FUWU_DATABASE", "fuwu.sqlite3")
    store, prefix = build_storage()
    return ReleaseService(SQLiteRepository(database), store, staging_dir=os.environ.get("FUWU_STAGING_DIR", "staging"), prefix=prefix)


@csrf_exempt
def api_view(request, **_kwargs):
    header_request_id = request.headers.get("Idempotency-Key") or request.headers.get("X-Request-ID")
    request_id = "req-" + os.urandom(12).hex() if requires_generated_request_id(request.path) else request_identifier(header_request_id)
    try:
        body = {}
        # Keep DELETE body handling aligned with the lightweight adapter.  The
        # project GitHub revoke endpoint accepts an empty body only; parsing
        # here prevents a token or malformed JSON from being silently ignored.
        if request.method in {"POST", "PATCH", "DELETE"}:
            if len(request.body) > 65536:
                raise ReleaseError("request_too_large", "request body is too large", 413)
            try:
                body = json.loads(request.body or b"{}")
            except (ValueError, json.JSONDecodeError):
                raise ReleaseError("invalid_json", "request body is invalid", 400) from None
            if not isinstance(body, dict):
                raise ReleaseError("invalid_json", "request body is invalid", 400)
        body_request_id = None if request.path == "/api/settings/storage" else body.get("requestId")
        if not requires_generated_request_id(request.path):
            request_id = request_identifier(header_request_id or str(body_request_id or request_id))
        if request.path == "/healthz":
            status, payload = 200, {"status": "ok"}
        else:
            remote_address = request.META.get("REMOTE_ADDR", "")
            status, payload = handle_api(get_service(), RBAC.from_env(), method=request.method, path=request.path,
                query={key: request.GET[key] for key in request.GET}, body=body,
                authorization=request.headers.get("Authorization"), request_id=request_id,
                client_id=remote_address or "local", request_secure=is_secure_transport(
                    remote_address, request.headers, tls=request.is_secure(),
                    trust_forwarded_proto=settings.SECURE_PROXY_SSL_HEADER == ("HTTP_X_FORWARDED_PROTO", "https"),
                ), request_https=is_encrypted_transport(
                    request.headers, tls=request.is_secure(),
                    trust_forwarded_proto=settings.SECURE_PROXY_SSL_HEADER == ("HTTP_X_FORWARDED_PROTO", "https"),
                ))
    except ReleaseError as error:
        status, payload = error.status, {"code": error.code, "message": error.message, "request_id": request_id}
    except Exception:
        status, payload = 500, {"code": "internal_error", "message": "internal server error", "request_id": request_id}
    response = JsonResponse(payload, status=status)
    response["Cache-Control"] = "no-store"
    return response


def _download_response(request, resolve, *, stream=True):
    """先按公开路由解析数据，再决定是否需要打开制品流。"""
    if request.method not in {"GET", "HEAD"}:
        response = JsonResponse({"code": "method_not_allowed", "message": "method not allowed"}, status=405)
        response["Allow"] = "GET, HEAD"
        return response
    try:
        service = get_service()
        descriptor, mutable = resolve(service)
        headers = public_download_headers(descriptor, mutable=mutable)
        if request.method == "HEAD":
            service.verify_public_download_head(descriptor)
            return HttpResponse(headers=headers)
        if not stream:
            return HttpResponse(descriptor["body"], headers=headers)
        upstream = service.open_public_download(descriptor)
    except ReleaseError as error:
        response = JsonResponse({"code": error.code, "message": error.message}, status=error.status)
    except Exception:
        response = JsonResponse({"code": "internal_error", "message": "internal server error"}, status=500)
    else:
        def chunks():
            try:
                while chunk := upstream.read(1024 * 1024):
                    yield chunk
            finally:
                upstream.close()

        return StreamingHttpResponse(chunks(), headers=headers)

    response["Cache-Control"] = "no-store"
    if request.method == "HEAD":
        response["Content-Length"] = str(len(response.content))
        response.content = b""
    return response


@csrf_exempt
def download_view(request, project_id: str, version: str, filename: str):
    """兼容带单个 v 前缀的版本号，解析已发布的不可变制品。"""
    return _download_response(request, lambda service: (
        service.public_download(project_id, version.removeprefix("v"), filename), False
    ))


@csrf_exempt
def latest_download_view(request, project_id: str, channel: str):
    """匿名读取当前 stable 渠道指针。"""
    return _download_response(request, lambda service: (
        service.public_latest_download(project_id, channel), True
    ), stream=False)


@csrf_exempt
def versions_download_view(request, project_id: str):
    """匿名读取已发布的 stable 版本列表。"""
    return _download_response(request, lambda service: (service.public_versions(project_id), True), stream=False)


@csrf_exempt
def heyue_bootstrap_view(request):
    """Anonymous fixed bootstrap for a fresh Heyue host."""
    if request.method not in {"GET", "HEAD"}:
        response = JsonResponse({"code": "method_not_allowed", "message": "method not allowed"}, status=405)
        response["Allow"] = "GET, HEAD"
        return response
    try:
        body = heyue_bootstrap_script()
    except RuntimeError:
        return JsonResponse({"code": "bootstrap_unavailable", "message": "bootstrap asset is unavailable"}, status=503)
    response = HttpResponse(body if request.method == "GET" else b"", content_type="text/x-shellscript; charset=utf-8")
    response["Content-Length"] = str(len(body))
    response["Content-Disposition"] = "attachment; filename=install.sh"
    response["Cache-Control"] = "no-store, max-age=0"
    response["X-Content-Type-Options"] = "nosniff"
    response["X-Fuwu-SHA256"] = heyue_bootstrap_sha256()
    return response


@csrf_exempt
def heyue_python_bootstrap_view(request):
    """Anonymous fixed Python entrypoint for a fresh Heyue host."""
    if request.method not in {"GET", "HEAD"}:
        response = JsonResponse({"code": "method_not_allowed", "message": "method not allowed"}, status=405)
        response["Allow"] = "GET, HEAD"
        return response
    try:
        body = heyue_python_bootstrap_script()
    except RuntimeError:
        return JsonResponse({"code": "bootstrap_unavailable", "message": "bootstrap asset is unavailable"}, status=503)
    response = HttpResponse(body if request.method == "GET" else b"", content_type="text/x-python; charset=utf-8")
    response["Content-Length"] = str(len(body))
    response["Content-Disposition"] = "attachment; filename=heyue-bootstrap.py"
    response["Cache-Control"] = "no-store, max-age=0"
    response["X-Content-Type-Options"] = "nosniff"
    response["X-Fuwu-SHA256"] = heyue_python_bootstrap_sha256()
    return response


@csrf_exempt
def storage_key_view(request, storage_key: str):
    """为使用对象存储键的客户端提供相同的公开下载响应。"""
    return _download_response(request, lambda service: service.public_storage_download("releases/" + storage_key))


healthz = auth_login = auth_codes = auth_logout = user_info = api_view
projects = releases = status = publish = rollback = audit = api_view
