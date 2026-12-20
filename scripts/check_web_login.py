"""在独立进程中用临时 SQLite 数据库、真实 Django API 和构建后的管理台验收网页登录。"""

import argparse
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from wsgiref.simple_server import make_server

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "frontend/apps/web-antd/dist"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--screenshots", type=Path, help="保存空表单和已登录页面截图的目录")
    args = parser.parse_args()
    if not (DIST / "index.html").is_file():
        parser.error("请先构建 @vben/web-antd")
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)

    with TemporaryDirectory(prefix="fuwu-web-login-") as tmp:
        # 在加载服务前隔离数据库、对象存储和认证配置。
        for key in tuple(os.environ):
            if key.startswith(("FUWU_", "DJANGO_", "EMAIL_")):
                del os.environ[key]
        os.environ.update(
            DJANGO_SETTINGS_MODULE="config.settings",
            DJANGO_SECRET_KEY=secrets.token_urlsafe(48),
            DJANGO_ALLOWED_HOSTS="127.0.0.1",
            FUWU_DATABASE=str(Path(tmp) / "test.sqlite3"),
            FUWU_STAGING_DIR=str(Path(tmp) / "staging"),
            FUWU_STORAGE="memory",
        )
        sys.path.insert(0, str(ROOT))
        from django.core.servers.basehttp import ThreadedWSGIServer, WSGIRequestHandler
        from django.core.wsgi import get_wsgi_application
        from django.test import override_settings
        from django.urls import path
        from django.views.static import serve

        app = get_wsgi_application()
        from config.urls import urlpatterns
        from fuwu_service.accounts import account_store
        from release_api.views import get_service

        class QuietHandler(WSGIRequestHandler):
            def log_message(self, *args):
                pass

        # 仅在本次验收中提供前端资源，保留项目原始 URL 配置。
        browser_urls = (
            *urlpatterns,
            path("", serve, {"document_root": DIST, "path": "index.html"}),
            path("<path:path>", serve, {"document_root": DIST}),
        )
        repo = get_service().repository
        repo.ensure_project("visible", name="网页验收项目", repository="example/visible")
        repo.ensure_project("hidden", name="范围外项目", repository="example/hidden")
        accounts = account_store()
        admin = accounts.bootstrap_superadmin("setup-admin", secrets.token_urlsafe(24))
        password = secrets.token_urlsafe(24)
        accounts.create_user(admin["id"], {
            "username": "web-viewer", "displayName": "验收用户", "password": password,
            "roles": ["viewer"], "project_ids": ["visible"],
        })

        with (
            override_settings(ROOT_URLCONF=browser_urls),
            make_server("127.0.0.1", args.port, app, server_class=ThreadedWSGIServer,
                        handler_class=QuietHandler) as server,
        ):
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                # 凭据仅通过匿名管道传递，不写入命令参数、日志或文件。
                subprocess.run(
                    ["node", "scripts/check-web-login.mjs"], cwd=ROOT / "frontend",
                    input=json.dumps({
                        "port": server.server_port, "password": password,
                        "screenshots": str(args.screenshots.resolve()) if args.screenshots else None,
                    }), text=True, check=True, timeout=120,
                    env={k: v for k, v in os.environ.items() if k in (
                        "PATH", "HOME", "LANG", "TMPDIR", "TEMP", "TMP", "XDG_RUNTIME_DIR", "LD_LIBRARY_PATH",
                    )},
                )
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
                raise SystemExit("浏览器验收失败，请检查上方步骤") from exc
            finally:
                server.shutdown()
                thread.join()
        total, revoked = accounts.conn.execute(
            "SELECT COUNT(*), COUNT(revoked_at) FROM account_sessions"
        ).fetchone()
        if (total, revoked) != (1, 1):
            raise SystemExit("登录和退出后的会话数量不符合预期")
        print("PASS 只创建一个会话，服务端已确认注销")


if __name__ == "__main__":
    main()
