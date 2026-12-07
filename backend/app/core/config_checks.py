"""Startup configuration check for the backend (NFR-23).

``check_backend_config()`` runs when ``app.main`` is imported, so the API
cannot serve a request with an unsafe configuration. The container
entrypoint also runs this module on its own before the migrations
(``python -m app.core.config_checks``), which turns a bad deployment into
one readable message and a non-zero exit instead of a traceback.

The rules shared with the worker (database, object storage) live in
``yarrow_db.deployment``. The ones below are the backend's own.
"""

import argparse
import sys
from email.utils import parseaddr
from urllib.parse import SplitResult, urlsplit

from yarrow_db.deployment import (
    DEFAULT_SECRET_KEY,
    DEPLOYED_ENVIRONMENTS,
    MIN_SECRET_KEY_LENGTH,
    PRODUCTION,
    ConfigurationError,
    Problem,
    database_problems,
    enforce,
    is_blank,
    is_deployed,
    is_loopback_host,
    normalize_hostname,
    secret_problems,
    storage_problems,
)
from yarrow_storage.config import storage_settings

from app.core.config import Settings, settings

# Compose's mail catcher, by service name and by container name: it accepts
# every message and delivers none, and its inbox is a public web page.
DEVELOPMENT_SMTP_HOSTS = frozenset({"mailpit", "yarrow_mailpit"})
# The reserved domain of the sample accounts and the default sender address.
DEVELOPMENT_EMAIL_DOMAIN = "yarrow.local"


def sender_problems(config: Settings) -> list[Problem]:
    """EMAIL_FROM must hold an address mail servers will accept as a sender.

    The header is parsed, so "Yarrow <no-reply@example.edu>" is read as its
    address, and only that address's domain is compared with the development
    one: a real domain that merely contains the text is fine.
    """
    if is_blank(config.EMAIL_FROM):
        return [Problem("EMAIL_FROM", "is missing or empty")]
    # A line break would let the value add headers of its own to every email.
    has_line_break = "\r" in config.EMAIL_FROM or "\n" in config.EMAIL_FROM
    _, address = parseaddr(config.EMAIL_FROM)
    local, at, domain = address.rpartition("@")
    domain = normalize_hostname(domain)
    if has_line_break or not at or not local or "." not in domain or " " in address:
        return [
            Problem(
                "EMAIL_FROM",
                "is not a usable sender address (expected name@domain or "
                "Name <name@domain>)",
            )
        ]
    if domain == DEVELOPMENT_EMAIL_DOMAIN or domain.endswith(
        "." + DEVELOPMENT_EMAIL_DOMAIN
    ):
        return [Problem("EMAIL_FROM", "is still set to the development sender address")]
    return []


def mail_problems(config: Settings) -> list[Problem]:
    """Sign-up and password reset both depend on email reaching the user.

    Mail goes through Resend when RESEND_API_KEY is set; the SMTP settings are
    then unused, so they are not checked. Otherwise SMTP_HOST is required.
    """
    problems = []
    if not is_blank(config.RESEND_API_KEY):
        return [*log_body_problems(config), *sender_problems(config)]
    if is_blank(config.SMTP_HOST):
        problems.append(
            Problem(
                "SMTP_HOST",
                "is missing or empty, and so is RESEND_API_KEY (verification "
                "and password reset emails would not be sent)",
            )
        )
    elif normalize_hostname(config.SMTP_HOST) in DEVELOPMENT_SMTP_HOSTS:
        # Compared in normalized form: "MAILPIT" and "mailpit." resolve to
        # the same container as "mailpit".
        problems.append(
            Problem("SMTP_HOST", "is still set to the development mail catcher")
        )
    if not is_blank(config.SMTP_USER) and is_blank(config.SMTP_PASSWORD):
        problems.append(
            Problem("SMTP_PASSWORD", "is missing or empty while SMTP_USER is set")
        )
    has_credentials = not is_blank(config.SMTP_USER) or not is_blank(
        config.SMTP_PASSWORD
    )
    if has_credentials and not config.SMTP_USE_TLS:
        problems.append(
            Problem(
                "SMTP_USE_TLS",
                "must be true when SMTP_USER or SMTP_PASSWORD is set (the "
                "mail server login would be sent unencrypted)",
            )
        )
    problems += log_body_problems(config)
    problems += sender_problems(config)
    return problems


def log_body_problems(config: Settings) -> list[Problem]:
    if config.LOG_EMAIL_BODIES:
        return [
            Problem(
                "LOG_EMAIL_BODIES",
                "must be false (it writes verification codes and reset links "
                "to the log)",
            )
        ]
    return []


def parse_app_url(config: Settings) -> SplitResult | None:
    """NEXT_PUBLIC_APP_URL split once, or None when it is not a web address.

    urlsplit raises on some malformed input (an unmatched IPv6 bracket, for
    one). That is reported as a problem with the setting, not as a crash.
    """
    try:
        url = urlsplit((config.NEXT_PUBLIC_APP_URL or "").strip())
        _ = url.port  # raises ValueError on a non-numeric port
    except ValueError:
        return None
    if url.scheme not in ("http", "https") or not url.hostname:
        return None
    # The setting is the site's address, to which paths are appended. A
    # query, a fragment or a user name is not part of one.
    if url.query or url.fragment or url.username or url.password:
        return None
    return url


