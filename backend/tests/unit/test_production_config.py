"""NFR-23: production configuration checks.

Acceptance criterion 1: a production deployment that is missing required
secrets fails at startup with a clear configuration error instead of using
unsafe defaults. Development keeps its defaults.

No database is needed here: the settings objects are built directly, and
the "does the service really refuse to start" tests import the app in a
child process with a controlled environment.
"""

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from yarrow_db.deployment import (
    DEFAULT_POSTGRES_PASSWORD,
    DEFAULT_S3_KEY,
    DEFAULT_SECRET_KEY,
    ConfigurationError,
)

from app.core import config_checks
from app.core.config import Settings
from app.core.config_checks import (
    backend_problems,
    check_backend_config,
    cors_allowed_origins,
)
from tests.repo_files import repo_file

BACKEND_DIR = Path(__file__).resolve().parents[2]

# Made-up values that are safe to publish: they configure nothing real.
SAFE_ENV = {
    "SECRET_KEY": "test-only-signing-key-0123456789abcdef",
    "POSTGRES_PASSWORD": "test-only-database-password",
    "S3_ACCESS_KEY": "test-only-access-key",
    "S3_SECRET_KEY": "test-only-secret-key",
    "SMTP_HOST": "smtp.example.edu",
    "EMAIL_FROM": "Yarrow <no-reply@example.edu>",
    "NEXT_PUBLIC_APP_URL": "https://yarrow.example.edu",
    "ENFORCE_HTTPS": "true",
}
STORAGE_FIELDS = ("S3_ACCESS_KEY", "S3_SECRET_KEY")
# Every setting the check reports when a deployment sets nothing at all.
CRITICAL_SETTINGS = sorted(SAFE_ENV)


def make_settings(environment: str, **overrides) -> Settings:
    """Settings as a deployment would see them; ``_env_file=None`` keeps a
    developer's local .env out of the test."""
    values = {k: v for k, v in SAFE_ENV.items() if k not in STORAGE_FIELDS}
    values.update(overrides)
    return Settings(_env_file=None, ENVIRONMENT=environment, **values)


