"""NFR-23: the worker refuses to start in production with unsafe settings.

Acceptance criterion 1, for the worker: missing or default credentials stop
it with a clear configuration error. Development keeps its defaults.
"""

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from yarrow_db.config import DatabaseSettings
from yarrow_db.deployment import (
    DEFAULT_POSTGRES_PASSWORD,
    DEFAULT_S3_KEY,
    ConfigurationError,
)

from app.core.config_checks import check_worker_config, worker_problems

WORKER_DIR = Path(__file__).resolve().parents[2]

# Made-up values that are safe to publish: they configure nothing real.
SAFE_ENV = {
    "POSTGRES_PASSWORD": "test-only-database-password",
    "S3_ACCESS_KEY": "test-only-access-key",
    "S3_SECRET_KEY": "test-only-secret-key",
}


def make_db(environment: str, **overrides) -> DatabaseSettings:
    values = {"POSTGRES_PASSWORD": SAFE_ENV["POSTGRES_PASSWORD"], **overrides}
    return DatabaseSettings(_env_file=None, ENVIRONMENT=environment, **values)


def make_storage(**overrides) -> SimpleNamespace:
    values = {
        "USE_LOCAL_STORAGE": False,
        "S3_ENDPOINT": "https://objects.example.edu",
        "S3_ACCESS_KEY": SAFE_ENV["S3_ACCESS_KEY"],
        "S3_SECRET_KEY": SAFE_ENV["S3_SECRET_KEY"],
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def default_storage() -> SimpleNamespace:
    return make_storage(
        S3_ENDPOINT="http://rustfs:9000", S3_ACCESS_KEY=None, S3_SECRET_KEY=None
    )


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_deployed_worker_with_defaults_fails_naming_every_setting(environment):
    db = make_db(environment, POSTGRES_PASSWORD=DEFAULT_POSTGRES_PASSWORD)

    with pytest.raises(ConfigurationError) as raised:
        check_worker_config(db, default_storage())

    message = str(raised.value)
    assert message.startswith("Configuration error: the worker will not start")
    assert f"ENVIRONMENT={environment}" in message
    for setting in ("POSTGRES_PASSWORD", "S3_ACCESS_KEY", "S3_SECRET_KEY"):
        assert setting in message
    assert DEFAULT_POSTGRES_PASSWORD not in message


def test_error_never_contains_a_secret_value():
    storage = make_storage(S3_ACCESS_KEY=DEFAULT_S3_KEY)

    with pytest.raises(ConfigurationError) as raised:
        check_worker_config(make_db("production"), storage)

    assert "S3_ACCESS_KEY" in str(raised.value)
    assert DEFAULT_S3_KEY not in str(raised.value)


def test_empty_database_password_is_reported_as_missing():
    problems = worker_problems(make_db("production", POSTGRES_PASSWORD=""))

    assert [problem.setting for problem in problems][:1] == ["POSTGRES_PASSWORD"]


def test_configured_production_worker_starts():
    check_worker_config(make_db("production"), make_storage())


def test_development_worker_starts_with_every_default():
    db = make_db("development", POSTGRES_PASSWORD=DEFAULT_POSTGRES_PASSWORD)

    check_worker_config(db, default_storage())


def test_development_worker_never_inspects_the_settings(monkeypatch):
    """Development returns before any problem is computed."""
    from app.core import config_checks

    def must_not_run(*args, **kwargs):
        raise AssertionError("development must not compute problems")

    monkeypatch.setattr(config_checks, "worker_problems", must_not_run)

    check_worker_config(make_db("development"), default_storage())


@pytest.mark.parametrize("value", ["", " "])
def test_empty_environment_is_rejected_not_read_as_development(value):
    """What docker-compose now passes through for ENVIRONMENT= (NFR-23)."""
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        make_db(value)


def test_database_password_with_reserved_characters_reaches_the_driver():
    password = "p%40ss@w/or:d%%?#x"
    db = make_db("production", POSTGRES_PASSWORD=password)

    assert db.sync_url.password == password
    assert password not in str(db.sync_url)
    check_worker_config(db, make_storage())


def test_blank_storage_keys_from_the_environment_mean_the_instance_role(monkeypatch):
    from yarrow_storage.config import StorageSettings

    for name in ("S3_ENDPOINT", "S3_ACCESS_KEY", "S3_SECRET_KEY"):
        monkeypatch.setenv(name, "")

    storage = StorageSettings(_env_file=None)

    assert (storage.S3_ENDPOINT, storage.S3_ACCESS_KEY, storage.S3_SECRET_KEY) == (
        None,
        None,
        None,
    )
    check_worker_config(make_db("production"), storage)


@pytest.mark.parametrize("value", ["", " "])
def test_worker_does_not_start_with_an_empty_environment(tmp_path, value):
    result = run_worker_import({"ENVIRONMENT": value}, tmp_path)

    assert result.returncode != 0
    assert "ENVIRONMENT" in result.stderr


def run_worker_import(env: dict[str, str], cwd: Path) -> subprocess.CompletedProcess:
    """Import the Celery app, as `celery -A app.celery_app worker` does, with
    exactly ``env``. ``cwd`` is an empty directory so no .env is picked up."""
    return subprocess.run(
        [sys.executable, "-c", "import app.celery_app"],
        env={
            "PATH": os.environ.get("PATH", ""),
            "PYTHONPATH": str(WORKER_DIR),
            **env,
        },
        cwd=cwd,
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_worker_does_not_start_in_production_without_secrets(tmp_path):
    result = run_worker_import({"ENVIRONMENT": "production"}, tmp_path)

    assert result.returncode != 0
    assert "Configuration error: the worker will not start" in result.stderr
    assert "POSTGRES_PASSWORD" in result.stderr
    assert DEFAULT_POSTGRES_PASSWORD not in result.stderr


def test_worker_starts_in_production_when_configured(tmp_path):
    result = run_worker_import({"ENVIRONMENT": "production", **SAFE_ENV}, tmp_path)

    assert result.returncode == 0, result.stderr


def test_worker_starts_in_development_with_no_settings_at_all(tmp_path):
    result = run_worker_import({}, tmp_path)

    assert result.returncode == 0, result.stderr