def app_origin(config: Settings) -> str | None:
    """scheme://host[:port] of NEXT_PUBLIC_APP_URL: the origin a browser
    sends when the deployed frontend calls this API. None if not usable."""
    url = parse_app_url(config)
    if url is None:
        return None
    host = url.hostname
    if ":" in host:  # IPv6 literal
        host = f"[{host}]"
    default_port = {"http": 80, "https": 443}[url.scheme]
    port = "" if url.port in (None, default_port) else f":{url.port}"
    return f"{url.scheme}://{host}{port}"


# What the frontend is served from by `npm run dev` and by compose.
DEVELOPMENT_CORS_ORIGINS = ("http://localhost:3000",)


def cors_allowed_origins(config: Settings = settings) -> list[str]:
    """Origins whose pages may call the API from a browser.

    Development keeps the local frontend. A deployment allows exactly the
    origin of its own frontend, NEXT_PUBLIC_APP_URL, which startup has
    already validated; localhost is not allowed there, since any program on
    a visitor's machine can serve a page from it.
    """
    if not is_deployed(config.ENVIRONMENT):
        return list(DEVELOPMENT_CORS_ORIGINS)
    origin = app_origin(config)
    return [origin] if origin else []


def app_url_problems(config: Settings) -> list[Problem]:
    """NEXT_PUBLIC_APP_URL is the address put into emailed reset links."""
    if is_blank(config.NEXT_PUBLIC_APP_URL):
        return [Problem("NEXT_PUBLIC_APP_URL", "is missing or empty")]
    url = parse_app_url(config)
    if url is None:
        return [
            Problem(
                "NEXT_PUBLIC_APP_URL",
                "is not a valid http:// or https:// address (a plain "
                "address: no user name, query string or fragment)",
            )
        ]
    # is_loopback_host normalizes first, so "LOCALHOST", "localhost." and
    # every 127.x.x.x or ::1 spelling are caught, not only three literals.
    if is_loopback_host(url.hostname):
        return [
            Problem(
                "NEXT_PUBLIC_APP_URL",
                "still points at this machine (localhost or a loopback "
                "address), so emailed links would not open",
            )
        ]
    return []


def https_problems(config: Settings) -> list[Problem]:
    """Production only: the app must be served, and linked to, over HTTPS.

    Staging is exempt so that it can be rehearsed on plain HTTP, which is
    also how the smoke-check workflow starts the backend in CI.
    """
    if config.ENVIRONMENT != PRODUCTION:
        return []
    problems = []
    if not config.ENFORCE_HTTPS:
        problems.append(
            Problem(
                "ENFORCE_HTTPS",
                "must be true in production (plain-HTTP requests would be "
                "served instead of redirected)",
            )
        )
    url = parse_app_url(config)
    # A missing, malformed or loopback address is already reported by
    # app_url_problems; only a usable address is checked for its scheme.
    if url is not None and not is_loopback_host(url.hostname) and url.scheme != "https":
        problems.append(
            Problem("NEXT_PUBLIC_APP_URL", "must be an https:// address in production")
        )
    return problems


def backend_problems(config: Settings, storage=storage_settings) -> list[Problem]:
    """Every critical setting that is unsafe for a deployed backend."""
    return [
        *secret_problems(
            "SECRET_KEY",
            config.SECRET_KEY,
            known_defaults=(DEFAULT_SECRET_KEY,),
            min_length=MIN_SECRET_KEY_LENGTH,
        ),
        *database_problems(config),
        *storage_problems(storage),
        *mail_problems(config),
        *app_url_problems(config),
        *https_problems(config),
    ]


def check_backend_config(config: Settings = settings, storage=storage_settings) -> None:
    """Raise ConfigurationError if a staging/production backend is unsafe.

    Does nothing in development, where the defaults are meant to be used:
    the settings are not even inspected, so nothing about a development
    value can stop a local start.
    """
    if not is_deployed(config.ENVIRONMENT):
        return
    enforce("backend", config.ENVIRONMENT, backend_problems(config, storage))


def main(argv: list[str] | None = None) -> int:
    """The preflight: ``python -m app.core.config_checks [--expect MODE]``.

    It always prints the mode it actually ran in. A deployment check must
    pass ``--expect staging`` or ``--expect production``: without it, a
    shell that did not load the deployment's settings runs in development
    mode, where nothing is checked, and would report success.
    """
    parser = argparse.ArgumentParser(
        prog="python -m app.core.config_checks",
        description="Check this process's settings the way startup does.",
    )
    parser.add_argument(
        "--expect",
        choices=sorted(DEPLOYED_ENVIRONMENTS),
        help="fail unless ENVIRONMENT, as this process reads it, is this mode",
    )
    args = parser.parse_args(argv)

    mode = settings.ENVIRONMENT
    if args.expect is not None and mode != args.expect:
        print(
            f"Configuration check FAILED: expected ENVIRONMENT={args.expect}, "
            f"but this process is running with ENVIRONMENT={mode}. The "
            "deployment's settings were not loaded here. Run the check in "
            "the service's own environment: the same container, or the same "
            "environment variables (a .env file is only read from the "
            "current directory). Nothing was checked.",
            file=sys.stderr,
        )
        return 1
    try:
        check_backend_config()
    except ConfigurationError as error:
        print(error, file=sys.stderr)
        return 1
    if is_deployed(mode):
        print(f"Configuration check passed (ENVIRONMENT={mode}).")
    else:
        print(
            f"Configuration check: ENVIRONMENT={mode}. Development mode: the "
            "staging and production safeguards are OFF and no setting was "
            "checked. To check a deployment, run this with its settings and "
            "--expect staging or --expect production."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