def make_storage(**overrides) -> SimpleNamespace:
    values = {
        "USE_LOCAL_STORAGE": False,
        "S3_ENDPOINT": "https://objects.example.edu",
        "S3_ACCESS_KEY": SAFE_ENV["S3_ACCESS_KEY"],
        "S3_SECRET_KEY": SAFE_ENV["S3_SECRET_KEY"],
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def default_settings(environment: str) -> Settings:
    """What a deployment gets when it sets ENVIRONMENT and nothing else."""
    return Settings(
        _env_file=None,
        ENVIRONMENT=environment,
        SECRET_KEY=DEFAULT_SECRET_KEY,
        POSTGRES_PASSWORD=DEFAULT_POSTGRES_PASSWORD,
        SMTP_HOST=None,
        EMAIL_FROM="Yarrow <no-reply@yarrow.local>",
        NEXT_PUBLIC_APP_URL="http://localhost:3000",
    )


def default_storage() -> SimpleNamespace:
    return make_storage(
        S3_ENDPOINT="http://rustfs:9000", S3_ACCESS_KEY=None, S3_SECRET_KEY=None
    )


def offending(config: Settings, storage: SimpleNamespace) -> list[str]:
    return sorted({problem.setting for problem in backend_problems(config, storage)})


class TestProductionRefusesUnsafeConfiguration:
    def test_production_with_default_secrets_fails_with_one_clear_error(self):
        with pytest.raises(ConfigurationError) as raised:
            check_backend_config(default_settings("production"), default_storage())

        message = str(raised.value)
        assert message.startswith("Configuration error: the backend will not start")
        assert "ENVIRONMENT=production" in message
        # One error names every offending setting, not just the first.
        for setting in CRITICAL_SETTINGS:
            assert setting in message

    def test_staging_is_held_to_the_same_rules(self):
        with pytest.raises(ConfigurationError, match="ENVIRONMENT=staging"):
            check_backend_config(default_settings("staging"), default_storage())

    def test_error_never_contains_a_secret_value(self):
        config = make_settings(
            "production",
            SECRET_KEY="short-but-secret",
            POSTGRES_PASSWORD=DEFAULT_POSTGRES_PASSWORD,
            SMTP_USER="mailer",
            SMTP_PASSWORD=None,
        )
        storage = make_storage(S3_ACCESS_KEY=DEFAULT_S3_KEY, S3_SECRET_KEY="")

        with pytest.raises(ConfigurationError) as raised:
            check_backend_config(config, storage)

        message = str(raised.value)
        for value in ("short-but-secret", DEFAULT_POSTGRES_PASSWORD, DEFAULT_S3_KEY):
            assert value not in message
        assert DEFAULT_SECRET_KEY not in message

    @pytest.mark.parametrize("missing", ["", "   "])
    def test_empty_secret_is_reported_as_missing(self, missing):
        config = make_settings(
            "production", SECRET_KEY=missing, POSTGRES_PASSWORD=missing
        )

        assert offending(config, make_storage()) == ["POSTGRES_PASSWORD", "SECRET_KEY"]

    def test_short_signing_key_is_rejected(self):
        config = make_settings("production", SECRET_KEY="only-16-chars-ok")

        assert offending(config, make_storage()) == ["SECRET_KEY"]

    def test_object_storage_keys_are_required_for_a_named_endpoint(self):
        storage = make_storage(S3_ACCESS_KEY=None, S3_SECRET_KEY=None)

        assert offending(make_settings("production"), storage) == [
            "S3_ACCESS_KEY",
            "S3_SECRET_KEY",
        ]

    def test_default_object_storage_keys_are_rejected(self):
        storage = make_storage(S3_ACCESS_KEY=DEFAULT_S3_KEY, S3_SECRET_KEY="real")

        assert offending(make_settings("production"), storage) == ["S3_ACCESS_KEY"]

    def test_aws_instance_role_needs_no_keys(self):
        storage = make_storage(S3_ENDPOINT=None, S3_ACCESS_KEY=None, S3_SECRET_KEY=None)

        check_backend_config(make_settings("production"), storage)

    def test_half_a_key_pair_is_rejected_even_on_aws(self):
        storage = make_storage(S3_ENDPOINT=None, S3_SECRET_KEY=None)

        assert offending(make_settings("production"), storage) == ["S3_SECRET_KEY"]

    def test_local_disk_storage_has_no_credentials_to_check(self):
        storage = make_storage(
            USE_LOCAL_STORAGE=True, S3_ACCESS_KEY=None, S3_SECRET_KEY=None
        )

        check_backend_config(make_settings("production"), storage)

    def test_development_mail_settings_are_rejected(self):
        config = make_settings(
            "production",
            SMTP_HOST="mailpit",
            LOG_EMAIL_BODIES=True,
            SMTP_USER="mailer",
            SMTP_PASSWORD="",
            SMTP_USE_TLS=True,
        )

        assert offending(config, make_storage()) == [
            "LOG_EMAIL_BODIES",
            "SMTP_HOST",
            "SMTP_PASSWORD",
        ]

    def test_production_requires_https_enforcement(self):
        config = make_settings("production", ENFORCE_HTTPS=False)

        with pytest.raises(ConfigurationError, match="ENFORCE_HTTPS must be true"):
            check_backend_config(config, make_storage())

    def test_production_requires_an_https_app_url(self):
        config = make_settings(
            "production", NEXT_PUBLIC_APP_URL="http://yarrow.example.edu"
        )

        assert offending(config, make_storage()) == ["NEXT_PUBLIC_APP_URL"]

    def test_https_problems_join_the_same_single_error(self):
        config = make_settings(
            "production",
            SECRET_KEY=DEFAULT_SECRET_KEY,
            ENFORCE_HTTPS=False,
            NEXT_PUBLIC_APP_URL="http://yarrow.example.edu",
        )

        with pytest.raises(ConfigurationError) as raised:
            check_backend_config(config, make_storage())

        message = str(raised.value)
        assert "because 3 setting(s)" in message
        for setting in ("SECRET_KEY", "ENFORCE_HTTPS", "NEXT_PUBLIC_APP_URL"):
            assert setting in message

    def test_localhost_app_url_is_reported_once(self):
        config = make_settings(
            "production", NEXT_PUBLIC_APP_URL="http://localhost:3000"
        )

        problems = backend_problems(config, make_storage())

        assert [p.setting for p in problems] == ["NEXT_PUBLIC_APP_URL"]

    def test_staging_may_run_on_plain_http(self):
        config = make_settings(
            "staging", ENFORCE_HTTPS=False, NEXT_PUBLIC_APP_URL="http://10.0.0.5:3000"
        )

        check_backend_config(config, make_storage())

    def test_fully_configured_production_starts(self):
        check_backend_config(make_settings("production"), make_storage())


class TestMailCatcherIsRejectedInAnySpelling:
    """Finding 7: the comparison is on the normalized hostname."""

    @pytest.mark.parametrize(
        "host",
        ["MAILPIT", "Mailpit", " mailpit ", "mailpit.", "MAILPIT.", "yarrow_mailpit"],
    )
    def test_development_mail_catcher_is_rejected(self, host):
        config = make_settings("production", SMTP_HOST=host)

        problems = backend_problems(config, make_storage())

        assert [(p.setting, p.reason) for p in problems] == [
            ("SMTP_HOST", "is still set to the development mail catcher")
        ]

    @pytest.mark.parametrize("host", ["smtp.example.edu", "mailpit.example.edu"])
    def test_real_mail_servers_are_accepted(self, host):
        config = make_settings("production", SMTP_HOST=host)

        assert offending(config, make_storage()) == []


class TestSenderAddress:
    """Finding 12: the mailbox is parsed and its domain compared."""

    @pytest.mark.parametrize("value", ["", "   "])
    def test_empty_sender_is_rejected(self, value):
        config = make_settings("production", EMAIL_FROM=value)

        problems = backend_problems(config, make_storage())

        assert [(p.setting, p.reason) for p in problems] == [
            ("EMAIL_FROM", "is missing or empty")
        ]

    @pytest.mark.parametrize(
        "value",
        [
            "sender@YARROW.LOCAL",
            "Yarrow <no-reply@yarrow.local>",
            "Yarrow <no-reply@Yarrow.Local.>",
            "no-reply@mail.yarrow.local",
        ],
    )
    def test_development_domain_is_rejected_in_any_spelling(self, value):
        config = make_settings("production", EMAIL_FROM=value)

        problems = backend_problems(config, make_storage())

        assert [(p.setting, p.reason) for p in problems] == [
            ("EMAIL_FROM", "is still set to the development sender address")
        ]

    @pytest.mark.parametrize(
        "value",
        [
            "Yarrow",
            "no-reply",
            "@example.edu",
            "no-reply@",
            "a b@example.edu",
            # A line break would add a header of its own to every email.
            "no-reply@example.edu\nBcc: attacker@example.com",
            "no-reply@example.edu\r\nBcc: attacker@example.com",
            "Yarrow\n <no-reply@example.edu>",
        ],
    )
    def test_value_without_a_usable_address_is_rejected(self, value):
        config = make_settings("production", EMAIL_FROM=value)

        assert offending(config, make_storage()) == ["EMAIL_FROM"]

    @pytest.mark.parametrize(
        "value",
        [
            "ops@yarrow.localhost.example.edu",
            "ops@yarrow.local.example.edu",
            "Yarrow.local team <ops@example.edu>",
            "no-reply@notyarrow.local.edu",
        ],
    )
    def test_real_sender_that_only_resembles_the_placeholder_is_accepted(self, value):
        config = make_settings("production", EMAIL_FROM=value)

        assert offending(config, make_storage()) == []


class TestAppUrl:
    """Finding 13: loopback in every spelling, and malformed URLs."""

    @pytest.mark.parametrize(
        "url",
        [
            "https://localhost.",
            "https://LOCALHOST",
            "https://app.localhost",
            "https://127.0.0.1",
            "https://127.0.0.2:3000",
            "https://[::1]",
            "https://[::1]:3000",
            "https://0.0.0.0",
            "https://[::ffff:127.0.0.1]",
            # Shorthand numeric forms that browsers read as 127.0.0.1.
            "https://127.1",
            "https://127.0.1:3000",
            "https://2130706433",
            "https://0x7f.0.0.1",
            "https://0",
        ],
    )
    def test_loopback_address_is_rejected_once(self, url):
        config = make_settings("production", NEXT_PUBLIC_APP_URL=url)

        problems = backend_problems(config, make_storage())

        assert [p.setting for p in problems] == ["NEXT_PUBLIC_APP_URL"]
        assert "loopback" in problems[0].reason

    @pytest.mark.parametrize(
        "url",
        [
            "https://[::1",
            "https://yarrow.example.edu:port",
            "yarrow.example.edu",
            "//x",
            "https://yarrow.example.edu/?next=https://evil.example",
            "https://yarrow.example.edu/#section",
            "https://user:secret@yarrow.example.edu",
        ],
    )
    @pytest.mark.parametrize("environment", ["staging", "production"])
    def test_malformed_url_is_a_named_problem_not_a_crash(self, url, environment):
        config = make_settings(environment, NEXT_PUBLIC_APP_URL=url)

        with pytest.raises(ConfigurationError) as raised:
            check_backend_config(config, make_storage())

        message = str(raised.value)
        assert "because 1 setting(s)" in message
        assert "NEXT_PUBLIC_APP_URL is not a valid http:// or https:// address" in (
            message
        )
        # Names the setting, never its value.
        assert url not in message

    def test_empty_url_is_reported_as_missing(self):
        config = make_settings("production", NEXT_PUBLIC_APP_URL=" ")

        problems = backend_problems(config, make_storage())

        assert [(p.setting, p.reason) for p in problems] == [
            ("NEXT_PUBLIC_APP_URL", "is missing or empty")
        ]

    def test_real_host_that_resembles_localhost_is_accepted(self):
        config = make_settings(
            "production", NEXT_PUBLIC_APP_URL="https://localhost.example.edu"
        )

        assert offending(config, make_storage()) == []

    def test_development_never_inspects_the_settings(self, monkeypatch):
        """Development returns before any problem is computed, so nothing
        about a development value can stop a local start."""

        def must_not_run(*args, **kwargs):
            raise AssertionError("development must not compute problems")

        monkeypatch.setattr(config_checks, "backend_problems", must_not_run)
        config = make_settings("development", NEXT_PUBLIC_APP_URL="http://[::1")

        check_backend_config(config, make_storage())


class TestSmtpCredentialsNeedTls:
    """Second review, item 3: a mail login is never sent in the clear."""

    def tls_problems(self, **overrides) -> list[tuple[str, str]]:
        config = make_settings("production", **overrides)
        return [
            (p.setting, p.reason)
            for p in backend_problems(config, make_storage())
            if p.setting == "SMTP_USE_TLS"
        ]

    @pytest.mark.parametrize("environment", ["staging", "production"])
    def test_credentials_without_tls_are_rejected(self, environment):
        config = make_settings(
            environment, SMTP_USER="mailer", SMTP_PASSWORD="smtp-test-only-password"
        )

        with pytest.raises(ConfigurationError) as raised:
            check_backend_config(config, make_storage())

        message = str(raised.value)
        assert "because 1 setting(s)" in message
        assert "SMTP_USE_TLS must be true when SMTP_USER or SMTP_PASSWORD is set" in (
            message
        )
        assert "smtp-test-only-password" not in message

    def test_example_file_tls_setting_fails_with_credentials(self):
        """.env.example ships SMTP_USE_TLS=false for Mailpit. Copied into a
        deployment that has a real mail login, it must stop the preflight."""
        example = dict(
            line.split("=", 1)
            for line in repo_file(".env.example").read_text().splitlines()
            if "=" in line and not line.lstrip().startswith("#")
        )
        assert example["SMTP_USE_TLS"] == "false"

        problems = self.tls_problems(
            SMTP_USER="mailer",
            SMTP_PASSWORD="smtp-test-only-password",
            SMTP_USE_TLS=example["SMTP_USE_TLS"],
        )

        assert [setting for setting, _ in problems] == ["SMTP_USE_TLS"]

    def test_password_alone_also_needs_tls(self):
        assert self.tls_problems(SMTP_PASSWORD="smtp-test-only-password")

    def test_credentials_with_tls_are_accepted(self):
        config = make_settings(
            "production",
            SMTP_USER="mailer",
            SMTP_PASSWORD="smtp-test-only-password",
            SMTP_USE_TLS=True,
        )

        check_backend_config(config, make_storage())

    def test_relay_without_credentials_may_skip_tls(self):
        """Nothing secret is sent to an unauthenticated relay."""
        assert self.tls_problems(SMTP_USER=None, SMTP_PASSWORD=None) == []
        assert self.tls_problems(SMTP_USER="", SMTP_PASSWORD=" ") == []

    def test_development_is_unchanged(self):
        config = make_settings(
            "development", SMTP_USER="mailer", SMTP_PASSWORD="x", SMTP_USE_TLS=False
        )

        check_backend_config(config, make_storage())


class TestCorsOrigin:
    """Second review, item 2: which pages may call the API from a browser."""

    def test_development_allows_the_local_frontend(self):
        assert cors_allowed_origins(default_settings("development")) == [
            "http://localhost:3000"
        ]

    def test_development_ignores_the_app_url(self):
        config = make_settings(
            "development", NEXT_PUBLIC_APP_URL="https://yarrow.example.edu"
        )

        assert cors_allowed_origins(config) == ["http://localhost:3000"]

    @pytest.mark.parametrize("environment", ["staging", "production"])
    @pytest.mark.parametrize(
        ("app_url", "origin"),
        [
            ("https://yarrow.example.edu", "https://yarrow.example.edu"),
            ("https://yarrow.example.edu/", "https://yarrow.example.edu"),
            ("https://Yarrow.Example.edu/app/", "https://yarrow.example.edu"),
            ("https://yarrow.example.edu:443", "https://yarrow.example.edu"),
            ("https://yarrow.example.edu:8443", "https://yarrow.example.edu:8443"),
        ],
    )
    def test_deployment_allows_exactly_its_own_frontend(
        self, environment, app_url, origin
    ):
        config = make_settings(environment, NEXT_PUBLIC_APP_URL=app_url)

        assert cors_allowed_origins(config) == [origin]

    def test_deployment_does_not_allow_localhost(self):
        origins = cors_allowed_origins(make_settings("production"))

        assert "http://localhost:3000" not in origins

    def test_unusable_app_url_allows_nothing(self):
        config = make_settings("staging", NEXT_PUBLIC_APP_URL="https://[::1")

        assert cors_allowed_origins(config) == []


class TestImagesCarryNoEnvFiles:
    """Second review, item 1: the root .dockerignore, which is the build
    context of the backend and worker images."""

    def patterns(self) -> list[str]:
        lines = repo_file(".dockerignore").read_text().splitlines()
        return [line.strip() for line in lines if line.strip() and line[0] != "#"]

    def test_env_files_are_excluded_at_every_level(self):
        patterns = self.patterns()

        # Docker anchors a bare ".env" at the context root: it does not
        # cover backend/.env or worker/.env, which "**/.env" does.
        for pattern in (".env", "**/.env", ".env.*", "**/.env.*"):
            assert pattern in patterns

    def test_example_file_is_still_allowed(self):
        patterns = self.patterns()

        for exception in ("!.env.example", "!**/.env.example"):
            assert exception in patterns
            # An exception only works after the pattern it overrides.
            assert patterns.index(exception) > patterns.index("**/.env.*")

    def test_nothing_re_includes_a_real_env_file(self):
        exceptions = [p for p in self.patterns() if p.startswith("!")]

        assert sorted(exceptions) == ["!**/.env.example", "!.env.example"]

    def test_guide_says_secrets_are_supplied_at_runtime(self):
        guide = repo_file("docs", "deployment.md").read_text()

        assert "supplied to the container at runtime" in guide


class TestDevelopmentKeepsItsDefaults:
    def test_environment_defaults_to_development(self, monkeypatch):
        monkeypatch.delenv("ENVIRONMENT", raising=False)

        assert Settings(_env_file=None).ENVIRONMENT == "development"

    def test_development_does_not_require_https(self):
        config = make_settings(
            "development",
            ENFORCE_HTTPS=False,
            NEXT_PUBLIC_APP_URL="http://localhost:3000",
        )

        assert not config.ENFORCE_HTTPS
        check_backend_config(config, make_storage())

    def test_development_starts_with_every_default(self):
        check_backend_config(default_settings("development"), default_storage())

    def test_environment_name_is_normalized(self):
        assert make_settings(" Production ").ENVIRONMENT == "production"

    def test_unknown_environment_is_rejected_not_treated_as_development(self):
        with pytest.raises(ValidationError):
            make_settings("prod")


class TestEmptyEnvironmentIsNotDevelopment:
    """Finding 5: an explicitly empty ENVIRONMENT must be rejected."""

    @pytest.mark.parametrize("value", ["", "   "])
    def test_settings_reject_an_empty_environment(self, value):
        with pytest.raises(ValidationError):
            make_settings(value)

    def test_compose_passes_an_empty_environment_through(self):
        """``${VAR-default}`` substitutes only when VAR is absent;
        ``${VAR:-default}`` would turn an empty value into development."""
        compose = repo_file("docker-compose.yml").read_text()
        lines = [
            line.strip()
            for line in compose.splitlines()
            if line.strip().startswith("- ENVIRONMENT=")
        ]

        # One for the backend and one for the worker.
        assert lines == ["- ENVIRONMENT=${ENVIRONMENT-development}"] * 2
        assert "${ENVIRONMENT:-" not in compose

    def test_example_env_still_selects_development(self):
        """`cp .env.example .env && docker compose up` stays development."""
        example = repo_file(".env.example").read_text().splitlines()

        assert "ENVIRONMENT=development" in example


class TestDatabaseUrl:
    """Finding 2: the password reaches the driver intact and is not printed."""

    # Every character that is special in a URL or in configparser.
    PASSWORD = "p%40ss@w/or:d%%?#[x]&=+ %s"

    def make_db(self, **overrides):
        return Settings(
            _env_file=None,
            POSTGRES_USER="yarrow",
            POSTGRES_PASSWORD=self.PASSWORD,
            POSTGRES_HOST="db.example.edu",
            POSTGRES_PORT="6543",
            POSTGRES_DB="yarrow",
            **overrides,
        )

    @pytest.mark.parametrize("name", ["async_url", "sync_url"])
    def test_password_with_reserved_characters_survives(self, name):
        url = getattr(self.make_db(), name)

        assert url.password == self.PASSWORD
        assert (url.username, url.host, url.port, url.database) == (
            "yarrow",
            "db.example.edu",
            6543,
            "yarrow",
        )

    def test_the_engine_receives_the_exact_password(self):
        from sqlalchemy import create_engine

        engine = create_engine(self.make_db().sync_url)

        assert engine.url.password == self.PASSWORD
        assert engine.dialect.create_connect_args(engine.url)[1]["password"] == (
            self.PASSWORD
        )

    def test_printing_the_url_hides_the_password(self):
        url = self.make_db().async_url

        assert self.PASSWORD not in str(url)
        assert self.PASSWORD not in repr(url)
        assert "***" in str(url)

    def test_production_check_accepts_the_password(self):
        config = make_settings("production", POSTGRES_PASSWORD=self.PASSWORD)

        check_backend_config(config, make_storage())


class TestBlankStorageKeysMeanTheInstanceRole:
    """Finding 10: empty strings from the environment become None."""

    def test_real_empty_environment_values_are_read_as_unset(self, monkeypatch):
        from yarrow_storage.config import StorageSettings

        for name in ("S3_ENDPOINT", "S3_ACCESS_KEY", "S3_SECRET_KEY"):
            monkeypatch.setenv(name, "")
        monkeypatch.setenv("USE_LOCAL_STORAGE", "false")

        storage = StorageSettings(_env_file=None)

        assert storage.S3_ENDPOINT is None
        assert storage.S3_ACCESS_KEY is None
        assert storage.S3_SECRET_KEY is None
        # Still an acceptable production configuration: the instance role.
        check_backend_config(make_settings("production"), storage)

    def test_whitespace_only_keys_are_unset_too(self, monkeypatch):
        from yarrow_storage.config import StorageSettings

        monkeypatch.setenv("S3_ACCESS_KEY", "  ")
        monkeypatch.setenv("S3_SECRET_KEY", "\t")

        storage = StorageSettings(_env_file=None)

        assert (storage.S3_ACCESS_KEY, storage.S3_SECRET_KEY) == (None, None)

    def test_real_keys_are_kept(self, monkeypatch):
        from yarrow_storage.config import StorageSettings

        monkeypatch.setenv("S3_ACCESS_KEY", SAFE_ENV["S3_ACCESS_KEY"])
        monkeypatch.setenv("S3_SECRET_KEY", SAFE_ENV["S3_SECRET_KEY"])

        storage = StorageSettings(_env_file=None)

        assert storage.S3_ACCESS_KEY == SAFE_ENV["S3_ACCESS_KEY"]
        assert storage.S3_SECRET_KEY == SAFE_ENV["S3_SECRET_KEY"]

    def test_provider_gives_boto3_no_explicit_credentials(self, tmp_path):
        """The whole path, in a child process with real empty variables:
        boto3 must be left to resolve credentials itself (the role), which
        it only does when both keys are None."""
        probe = (
            "import boto3\n"
            "seen = {}\n"
            "boto3.client = lambda *a, **kw: seen.update(kw)\n"
            "from yarrow_storage.provider import S3StorageProvider\n"
            "S3StorageProvider()\n"
            "print(repr((seen['endpoint_url'], seen['aws_access_key_id'],"
            " seen['aws_secret_access_key'])))\n"
        )
        result = run_python(
            ["-c", probe],
            {"S3_ENDPOINT": "", "S3_ACCESS_KEY": "", "S3_SECRET_KEY": ""},
            tmp_path,
        )

        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == "(None, None, None)"

    def test_provider_normalizes_a_blank_key_set_after_loading(self, monkeypatch):
        from yarrow_storage import provider

        seen = {}
        monkeypatch.setattr(provider.boto3, "client", lambda *a, **kw: seen.update(kw))
        monkeypatch.setattr(provider.storage_settings, "S3_ACCESS_KEY", "")
        monkeypatch.setattr(provider.storage_settings, "S3_SECRET_KEY", "")

        provider.S3StorageProvider()

        assert seen["aws_access_key_id"] is None
        assert seen["aws_secret_access_key"] is None


# ---------------------------------------------------------------------------
# The real thing: start the service in a child process and watch it refuse.
# ---------------------------------------------------------------------------
def run_python(args: list[str], env: dict[str, str], cwd: Path):
    """Run a backend module with exactly ``env`` (plus what Python needs).

    ``cwd`` is an empty directory so that no .env file is picked up.
    """
    child_env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": str(BACKEND_DIR),
        **env,
    }
    return subprocess.run(
        [sys.executable, *args],
        env=child_env,
        check=False,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=120,
    )


