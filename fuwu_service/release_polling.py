"""Poll registered GitHub projects on the lightweight service's lifecycle."""

from __future__ import annotations

import logging
import time
from threading import Event

from .errors import ReleaseError
from .github_auth import get_github_authorization_store
from .release_service import ReleaseService


POLL_INTERVAL_SECONDS = 5 * 60
logger = logging.getLogger(__name__)


def poll_github_releases(service: ReleaseService) -> None:
    """Run one round, isolating errors to each active project."""
    projects = [project for project in service.repository.list_projects() if project["active"]]
    logger.info("Scheduled GitHub release check started projects=%s", len(projects))
    github_token = get_github_authorization_store().get_token() if projects else None
    failures = 0
    for project in projects:
        try:
            service.sync_new_github_releases(project["id"], project["repository"], github_token=github_token)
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
    """Wait for each scheduled tick and run at most one round at a time."""
    delay = POLL_INTERVAL_SECONDS
    while not stop.wait(delay):
        started = time.monotonic()
        try:
            poll_github_releases(service)
        except ReleaseError as error:
            logger.warning("Scheduled GitHub release round failed code=%s", error.code)
        except Exception as error:
            logger.error("Scheduled GitHub release round failed error=%s", type(error).__name__)
        # When a round overruns, start a fresh round after it finishes.
        delay = max(0, POLL_INTERVAL_SECONDS - (time.monotonic() - started))
