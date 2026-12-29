"""Shared API dispatcher for Django and ThreadingHTTPServer."""

from __future__ import annotations

import re
import secrets
import time
from datetime import datetime, timezone
from typing import Any, Mapping

from . import auth, aws_accounts, managed_servers
from .administration import administration_store
from .deployments import (deployment_inventory, import_lightsail_target, lightsail_profiles,
                          list_deployment_records, list_deployments, queue_deployment, register_manual_deployment, remove_lightsail_target)
from .errors import ReleaseError
from .rbac import RBAC
from .release_service import ReleaseService
from .validation import PROJECT_RE, validate_channel
from .github_auth import (
    get_github_authorization_store,
    github_project_token,
    github_required_repository,
    read_github_repository_readme,
    verify_github_repository_access,
    verify_github_token,
)
from .storage_settings import storage_settings_payload, update_storage_settings
from .system_update import check_system_update, get_system_update_job, queue_system_update, validate_system_update_tag
from .release_jobs import get_release_sync_job, queue_release_sync
from .version import __version__


def _user(rbac: RBAC, authorization: str | None) -> dict[str, Any]:
    user = rbac.public_user(authorization)
    if user is None:
        raise ReleaseError("account_required", "a user account is required", 403)
    return user


def _accounts():
    from .accounts import account_store
    return account_store()


def _github_authorizations():
    return get_github_authorization_store()


def requires_generated_request_id(path: str) -> bool:
    """Return whether a route must never accept a caller-supplied request ID.

    Sensitive management routes can receive credentials in their request body,
    and automatic publication must use a server-generated idempotency scope.
    Generate IDs before an adapter parses the body so malformed JSON errors
    cannot echo attacker-controlled values in the response.
    """

    return path.startswith(("/api/deployments/", "/api/aws-accounts/", "/api/installations/")) or (
        path.startswith("/api/projects/") and path.endswith("/repository-migration")
    ) or path in {
        "/api/aws-accounts",
        "/api/auth/password-reset/code",
        "/api/auth/password-reset",
        "/api/settings/storage",
        "/api/settings/github-authorization",
        "/api/settings/github-authorization/check",
        "/api/release-storage/sync-latest",
        "/api/release-storage/stage-remote",
        "/api/deployments",
        "/api/deployment-records",
        "/api/installations",
        "/api/system-update",
    }


def _allowed_project(rbac: RBAC, authorization: str | None, value: Any) -> str:
    if not isinstance(value, str) or not PROJECT_RE.fullmatch(value):
        raise ReleaseError("invalid_project", "project identifier is invalid", 422)
    rbac.require_project(authorization, value)
    return value