class TestServiceStartup:
    def test_backend_does_not_start_in_production_without_secrets(self, tmp_path):
        result = run_python(
            ["-c", "import app.main"], {"ENVIRONMENT": "production"}, tmp_path
        )

        assert result.returncode != 0
        assert "Configuration error: the backend will not start" in result.stderr
        for setting in CRITICAL_SETTINGS:
            assert setting in result.stderr
        assert DEFAULT_SECRET_KEY not in result.stderr
        assert DEFAULT_POSTGRES_PASSWORD not in result.stderr

    def test_entrypoint_check_exits_non_zero_with_a_readable_message(self, tmp_path):
        result = run_python(
            ["-m", "app.core.config_checks"], {"ENVIRONMENT": "production"}, tmp_path
        )

        assert result.returncode == 1
        assert result.stderr.startswith("Configuration error:")
        assert "Traceback" not in result.stderr

    def test_backend_starts_in_production_when_configured(self, tmp_path):
        result = run_python(
            ["-c", "import app.main"],
            {"ENVIRONMENT": "production", **SAFE_ENV},
            tmp_path,
        )

        assert result.returncode == 0, result.stderr

    def test_backend_starts_in_development_with_no_settings_at_all(self, tmp_path):
        result = run_python(["-c", "import app.main"], {}, tmp_path)

        assert result.returncode == 0, result.stderr

    def test_seed_script_refuses_to_run_in_production(self, tmp_path):
        """Acceptance criterion 2, at the command line: no demo users."""
        result = run_python(
            ["-m", "app.db.seed"], {"ENVIRONMENT": "production", **SAFE_ENV}, tmp_path
        )

        assert result.returncode == 1
        assert "Refusing to seed" in result.stderr
        assert "No accounts were created" in result.stderr
        assert "Traceback" not in result.stderr

    @pytest.mark.parametrize("value", ["", " "])
    def test_backend_does_not_start_with_an_empty_environment(self, tmp_path, value):
        """Finding 5: what compose now passes through for ENVIRONMENT=."""
        result = run_python(["-c", "import app.main"], {"ENVIRONMENT": value}, tmp_path)

        assert result.returncode != 0
        assert "ENVIRONMENT" in result.stderr

    def test_development_starts_with_a_malformed_app_url(self, tmp_path):
        """Finding 13: this used to raise ValueError while importing the app."""
        result = run_python(
            ["-c", "import app.main"], {"NEXT_PUBLIC_APP_URL": "http://[::1"}, tmp_path
        )

        assert result.returncode == 0, result.stderr

    def test_production_reports_a_malformed_app_url_without_a_traceback(self, tmp_path):
        result = run_python(
            ["-m", "app.core.config_checks"],
            {
                **SAFE_ENV,
                "ENVIRONMENT": "production",
                "NEXT_PUBLIC_APP_URL": "https://[",
            },
            tmp_path,
        )

        assert result.returncode == 1
        assert "NEXT_PUBLIC_APP_URL is not a valid" in result.stderr
        assert "Traceback" not in result.stderr


