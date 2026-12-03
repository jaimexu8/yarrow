"""Startup configuration check for the worker (NFR-23).

``check_worker_config()`` runs when ``app.celery_app`` is imported, so a
staging or production worker with a missing secret or a development default
stops before it takes a task. The rules are shared with the backend and live
in ``yarrow_db.deployment``.
"""

from yarrow_db.config import db_settings
from yarrow_db.deployment import (
    Problem,
    database_problems,
    enforce,
    is_deployed,
    storage_problems,
)
from yarrow_storage.config import storage_settings


def worker_problems(db=db_settings, storage=storage_settings) -> list[Problem]:
    """Every critical setting that is unsafe for a deployed worker.

    The worker holds no signing key and sends no mail: its credentials are
    the database's and the object store's.
    """
    return [*database_problems(db), *storage_problems(storage)]


def check_worker_config(db=db_settings, storage=storage_settings) -> None:
    """Raise ConfigurationError if a staging/production worker is unsafe.

    Does nothing in development, where the defaults are meant to be used.
    """
    if not is_deployed(db.ENVIRONMENT):
        return
    enforce("worker", db.ENVIRONMENT, worker_problems(db, storage))