def _deployment_date(value: str | None, *, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ReleaseError("invalid_query", f"{field} must be YYYY-MM-DD", 422)
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        raise ReleaseError("invalid_query", f"{field} must be YYYY-MM-DD", 422) from None
    return value


def _scoped_status(service: ReleaseService, scope: list[str] | None, project: str | None, channel: str | None) -> dict[str, Any]:
    if scope is None or project:
        result = service.status(project, channel)
    else:
        records = [service.status(item, channel) for item in scope]
        result = service.status(None, channel)
        result["projects"] = len(service.repository.list_projects(scope))
        result["releases"] = sum(item.get("releases", 0) for item in records)
        result["jobs"] = {operation: {"status": "idle", "progress": 0, "jobId": None, "requestId": None, "updatedAt": None}
                          for operation in ("validation", "publish", "rollback")}
        for operation in ("validation", "publish", "rollback"):
            jobs = [item.get("jobs", {}).get(operation, {}) for item in records]
            jobs = [job for job in jobs if job.get("updatedAt")]
            if jobs:
                result["jobs"][operation] = max(jobs, key=lambda job: job["updatedAt"])
    result["bucket"] = getattr(service.store, "bucket", None)
    result["region"] = getattr(service.store, "region", None)
    probe = getattr(service.store, "probe", None)
    if callable(probe):
        result.update(probe(timeout=3))
    else:
        result.update({"reachable": None, "connectivityCheckedAt": None})
    return result


def handle_api(service: ReleaseService, rbac: RBAC, *, method: str, path: str,
               query: Mapping[str, str], body: Mapping[str, Any], authorization: str | None,
               request_id: str, client_id: str = "local", request_secure: bool = False,
               request_https: bool = False) -> tuple[int, dict[str, Any]]:
    started = time.monotonic()
    if requires_generated_request_id(path):
        request_id = "req-" + secrets.token_hex(12)
    code, response = 500, {}
    actor, category, action, route = "anonymous", "system", "unknown", "/api/unknown"
    project_id: str | None = None
    channel: str | None = None
    try:
        if method == "GET" and path == "/healthz":
            return 200, {"status": "ok", "version": __version__}
        if path.startswith("/api/auth/"):
            category, action, route = "auth", path.rsplit("/", 1)[-1], path
            if path == "/api/auth/login" and method == "POST":
                # A connection identity is used only for throttling, never persisted in logs.
                response = auth.login(rbac, body, client_id=client_id)
                actor, _ = rbac.authenticate("Bearer " + response["data"]["accessToken"])
                code = 200
                return code, response
            if path == "/api/auth/password-reset/code" and method == "POST":
                if not request_secure:
                    raise ReleaseError("secure_transport_required", "secure connection is required", 400)
                response = auth.request_password_reset_code(body)
                code = 200
                return code, response
            if path == "/api/auth/password-reset" and method == "POST":
                if not request_secure:
                    raise ReleaseError("secure_transport_required", "secure connection is required", 400)
                response = auth.reset_password_with_code(body)
                code = 200
                return code, response
            if path == "/api/auth/logout" and method == "POST":
                actor, _ = rbac.authenticate(authorization)
                code, response = 200, auth.logout(rbac, authorization)
                return code, response
            if path == "/api/auth/codes" and method == "GET":
                actor, _ = rbac.authenticate(authorization)
                code, response = 200, auth.access_codes(rbac, authorization)
                return code, response
            if path == "/api/auth/password" and method == "POST":
                actor, _ = rbac.authenticate(authorization)
                user = _user(rbac, authorization)
                if set(body) != {"currentPassword", "newPassword"}:
                    raise ReleaseError("invalid_password_request", "password request is invalid", 422)
                _accounts().change_password(user["id"], body["currentPassword"], body["newPassword"])
                code, response = 200, {"status": "password_changed"}
                return code, response
        actor, permissions = rbac.authenticate(authorization)
        if path == "/api/user/info" and method == "GET":
            category, action, route = "account", "profile", path
            code, response = 200, auth.user_info(rbac, authorization)
        elif path == "/api/roles" and method == "GET":
            category, action, route = "account", "roles", path
            code, response = 200, {"items": _accounts().role_catalog()}
        elif path == "/api/users":
            category, action, route = "account", "users", path
            rbac.require(authorization, "users.manage")
            user = _user(rbac, authorization)
            if method == "GET":
                code, response = 200, {"items": _accounts().list_users(user["id"])}
            elif method == "POST":
                code, response = 201, _accounts().create_user(user["id"], body)
            else:
                code, response = 405, {"code": "method_not_allowed", "message": "method is not allowed"}
        elif match := re.fullmatch(r"/api/users/([A-Za-z0-9_-]+)(/password)?", path):
            category, action, route = "account", "reset_password" if match[2] else "update_user", "/api/users/{id}/password" if match[2] else "/api/users/{id}"
            rbac.require(authorization, "users.manage")
            user = _user(rbac, authorization)
            if match[2] and method == "POST":
                if set(body) != {"password"}:
                    raise ReleaseError("invalid_password_request", "password request is invalid", 422)
                _accounts().reset_password(user["id"], match[1], body["password"])
                code, response = 200, {"status": "password_reset"}
            elif not match[2] and method == "PATCH":
                code, response = 200, _accounts().update_user(user["id"], match[1], body)
            else:
                code, response = 405, {"code": "method_not_allowed", "message": "method is not allowed"}
        elif path == "/api/projects":
            category, action, route = "project", "projects", path
            if method == "GET":
                code, response = 200, {"items": service.repository.list_projects(rbac.project_scope(authorization))}
            elif method == "POST":
                rbac.require(authorization, "projects.manage")
                if rbac.project_scope(authorization) is not None:
                    raise ReleaseError("forbidden", "permission denied", 403)
                code, response = service.create_project(body, actor=actor, request_id=request_id)
                project_id = response.get("id")
            else:
                code, response = 405, {"code": "method_not_allowed", "message": "method is not allowed"}
        elif match := re.fullmatch(r"/api/projects/([a-z0-9][a-z0-9._-]*)/documentation", path):
            category, action, route = "project", "documentation", "/api/projects/{id}/documentation"
            project_id = _allowed_project(rbac, authorization, match[1])
            if method == "GET":
                project = service.repository.get_project(project_id)
                if not project:
                    raise ReleaseError("project_not_found", "project was not found", 404)
                github_token = github_project_token(project["repository"], _github_authorizations)
                response = read_github_repository_readme(project["repository"], token=github_token)
                response["project"] = project_id
                code = 200
            else:
                code, response = 405, {"code": "method_not_allowed", "message": "method is not allowed"}
        elif match := re.fullmatch(r"/api/projects/([a-z0-9][a-z0-9._-]*)/repository-migration", path):
            category, action, route = "project", "repository_migration", "/api/projects/{id}/repository-migration"
            project_id = _allowed_project(rbac, authorization, match[1])
            if method != "POST":
                code, response = 405, {"code": "method_not_allowed", "message": "method is not allowed"}
            else:
                rbac.require(authorization, "projects.manage")
                _, permissions = rbac.authenticate(authorization)
                if "superadmin" not in permissions or rbac.project_scope(authorization) is not None:
                    raise ReleaseError("forbidden", "permission denied", 403)
                if not request_secure:
                    raise ReleaseError("secure_transport_required", "secure connection is required", 400)
                required = {"from_repository", "to_repository"}
                preserve_history = body.get("preserve_history", False)
                if set(body) not in (required, required | {"preserve_history"}) or type(preserve_history) is not bool:
                    raise ReleaseError("invalid_project_repository_migration", "repository migration request is invalid", 422)
                code, response = service.migrate_project_repository(
                    project_id,
                    body["from_repository"],
                    body["to_repository"],
                    preserve_history=preserve_history,
                    actor=actor,
                    request_id=request_id,
                )
        elif match := re.fullmatch(r"/api/projects/([a-z0-9][a-z0-9._-]*)", path):
            category, action, route = "project", "project", "/api/projects/{id}"
            project_id = _allowed_project(rbac, authorization, match[1])
            if method == "GET":
                record = service.repository.get_project(project_id)
                if not record:
                    raise ReleaseError("project_not_found", "project was not found", 404)
                code, response = 200, record
            elif method == "PATCH":
                rbac.require(authorization, "projects.manage")
                code, response = service.update_project(project_id, body, actor=actor, request_id=request_id)
            else:
                code, response = 405, {"code": "method_not_allowed", "message": "method is not allowed"}
        elif path in {"/api/releases", "/api/release-storage/status", "/api/release-storage/audit"} and method == "GET":
            category, action, route = "release", path.rsplit("/", 1)[-1], path
            rbac.require(authorization, "release.storage.read")
            project_id = _allowed_project(rbac, authorization, query["project"]) if query.get("project") else None
            channel = validate_channel(query["channel"]) if query.get("channel") else None
            scope = rbac.project_scope(authorization)
            if path == "/api/releases":
                verify_objects = query.get("verifyObjects", "true")
                if verify_objects not in {"true", "false"}:
                    raise ReleaseError("invalid_verify_objects", "verifyObjects must be true or false", 422)
                if project_id or scope is None:
                    items = service.releases(project_id, channel, verify_objects=verify_objects == "true")
                else:
                    items = [item for project in scope for item in service.releases(project, channel, verify_objects=verify_objects == "true")]
                response = {"items": items}
            elif path.endswith("/status"):
                response = _scoped_status(service, scope, project_id, channel)
            else:
                if project_id or scope is None:
                    items = service.repository.list_audit(project_id, channel=channel)
                else:
                    items = [item for project in scope for item in service.repository.list_audit(project, channel=channel)]
                    items = sorted(items, key=lambda item: item["id"], reverse=True)[:100]
                response = {"items": items}
            code = 200
        elif path == "/api/release-storage/latest" and method == "GET":
            category, action, route = "release", "latest", path
            rbac.require(authorization, "release.storage.read")
            project_id = _allowed_project(rbac, authorization, query.get("project"))
            project = service.repository.get_project(project_id)
            if project is None or not project["active"]:
                raise ReleaseError("project_not_found", "project was not found", 404)
            github_token = github_project_token(project["repository"], _github_authorizations)
            response = service.discover_latest_github_release(project["repository"], github_token=github_token)
            response["project"] = project_id
            code = 200
        elif path == "/api/release-storage/sync-latest" and method == "POST":
            category, action, route = "release", "sync_latest", path
            rbac.require(authorization, "release.storage.publish")
            if set(body) - {"project", "channel"}:
                raise ReleaseError("invalid_sync_request", "latest release sync request is invalid", 422)
            project_id = _allowed_project(rbac, authorization, body.get("project"))
            channel = validate_channel(body["channel"] if "channel" in body else administration_store().default_channel())
            project = service.repository.get_project(project_id)
            if project is None or not project["active"]:
                raise ReleaseError("project_not_found", "project was not found", 404)
            response = {"job": queue_release_sync(project_id, channel, actor=actor, service=service)}
            code = 202
        elif path == "/api/release-storage/stage-remote" and method == "POST":
            category, action, route = "release", "stage_remote", path
            rbac.require(authorization, "release.storage.publish")
            project_id = _allowed_project(rbac, authorization, body.get("project")) if body.get("project") else None
            remote_request = dict(body)
            remote_request.pop("project", None)
            remote_request.pop("requestId", None)
            github_token = None
            if project_id:
                project = service.repository.get_project(project_id)
                if project is None:
                    raise ReleaseError("project_not_found", "project was not found", 404)
                supplied_repository = remote_request.get("repository")
                if supplied_repository is not None and supplied_repository != project["repository"]:
                    raise ReleaseError("project_repository_mismatch", "repository does not match registered project", 409)
                remote_request["repository"] = project["repository"]
                github_token = github_project_token(project["repository"], _github_authorizations)
            code, response = service.stage_remote_release(remote_request, actor=actor, request_id=request_id,
                github_token=github_token, project_id=project_id)
        elif path in {"/api/release-storage/publish", "/api/release-storage/rollback"} and method == "POST":
            category, action, route = "release", path.rsplit("/", 1)[-1], path
            rbac.require(authorization, "release.storage." + action)
            project_id = _allowed_project(rbac, authorization, body.get("project"))
            channel = validate_channel(body.get("channel", "stable"))
            if action == "rollback":
                _, permissions = rbac.authenticate(authorization)
                if "superadmin" not in permissions:
                    raise ReleaseError("forbidden", "permission denied", 403)
                code, response = service.rollback(body, actor=actor, request_id=request_id)
            else:
                code, response = service.publish(body, actor=actor, request_id=request_id)
        elif match := re.fullmatch(r"/api/aws-accounts/([0-9a-f]{32})/lightsail/(options|servers)", path):
            account, operation = match.groups()
            route = "/api/aws-accounts/{id}/lightsail/" + operation
            category, action = "settings", "lightsail_" + operation
            for permission in ("aws.accounts.manage", "release.storage.read", "release.storage.deploy"):
                rbac.require(authorization, permission)
            if not request_secure:
                raise ReleaseError("secure_transport_required", "请通过 HTTPS 管理服务器。", 400)
            if operation == "options" and method == "GET" and set(query) == {"region"} and not body:
                code, response = 200, managed_servers.options(account, query["region"])
            elif operation == "servers" and method == "POST" and not query:
                project_id = _allowed_project(rbac, authorization, body.get("project"))
                channel = validate_channel(body.get("channel"))
                code, response = 202, managed_servers.create_server(service, account, body, actor=actor, request_id=request_id)
            else:
                raise ReleaseError("lightsail_create_invalid", "请检查服务器请求参数。", 422)
        elif match := re.fullmatch(r"/api/aws-accounts(?:/([0-9a-f]{32})(?:/(verify|instances))?)?", path):
            account, operation = match.groups()
            route = "/api/aws-accounts" + ("/{id}" if account else "") + (f"/{operation}" if operation else "")
            category, action = "settings", "aws_" + (operation or "accounts")
            rbac.require(authorization, "aws.accounts.manage")
            if not request_secure:
                raise ReleaseError("secure_transport_required", "请通过 HTTPS 管理 AWS 账号。", 400)
            if (query and (operation != "instances" or set(query) != {"region"})) or (
                body and (operation or method not in {"POST", "PATCH"})
            ):
                raise ReleaseError("aws_account_invalid", "请检查 AWS 账号请求参数。", 422)
            if not account and method == "GET":
                code, response = 200, aws_accounts.list_accounts()
            elif not account and method == "POST":
                code, response = 201, aws_accounts.save_account(body)
            elif operation == "verify" and method == "POST":
                code, response = 200, aws_accounts.verify_account(account)
            elif operation == "instances" and method == "GET":
                can_deploy = {"release.storage.read", "release.storage.deploy"} <= permissions
                code, response = 200, aws_accounts.instances(
                    account, query.get("region", ""), service=service if can_deploy else None,
                    scope=rbac.project_scope(authorization),
                )
            elif account and not operation and method == "PATCH":
                code, response = 200, aws_accounts.save_account(body, account)
            elif account and not operation and method == "DELETE":
                code, response = 200, aws_accounts.remove_account(account)
            else:
                raise ReleaseError("method_not_allowed", "method is not allowed", 405)
        elif match := re.fullmatch(r"/api/installations(?:/(plan|[0-9a-f]{32}))?", path):
            from . import installations

            endpoint = match[1]
            category, action, route = "release", "installations", "/api/installations"
            if endpoint == "plan":
                action, route = "installation_plan", "/api/installations/plan"
            elif endpoint:
                action, route = "installation", "/api/installations/{jobId}"
            for permission in ("aws.accounts.manage", "release.storage.read", "release.storage.deploy"):
                rbac.require(authorization, permission)
            if not request_secure:
                raise ReleaseError("secure_transport_required", "请通过 HTTPS 或本机直连管理安装任务。", 400)
            if method == "POST" and endpoint in (None, "plan"):
                if query:
                    raise ReleaseError("invalid_query", "安装参数请通过请求体提交。", 422)
                project_id = _allowed_project(rbac, authorization, body.get("project"))
                channel = validate_channel(body.get("channel"))
                scope = rbac.project_scope(authorization)
                if endpoint == "plan":
                    code, response = 200, installations.plan(service, body, scope=scope)
                else:
                    action = "install"
                    code, response = 202, {"job": installations.queue(service, body, actor=actor, scope=scope)}
            elif method == "GET" and endpoint != "plan":
                if body or set(query) != {"project"}:
                    raise ReleaseError("invalid_query", "查询安装任务时请只提供项目编号。", 422)
                project_id = _allowed_project(rbac, authorization, query["project"])
                if endpoint:
                    code, response = 200, {"job": installations.list_jobs(service, project_id, endpoint)[0]}
                else:
                    code, response = 200, {"items": installations.list_jobs(service, project_id)}
            else:
                raise ReleaseError("method_not_allowed", "method is not allowed", 405)
        elif match := re.fullmatch(r"/api/deployments/(profiles|targets/lightsail|targets/(ls-[0-9a-f]{16}))", path):
            endpoint, target_id = match.groups()
            route = "/api/deployments/" + ("targets/{targetId}" if target_id else endpoint)
            category, action = "release", "lightsail_targets"
            for permission in ("aws.accounts.manage", "release.storage.read", "release.storage.deploy"):
                rbac.require(authorization, permission)
            if not request_secure:
                raise ReleaseError("secure_transport_required", "请通过 HTTPS 管理部署目标。", 400)
            if endpoint == "profiles" and method == "GET" and not body and set(query) == {"project", "channel"}:
                project_id = _allowed_project(rbac, authorization, query["project"])
                channel = validate_channel(query["channel"])
                code, response = 200, {"items": lightsail_profiles(service, project_id, channel)}
            elif endpoint == "targets/lightsail" and method == "POST" and not query:
                project_id = _allowed_project(rbac, authorization, body.get("project"))
                channel = validate_channel(body.get("channel"))
                response = import_lightsail_target(service, body, actor=actor, request_id=request_id)
                code = 201 if response["created"] else 200
            elif target_id and method == "DELETE" and not body and set(query) == {"project"}:
                project_id = _allowed_project(rbac, authorization, query["project"])
                code, response = 200, remove_lightsail_target(service, project_id, target_id, actor=actor, request_id=request_id)
            else:
                raise ReleaseError("invalid_lightsail_instance", "请检查部署目标请求参数。", 422)
        elif path == "/api/deployment-records" and method == "POST":
            category, action, route = "release", "manual_deployment", path
            rbac.require(authorization, "release.storage.read")
            rbac.require(authorization, "release.storage.deploy")
            if not request_secure:
                raise ReleaseError("secure_transport_required", "secure connection is required", 400)
            if query:
                raise ReleaseError("invalid_query", "unexpected query parameters", 422)
            project_id = _allowed_project(rbac, authorization, body.get("project"))
            channel = validate_channel(body.get("channel"))
            code, response = 201, register_manual_deployment(service, body, actor=actor)
        elif path == "/api/deployment-records" and method == "GET":
            category, action, route = "release", "deployment_records", path
            rbac.require(authorization, "release.storage.read")
            rbac.require(authorization, "release.storage.deploy")
            allowed = {"project", "channel", "dateFrom", "dateTo", "status", "includeManual"}
            if set(query) - allowed or query.get("includeManual", "false") not in ("true", "false"):
                raise ReleaseError("invalid_query", "deployment record query is invalid", 422)
            project_id = _allowed_project(rbac, authorization, query["project"]) if query.get("project") else None
            channel = validate_channel(query.get("channel", "beta"))
            date_from = _deployment_date(query.get("dateFrom"), field="dateFrom")
            date_to = _deployment_date(query.get("dateTo"), field="dateTo")
            if date_from and date_to and date_from > date_to:
                raise ReleaseError("invalid_query", "dateFrom must not be after dateTo", 422)
            status_filter = query.get("status")
            if status_filter is not None and status_filter not in {"queued", "running", "succeeded", "failed"}:
                raise ReleaseError("invalid_query", "deployment status is invalid", 422)
            code, response = 200, {"items": list_deployment_records(
                service, project=project_id, project_ids=rbac.project_scope(authorization),
                channel=channel, date_from=date_from, date_to=date_to, status=status_filter,
                include_manual=query.get("includeManual") == "true",
            )}
        elif match := re.fullmatch(r"/api/deployments(?:/(targets|[0-9a-f]{32}))?", path):
            endpoint = match[1]
            category, action, route = "release", "deployments", "/api/deployments"
            if endpoint == "targets":
                action, route = "deployment_targets", "/api/deployments/targets"
            elif endpoint:
                action, route = "deployment", "/api/deployments/{jobId}"
            rbac.require(authorization, "release.storage.read")
            rbac.require(authorization, "release.storage.deploy")
            if method == "POST" and not endpoint:
                action = "deploy"
                if not request_secure:
                    raise ReleaseError("secure_transport_required", "secure connection is required", 400)
                project_id = _allowed_project(rbac, authorization, body.get("project"))
                channel = validate_channel(body.get("channel"))
                code, response = 202, {"job": queue_deployment(service, body, actor=actor)}
            elif method == "GET":
                project_id = _allowed_project(rbac, authorization, query.get("project"))
                if endpoint == "targets":
                    code, response = 200, deployment_inventory(service, project_id)
                elif endpoint:
                    code, response = 200, {"job": list_deployments(service, project_id, endpoint)[0]}
                else:
                    code, response = 200, {"items": list_deployments(service, project_id)}
            else:
                raise ReleaseError("method_not_allowed", "method is not allowed", 405)
        elif path == "/api/logs" and method == "GET":
            category, action, route = "system", "logs", path
            rbac.require(authorization, "logs.read")
            project_id = _allowed_project(rbac, authorization, query["project"]) if query.get("project") else None
            channel = validate_channel(query["channel"]) if query.get("channel") else None
            try:
                limit = int(query.get("limit", "50"))
            except ValueError:
                raise ReleaseError("invalid_query", "query is invalid", 422) from None
            code, response = 200, {"items": administration_store().logs(project_id=project_id, channel=channel,
                category=query.get("category"), level=query.get("level"), limit=limit,
                project_scope=rbac.project_scope(authorization))}
        elif path == "/api/settings":
            category, action, route = "settings", "settings", path
            if method == "GET":
                store = administration_store()
                code, response = 200, store.settings(service)
                response["storage"] = storage_settings_payload(
                    store,
                    service,
                    include_access_key_hint="settings.manage" in permissions,
                )
                if "settings.manage" in permissions:
                    response["storage"]["destinationLocked"] = service.repository.has_releases_or_pointers()
                response["version"] = __version__
            elif method == "PATCH":
                rbac.require(authorization, "settings.manage")
                code, response = 200, administration_store().update_settings(body, service)
            else:
                code, response = 405, {"code": "method_not_allowed", "message": "method is not allowed"}
        elif path == "/api/runtime-status":
            category, action, route = "system", "runtime_status", path
            rbac.require(authorization, "settings.manage")
            if method != "GET":
                code, response = 405, {"code": "method_not_allowed", "message": "method is not allowed"}
            else:
                checked_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
                database = administration_store().probe_database()
                release_database = service.repository.probe_database()
                probe = getattr(service.store, "probe", None)
                if callable(probe):
                    storage = probe(timeout=3)
                    storage_status = "healthy" if storage.get("reachable") else "unavailable"
                else:
                    storage = {"reachable": None, "connectivityCheckedAt": checked_at}
                    storage_status = "not_configured"
                components = {
                    "application": {
                        "status": "healthy" if __version__ != "unknown" else "unavailable",
                        "version": __version__,
                    },
                    "database": {
                        "status": "unavailable" if "unavailable" in {
                            database["status"], release_database["status"],
                        } else "healthy",
                        "latencyMs": database["latencyMs"],
                        "releaseRepositoryLatencyMs": release_database["latencyMs"],
                    },
                    "objectStorage": {
                        "status": storage_status,
                        "provider": type(service.store).__name__,
                        "bucket": getattr(service.store, "bucket", None),
                        "region": getattr(service.store, "region", None),
                        "reachable": storage.get("reachable"),
                        "connectivityCheckedAt": storage.get("connectivityCheckedAt"),
                    },
                }
                if (
                    components["application"]["status"] == "unavailable"
                    or components["database"]["status"] == "unavailable"
                    or storage_status == "unavailable"
                ):
                    overall = "unavailable"
                elif storage_status == "not_configured":
                    overall = "degraded"
                else:
                    overall = "healthy"
                code, response = 200, {"status": overall, "checkedAt": checked_at, "components": components}
        elif match := re.fullmatch(r"/api/system-update/jobs/([0-9a-f]{32})", path):
            category, action, route = "system", "update_job", "/api/system-update/jobs/{jobId}"
            rbac.require(authorization, "fuwu.update.manage")
            if method != "GET":
                code, response = 405, {"code": "method_not_allowed", "message": "method is not allowed"}
            else:
                code, response = 200, {"job": get_system_update_job(match[1])}
        elif match := re.fullmatch(r"/api/release-storage/sync-jobs/([0-9a-f]{32})", path):
            category, action, route = "release", "sync_job", "/api/release-storage/sync-jobs/{jobId}"
            if method != "GET":
                raise ReleaseError("method_not_allowed", "method is not allowed", 405)
            rbac.require(authorization, "release.storage.publish")
            project_id = _allowed_project(rbac, authorization, query.get("project"))
            code, response = 200, {"job": get_release_sync_job(match[1], project=project_id)}
        elif path == "/api/system-update":
            category, action, route = "system", "check_update", path
            rbac.require(authorization, "fuwu.update.manage")
            if method == "GET":
                code, response = 200, check_system_update(__version__)
            elif method == "POST":
                # Preserve the legacy method probe used by older clients;
                # any real update request still requires HTTPS below.
                if not body:
                    code, response = 405, {"code": "method_not_allowed", "message": "method is not allowed"}
                    return code, response
                if not request_https:
                    raise ReleaseError("secure_transport_required", "secure connection is required", 400)
                if set(body) != {"tag"}:
                    raise ReleaseError("invalid_system_update_request", "update request is invalid", 422)
                tag = validate_system_update_tag(body.get("tag"))
                latest = check_system_update(__version__)
                if latest.get("tag") != tag:
                    raise ReleaseError("system_update_not_latest", "requested release is not the current stable release", 409)
                if not latest.get("updateAvailable"):
                    raise ReleaseError("system_update_downgrade", "the requested release is not newer", 409)
                job = queue_system_update(tag, from_version=__version__)
                code, response = 202, {"job": job}
            else:
                code, response = 405, {"code": "method_not_allowed", "message": "method is not allowed"}
        elif path == "/api/settings/storage":
            category, action, route = "settings", "storage", path
            if method != "PATCH":
                code, response = 405, {"code": "method_not_allowed", "message": "method is not allowed"}
            else:
                rbac.require(authorization, "settings.manage")
                _, permissions = rbac.authenticate(authorization)
                if "superadmin" not in permissions:
                    raise ReleaseError("forbidden", "permission denied", 403)
                store = administration_store()
                response = update_storage_settings(store, service, body, request_secure=request_secure)
                code = 200
        elif path in {"/api/settings/github-authorization", "/api/settings/github-authorization/check"}:
            category, action, route = "settings", "github_authorization", path
            rbac.require(authorization, "settings.manage")
            store = _github_authorizations()
            if path.endswith("/check"):
                if method != "POST":
                    code, response = 405, {"code": "method_not_allowed", "message": "method is not allowed"}
                else:
                    if not request_secure:
                        raise ReleaseError("secure_transport_required", "secure connection is required", 400)
                    if body:
                        raise ReleaseError("invalid_github_authorization", "GitHub authorization is invalid", 422)
                    token = store.get_token()
                    if token is None:
                        raise ReleaseError("github_authorization_required", "GitHub account authorization is required", 422)
                    identity = verify_github_token(token)
                    permission_check = verify_github_repository_access(token, github_required_repository())
                    # Return only fixed metadata and persist no new secret.  A
                    # check of an already-authorized token must not refresh the
                    # credential record or its timestamp.
                    code, response = 200, {
                        "authorized": True,
                        "login": identity["login"],
                        "node_id": identity["node_id"],
                        "scopes": identity["scopes"],
                        "permissionCheck": permission_check,
                    }
            elif method == "GET":
                code, response = 200, store.get_public()
            elif method == "POST":
                if not request_secure:
                    raise ReleaseError("secure_transport_required", "secure connection is required", 400)
                if set(body) != {"token"}:
                    raise ReleaseError("invalid_github_authorization", "GitHub authorization is invalid", 422)
                token = body.get("token")
                identity = verify_github_token(token)
                # Verify repository access before writing the token.  A valid
                # GitHub identity without access to the configured repository
                # must never replace an existing working authorization.
                identity["permissionCheck"] = verify_github_repository_access(token, github_required_repository())
                response = store.authorize(body.get("token"), identity)
                service.repository.audit_event("github_authorized", project_id=None, version=None, channel=None,
                    actor=actor, request_id=request_id, details={"status": "authorized", "login": response["login"], "scopes": response["scopes"]})
                code = 200
            elif method == "DELETE":
                if not request_secure:
                    raise ReleaseError("secure_transport_required", "secure connection is required", 400)
                if body:
                    raise ReleaseError("invalid_github_authorization", "GitHub authorization is invalid", 422)
                response = store.revoke()
                service.repository.audit_event("github_revoked", project_id=None, version=None, channel=None,
                    actor=actor, request_id=request_id, details={"status": "revoked"})
                code = 200
            else:
                code, response = 405, {"code": "method_not_allowed", "message": "method is not allowed"}
        else:
            code, response = 404, {"code": "not_found", "message": "resource was not found"}
    except ReleaseError as error:
        code, response = error.status, {"code": error.code, "message": error.message, "request_id": request_id}
    except Exception:
        code, response = 500, {"code": "internal_error", "message": "internal server error", "request_id": request_id}
    finally:
        # 成功的状态探测不申请 SQLite 写锁，鉴权失败等异常仍进入操作日志。
        if path != "/healthz" and not (code == 200 and action == "runtime_status"):
            # Log only predefined route templates; unknown request paths and
            # query strings may contain secrets and must not be persisted.
            if route.startswith("/api/auth/") and route not in {
                "/api/auth/login", "/api/auth/logout", "/api/auth/codes", "/api/auth/password",
                "/api/auth/password-reset/code", "/api/auth/password-reset",
            }:
                route, action = "/api/unknown", "unknown"
            try:
                administration_store().record(category=category, action=action, actor=actor,
                    request_id=request_id, project_id=project_id, channel=channel,
                    status_code=code, method=method, route=route,
                    duration_ms=round((time.monotonic() - started) * 1000))
            except Exception:
                # A logging failure cannot turn an already committed publish
                # into a misleading HTTP failure. Domain audit remains durable.
                pass
    return code, response