class TestPreflightReportsItsMode:
    """Finding 11: the preflight says which mode it ran in, and a deployment
    check has to name the mode it expects."""

    def preflight(self, args: list[str], env: dict[str, str], cwd: Path):
        return run_python(["-m", "app.core.config_checks", *args], env, cwd)

    def test_expected_mode_fails_when_the_settings_were_not_loaded(self, tmp_path):
        """The documented mistake: a .env that this directory does not see.
        The process is in development mode and must not report success."""
        (tmp_path / "elsewhere").mkdir()
        (tmp_path / ".env").write_text("ENVIRONMENT=production\n")

        result = self.preflight(["--expect", "production"], {}, tmp_path / "elsewhere")

        assert result.returncode == 1
        assert "expected ENVIRONMENT=production" in result.stderr
        assert "running with ENVIRONMENT=development" in result.stderr
        assert "passed" not in result.stdout

    def test_expected_mode_passes_when_it_is_in_effect(self, tmp_path):
        result = self.preflight(
            ["--expect", "production"],
            {"ENVIRONMENT": "production", **SAFE_ENV},
            tmp_path,
        )

        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == (
            "Configuration check passed (ENVIRONMENT=production)."
        )

    def test_wrong_deployed_mode_fails(self, tmp_path):
        result = self.preflight(
            ["--expect", "production"], {"ENVIRONMENT": "staging", **SAFE_ENV}, tmp_path
        )

        assert result.returncode == 1
        assert "running with ENVIRONMENT=staging" in result.stderr

    def test_expected_mode_still_reports_unsafe_settings(self, tmp_path):
        result = self.preflight(
            ["--expect", "production"], {"ENVIRONMENT": "production"}, tmp_path
        )

        assert result.returncode == 1
        assert result.stderr.startswith("Configuration error:")

    def test_development_run_says_nothing_was_checked(self, tmp_path):
        """What the container entrypoint runs in development: still exit 0,
        but it cannot be mistaken for a deployment that passed."""
        result = self.preflight([], {}, tmp_path)

        assert result.returncode == 0, result.stderr
        assert "ENVIRONMENT=development" in result.stdout
        assert "safeguards are OFF" in result.stdout
        assert "passed" not in result.stdout

    def test_development_is_not_an_acceptable_expectation(self, tmp_path):
        result = self.preflight(["--expect", "development"], {}, tmp_path)

        assert result.returncode == 2

    def test_guide_runs_the_preflight_with_an_expected_mode(self):
        guide = repo_file("docs", "deployment.md").read_text()
        commands = [
            line.strip()
            for line in guide.splitlines()
            if "python -m app.core.config_checks" in line
            and not line.lstrip().startswith(("-", "|"))
            and "`" not in line
        ]

        assert commands, "the guide must show how to run the preflight"
        assert all("--expect" in command for command in commands)


