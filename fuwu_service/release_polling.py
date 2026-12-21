"""随轻量 HTTP 服务启动与停止的 GitHub 发行轮询。"""

from __future__ import annotations

import logging
import time
from threading import Event

from .administration import administration_store
from .errors import ReleaseError
from .github_auth import get_github_authorization_store, github_project_token
from .release_service import ReleaseService


POLL_INTERVAL_SECONDS = 5 * 60
logger = logging.getLogger(__name__)


def poll_github_releases(service: ReleaseService, *, channel: str = "stable") -> None:
    """按启用项目逐一检查，单个项目失败不影响其他项目。"""
    projects = [project for project in service.repository.list_projects() if project["active"]]
    logger.info("Scheduled GitHub release check started projects=%s", len(projects))
    failures = 0
    for project in projects:
        try:
            github_token = github_project_token(project["repository"], get_github_authorization_store)
            service.sync_new_github_releases(project["id"], project["repository"], channel=channel, github_token=github_token)
        except ReleaseError as error:
            failures += 1
            logger.warning("Scheduled GitHub release check failed project=%s code=%s", project["id"], error.code)
        except Exception as error:
            failures += 1
            logger.error(
                "Scheduled GitHub release check failed project=%s error=%s",
                project["id"], type(error).__name__,
            )
    logger.info("Scheduled GitHub release check finished projects=%s failed=%s", len(projects), failures)


def run_release_polling(service: ReleaseService, stop: Event) -> None:
    """每个间隔只发起一轮检查，不并行启动下一轮。"""
    delay = POLL_INTERVAL_SECONDS
    while not stop.wait(delay):
        started = time.monotonic()
        try:
            poll_github_releases(service, channel=administration_store().default_channel())
        except ReleaseError as error:
            logger.warning("Scheduled GitHub release round failed code=%s", error.code)
        except Exception as error:
            logger.error("Scheduled GitHub release round failed error=%s", type(error).__name__)
        # 耗时超过间隔时，等本轮完成再启动下一轮。
        delay = max(0, POLL_INTERVAL_SECONDS - (time.monotonic() - started))