class TestMigrationsWithAReservedCharacterPassword:
    """Finding 2: Alembic used to store the URL through configparser, which
    raised on "%" and printed the password, up to 30 times in a row."""

    PASSWORD = "p%40ss@w/or:d%%?#x %s"
    PROBE = (
        "import sys\n"
        "from alembic import command\n"
        "from alembic.config import Config\n"
        "config = Config(sys.argv[1] + '/alembic.ini')\n"
        "config.set_main_option('script_location', sys.argv[1] + '/alembic')\n"
        "command.upgrade(config, sys.argv[2], sql=sys.argv[3] == 'offline')\n"
    )

    def migrate(self, tmp_path, revisions: str, mode: str):
        return run_python(
            ["-c", self.PROBE, str(BACKEND_DIR), revisions, mode],
            {
                "ENVIRONMENT": "production",
                **SAFE_ENV,
                "POSTGRES_PASSWORD": self.PASSWORD,
                # Nothing listens here, so the online run fails to connect
                # without ever reaching a real database.
                "POSTGRES_HOST": "127.0.0.1",
                "POSTGRES_PORT": "1",
            },
            tmp_path,
        )

    def test_offline_migration_runs_and_does_not_print_the_password(self, tmp_path):
        result = self.migrate(tmp_path, "0033:0034", "offline")

        assert result.returncode == 0, result.stderr
        assert "is_sample_account" in result.stdout
        assert self.PASSWORD not in result.stdout + result.stderr

    def test_failed_connection_does_not_print_the_password(self, tmp_path):
        result = self.migrate(tmp_path, "head", "online")

        output = result.stdout + result.stderr
        assert result.returncode != 0
        # It got as far as trying to connect: the URL itself was accepted.
        assert "interpolation" not in output
        assert "Connect call failed" in output or "refused" in output.lower()
        assert self.PASSWORD not in output
        assert "p%40ss" not in output

    def test_env_does_not_route_the_url_through_alembic_options(self):
        env = (BACKEND_DIR / "alembic" / "env.py").read_text()
        code = "\n".join(
            line for line in env.splitlines() if not line.lstrip().startswith("#")
        )

        assert "set_main_option" not in code
        assert "get_main_option" not in code
        assert "sqlalchemy.url =" not in (BACKEND_DIR / "alembic.ini").read_text()


class TestDeployedFrontendCanCallTheApi:
    """Second review, item 2, on the real application: a browser preflight
    for an authenticated request, as the deployed frontend sends it."""

    PROBE = (
        "import json, sys\n"
        "from starlette.testclient import TestClient\n"
        "from app.main import app\n"
        "client = TestClient(app)\n"
        "out = {}\n"
        "for origin in sys.argv[1:]:\n"
        "    r = client.options('/api/v1/auth/me', headers={\n"
        "        'Origin': origin,\n"
        "        'Access-Control-Request-Method': 'GET',\n"
        "        'Access-Control-Request-Headers': 'authorization'})\n"
        "    out[origin] = [r.status_code, dict(r.headers)]\n"
        "print(json.dumps(out))\n"
    )
    FRONTEND = "https://yarrow.example.edu"
    LOCAL = "http://localhost:3000"
    OTHER = "https://evil.example"

    def preflight(self, env: dict[str, str], cwd: Path) -> dict:
        import json

        result = run_python(
            ["-c", self.PROBE, self.FRONTEND, self.LOCAL, self.OTHER], env, cwd
        )
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout.strip().splitlines()[-1])

    @pytest.mark.parametrize("environment", ["staging", "production"])
    def test_deployed_api_accepts_its_frontend_and_nothing_else(
        self, tmp_path, environment
    ):
        replies = self.preflight({"ENVIRONMENT": environment, **SAFE_ENV}, tmp_path)

        status, headers = replies[self.FRONTEND]
        assert status == 200
        assert headers["access-control-allow-origin"] == self.FRONTEND
        assert headers["access-control-allow-credentials"] == "true"
        assert "authorization" in headers["access-control-allow-headers"].lower()
        for refused in (self.LOCAL, self.OTHER):
            status, headers = replies[refused]
            assert status == 400
            assert "access-control-allow-origin" not in headers

    def test_development_api_still_accepts_the_local_frontend(self, tmp_path):
        replies = self.preflight({}, tmp_path)

        status, headers = replies[self.LOCAL]
        assert status == 200
        assert headers["access-control-allow-origin"] == self.LOCAL
        assert replies[self.FRONTEND][0] == 400


class TestRepositoryFilesMayBeAbsent:
    """Second review, item 8: `docker compose exec backend pytest`. The
    container mounts only backend/ and packages/, so the smoke script, the
    workflows, docker-compose.yml and the guide are not there."""

    def run_pytest(self, tmp_path, *args: str):
        empty_root = tmp_path / "no-repository-here"
        empty_root.mkdir()
        return subprocess.run(
            [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", *args],
            env={**os.environ, "YARROW_TEST_REPO_ROOT": str(empty_root)},
            cwd=BACKEND_DIR,
            check=False,
            capture_output=True,
            text=True,
            timeout=300,
        )

    def test_modules_that_need_the_script_or_workflows_are_skipped(self, tmp_path):
        result = self.run_pytest(
            tmp_path,
            "-rs",
            "tests/unit/test_smoke_check.py",
            "tests/unit/test_release_workflows.py",
            "tests/api/test_smoke_check_contract.py",
        )

        output = result.stdout + result.stderr
        # Exit status 5 is pytest's "no tests ran": nothing failed or errored.
        assert result.returncode == 5, output
        assert "3 skipped" in output
        assert "error" not in output.lower()
        assert "scripts/smoke_check.py is not available here" in output
        assert "smoke-check.yml is not available here" in output
        assert "compose backend container" in output

    def test_single_tests_that_read_a_repository_file_are_skipped(self, tmp_path):
        result = self.run_pytest(
            tmp_path,
            "-rs",
            "tests/unit/test_production_config.py",
            "-k",
            "compose_passes or example_env_still or guide_runs or ImagesCarry "
            "or example_file_tls",
        )

        output = result.stdout + result.stderr
        assert result.returncode == 0, output
        assert "8 skipped" in output
        assert "failed" not in output and "error" not in output.lower()
        assert "docker-compose.yml is not available here" in output

    def test_tests_that_need_no_repository_file_still_run(self, tmp_path):
        result = self.run_pytest(
            tmp_path, "tests/unit/test_production_config.py", "-k", "TestSenderAddress"
        )

        output = result.stdout + result.stderr
        assert result.returncode == 0, output
        assert "passed" in output and "skipped" not in output
