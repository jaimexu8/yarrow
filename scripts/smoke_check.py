#!/usr/bin/env python3
"""Deployment smoke check (NFR-23).

Answers one question about a running Yarrow deployment: did it start, and
can a real user sign in and use the API? Run it against staging before a
release, and against production right after one.

    SMOKE_BASE_URL=https://staging.example.edu \\
    SMOKE_EMAIL=smoke@example.edu \\
    SMOKE_PASSWORD=... \\
    python3 scripts/smoke_check.py

Checks, in order (it stops at the first failure):

  1. startup    the API answers at all, waiting up to the startup timeout
  2. health     GET /api/v1/health reports healthy, with the database and
                the queue both connected
  3. mode       the deployment says it runs in staging or production mode
  4. commit     the deployment was built from the expected commit
                (only when SMOKE_EXPECTED_COMMIT is set)
  5. auth wall  GET /api/v1/auth/me without a token is refused
  6. browser    a browser page on the frontend's origin may call the API
                (only when SMOKE_FRONTEND_ORIGIN is set)
  7. sign-in    the test account logs in and reads its own profile
  8. samples    neither development sample account is accepted

Exit status: 0 every check passed, 1 a check failed, 2 the check itself was
not configured. Anything but 0 must block the release.

Settings (environment variables, never arguments, so that credentials stay
out of shell history and CI logs):

  SMOKE_BASE_URL                 required, e.g. https://staging.example.edu
                                 Must be https://.
  SMOKE_ALLOW_LOOPBACK_HTTP      "true" also accepts plain http://, and only
                                 for this machine (localhost, 127.0.0.1).
                                 For CI's fresh build and local runs; never
                                 set it when checking a deployment.
  SMOKE_EMAIL, SMOKE_PASSWORD    required, a verified test account
  SMOKE_EXPECTED_COMMIT          git SHA (7 to 40 hex digits) the deployment
                                 must report; the release gate sets it
  SMOKE_EXPECTED_ENVIRONMENT     "staging" or "production": the mode the
                                 deployment must report, when it has to be
                                 exactly one of them
  SMOKE_FRONTEND_ORIGIN          the deployed frontend's origin, e.g.
                                 https://yarrow.example.edu. When set, the
                                 API must accept a browser preflight from it
  SMOKE_STARTUP_TIMEOUT_SECONDS  how long to wait for startup (default 60)
  SMOKE_REQUEST_TIMEOUT_SECONDS  per-request timeout (default 10)
  SMOKE_ALLOW_SAMPLE_ACCOUNTS    "true" is for a local development stack:
                                 the sample-account check is skipped. Refused
                                 unless SMOKE_BASE_URL is this machine, and
                                 the check fails unless the deployment then
                                 reports development mode

The password and the token are sent only to the origin in SMOKE_BASE_URL: a
redirect to any other scheme, host or port fails the check instead of being
followed.

Standard library only, so it runs anywhere Python 3.11+ does, with nothing
to install. It never prints the password or the token.
"""

import ipaddress
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

# The published development sample accounts
# (backend/app/core/sample_accounts.py). Kept as literals so this script
# needs nothing from the backend package; a backend test keeps them equal.
SAMPLE_ACCOUNTS = (
    ("admin@yarrow.local", "admin123"),
    ("user@yarrow.local", "user123"),
)

DEVELOPMENT = "development"
DEPLOYED_ENVIRONMENTS = ("staging", "production")
# What GET /api/v1/health must report for each dependency.
HEALTH_DEPENDENCIES = ("database", "valkey")
COMMIT_PATTERN = re.compile(r"[0-9a-f]{7,40}")

EXIT_OK = 0
EXIT_CHECK_FAILED = 1
EXIT_NOT_CONFIGURED = 2


class CheckFailed(Exception):
    """A check did not pass. The message is written for a release reviewer."""


class NotConfigured(Exception):
    """The smoke check was started without the settings it needs."""


def is_loopback_host(host: str) -> bool:
    """localhost, *.localhost, or a loopback IP address: this machine only."""
    name = host.strip().lower().rstrip(".").strip("[]")
    if name == "localhost" or name.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(name).is_loopback
    except ValueError:
        return False


def origin_of(url: str) -> tuple[str, str, int | None]:
    """(scheme, host, port) with default ports filled in; raises ValueError."""
    parts = urllib.parse.urlsplit(url)
    scheme = parts.scheme.lower()
    port = parts.port or {"http": 80, "https": 443}.get(scheme)
    return scheme, (parts.hostname or "").lower().rstrip("."), port


def is_true(env: dict[str, str], name: str) -> bool:
    return env.get(name, "").strip().lower() in ("1", "true", "yes")


def checked_origin(raw: str) -> str:
    """SMOKE_FRONTEND_ORIGIN as a browser would send it: scheme://host[:port]."""
    value = raw.strip().rstrip("/")
    try:
        parts = urllib.parse.urlsplit(value)
        _ = parts.port
    except ValueError:
        parts = None
    if (
        parts is None
        or parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.path
        or parts.query
        or parts.fragment
        or parts.username
    ):
        raise NotConfigured(
            "SMOKE_FRONTEND_ORIGIN must be an origin such as "
            "https://yarrow.example.edu (no path)"
        )
    return value.lower()


def checked_base_url(raw: str, *, allow_loopback_http: bool = False) -> str:
    """SMOKE_BASE_URL, validated. The account's password is sent to it."""
    base_url = raw.strip().rstrip("/")
    try:
        parts = urllib.parse.urlsplit(base_url)
        _ = parts.port  # raises ValueError on a malformed port
    except ValueError:
        raise NotConfigured("SMOKE_BASE_URL is not a valid URL") from None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise NotConfigured("SMOKE_BASE_URL must start with https://")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise NotConfigured(
            "SMOKE_BASE_URL must be a plain address: no user name, password, "
            "query string or fragment"
        )
    if parts.scheme == "http" and not (
        allow_loopback_http and is_loopback_host(parts.hostname)
    ):
        raise NotConfigured(
            "SMOKE_BASE_URL must start with https://. Plain http:// would "
            "send the test account's password unencrypted. It is accepted "
            "only for this machine (localhost or 127.0.0.1), and only with "
            "SMOKE_ALLOW_LOOPBACK_HTTP=true."
        )
    return base_url


@dataclass(frozen=True)
class SmokeConfig:
    base_url: str
    email: str
    password: str
    startup_timeout: float = 60.0
    request_timeout: float = 10.0
    allow_sample_accounts: bool = False
    expected_commit: str | None = None
    expected_environment: str | None = None
    frontend_origin: str | None = None

    @classmethod
    def from_env(cls, env: dict[str, str]) -> "SmokeConfig":
        missing = [
            name
            for name in ("SMOKE_BASE_URL", "SMOKE_EMAIL", "SMOKE_PASSWORD")
            if not env.get(name, "").strip()
        ]
        if missing:
            raise NotConfigured(
                "missing required environment variable(s): " + ", ".join(missing)
            )
        base_url = checked_base_url(
            env["SMOKE_BASE_URL"],
            allow_loopback_http=is_true(env, "SMOKE_ALLOW_LOOPBACK_HTTP"),
        )
        try:
            startup_timeout = float(env.get("SMOKE_STARTUP_TIMEOUT_SECONDS") or 60)
            request_timeout = float(env.get("SMOKE_REQUEST_TIMEOUT_SECONDS") or 10)
        except ValueError:
            raise NotConfigured(
                "the SMOKE_*_TIMEOUT_SECONDS values must be numbers"
            ) from None

        expected_commit = env.get("SMOKE_EXPECTED_COMMIT", "").strip().lower() or None
        if expected_commit and not COMMIT_PATTERN.fullmatch(expected_commit):
            raise NotConfigured(
                "SMOKE_EXPECTED_COMMIT must be a git commit SHA (7 to 40 hex digits)"
            )
        expected_environment = (
            env.get("SMOKE_EXPECTED_ENVIRONMENT", "").strip().lower() or None
        )
        if expected_environment and expected_environment not in DEPLOYED_ENVIRONMENTS:
            raise NotConfigured(
                "SMOKE_EXPECTED_ENVIRONMENT must be staging or production"
            )
        allow_sample_accounts = is_true(env, "SMOKE_ALLOW_SAMPLE_ACCOUNTS")
        if allow_sample_accounts and not is_loopback_host(
            urllib.parse.urlsplit(base_url).hostname or ""
        ):
            raise NotConfigured(
                "SMOKE_ALLOW_SAMPLE_ACCOUNTS is only for a development stack "
                "on this machine: SMOKE_BASE_URL must be localhost or "
                "127.0.0.1. A deployment is never checked with it."
            )
        frontend_origin = env.get("SMOKE_FRONTEND_ORIGIN", "").strip()
        if allow_sample_accounts and expected_environment:
            raise NotConfigured(
                "SMOKE_ALLOW_SAMPLE_ACCOUNTS is for a development stack and "
                "cannot be combined with SMOKE_EXPECTED_ENVIRONMENT"
            )
        return cls(
            base_url=base_url,
            email=env["SMOKE_EMAIL"].strip(),
            password=env["SMOKE_PASSWORD"],
            startup_timeout=startup_timeout,
            request_timeout=request_timeout,
            allow_sample_accounts=allow_sample_accounts,
            expected_commit=expected_commit,
            expected_environment=expected_environment,
            frontend_origin=checked_origin(frontend_origin)
            if frontend_origin
            else None,
        )


@dataclass(frozen=True)
class Reply:
    status: int
    body: bytes
    # Response headers, names in lower case.
    headers: dict[str, str] = field(default_factory=dict)

    def json(self) -> dict:
        try:
            parsed = json.loads(self.body)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}


class SameOriginRedirects(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only within the origin the check was pointed at.

    urllib would otherwise replay the request, Authorization header
    included, at whatever address the response names.
    """

    def __init__(self, base_url: str) -> None:
        self.origin = origin_of(base_url)

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        try:
            target = origin_of(newurl)
        except ValueError:
            target = None
        if target != self.origin:
            raise CheckFailed(
                f"{req.get_method()} {urllib.parse.urlsplit(req.full_url).path} "
                f"was redirected (HTTP {code}) to a different origin, which "
                "the check does not follow because it would send the test "
                "account's credentials there. Set SMOKE_BASE_URL to the "
                "address the API is actually served from."
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def request(
    config: SmokeConfig,
    method: str,
    path: str,
    *,
    form: dict[str, str] | None = None,
    token: str | None = None,
    extra_headers: dict[str, str] | None = None,
) -> Reply:
    """One HTTP request. Any HTTP status is a Reply; no answer is an OSError."""
    headers = {"Accept": "application/json", **(extra_headers or {})}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    data = urllib.parse.urlencode(form).encode() if form is not None else None
    req = urllib.request.Request(
        config.base_url + path, data=data, headers=headers, method=method
    )
    opener = urllib.request.build_opener(SameOriginRedirects(config.base_url))
    try:
        with opener.open(req, timeout=config.request_timeout) as response:
            return Reply(response.status, response.read(), lower(response.headers))
    except urllib.error.HTTPError as error:
        # 4xx and 5xx are answers too; the checks decide what they mean.
        return Reply(error.code, error.read(), lower(error.headers))


def lower(headers) -> dict[str, str]:
    return {name.lower(): value for name, value in (headers or {}).items()}


def reach(config: SmokeConfig, method: str, path: str, **kwargs) -> Reply:
    """``request``, with "no answer" turned into a failed check."""
    try:
        return request(config, method, path, **kwargs)
    except OSError as error:
        raise CheckFailed(
            f"{method} {path} got no answer ({describe(error)})"
        ) from None


def describe(error: OSError) -> str:
    reason = getattr(error, "reason", None) or error
    return str(reason) or type(error).__name__


def check_startup(config: SmokeConfig) -> str:
    """Wait until the API answers anything at all."""
    deadline = time.monotonic() + config.startup_timeout
    while True:
        try:
            request(config, "GET", "/api/v1/health")
            return f"{config.base_url} is answering requests"
        except OSError as error:
            if time.monotonic() >= deadline:
                raise CheckFailed(
                    f"{config.base_url} did not answer within "
                    f"{config.startup_timeout:g}s ({describe(error)}). The "
                    "service did not start: check its logs for a "
                    "configuration error."
                ) from None
            time.sleep(min(2.0, max(0.1, config.startup_timeout / 30)))


def read_health(config: SmokeConfig) -> dict:
    reply = reach(config, "GET", "/api/v1/health")
    if reply.status != 200:
        raise CheckFailed(f"GET /api/v1/health returned HTTP {reply.status}")
    return reply.json()


def check_health(config: SmokeConfig) -> str:
    body = read_health(config)
    # Each dependency is read on its own. The summary "status" alone is not
    # trusted: a reply that says healthy while naming a dependency as down,
    # or leaving one out, is a failure.
    down = sorted(
        name
        for name in HEALTH_DEPENDENCIES
        if name in body and body[name] != "connected"
    )
    missing = sorted(name for name in HEALTH_DEPENDENCIES if name not in body)
    if down:
        raise CheckFailed(
            f"the service reports itself unhealthy (unavailable: {', '.join(down)})"
        )
    if missing:
        raise CheckFailed(
            "the health response does not report on: " + ", ".join(missing)
        )
    if body.get("status") != "healthy":
        raise CheckFailed("the service reports itself unhealthy (no detail)")
    return "health endpoint reports healthy: database and queue connected"


def check_mode(config: SmokeConfig) -> str:
    """The deployment's own account of its mode, independent of any login."""
    mode = read_health(config).get("environment")
    if not isinstance(mode, str) or not mode:
        raise CheckFailed(
            "the health response does not say which ENVIRONMENT the "
            "deployment runs in, so it cannot be shown to be staging or "
            "production"
        )
    if config.allow_sample_accounts:
        # The flag turns the sample-account check off, so it may only ever
        # describe a development stack. A deployment that reports staging or
        # production is being checked with the wrong settings.
        if mode != DEVELOPMENT:
            raise CheckFailed(
                f"SMOKE_ALLOW_SAMPLE_ACCOUNTS is set, but the deployment runs "
                f"with ENVIRONMENT={mode}. The flag is only for a local "
                "development stack; remove it to check this deployment."
            )
        return "development mode (accepted: SMOKE_ALLOW_SAMPLE_ACCOUNTS is set)"
    if config.expected_environment is not None:
        if mode != config.expected_environment:
            raise CheckFailed(
                f"the deployment runs with ENVIRONMENT={mode}, expected "
                f"{config.expected_environment}"
            )
        return f"deployment runs in {mode} mode"
    if mode in DEPLOYED_ENVIRONMENTS:
        return f"deployment runs in {mode} mode"
    raise CheckFailed(
        f"the deployment runs with ENVIRONMENT={mode}: the staging and "
        "production safeguards are off. Set ENVIRONMENT=staging or "
        "production on the backend and the worker."
    )


def check_commit(config: SmokeConfig) -> str:
    if config.expected_commit is None:
        return "skipped (SMOKE_EXPECTED_COMMIT is not set)"
    deployed = str(read_health(config).get("commit") or "").strip().lower()
    if not COMMIT_PATTERN.fullmatch(deployed):
        raise CheckFailed(
            "the deployment does not report the commit it was built from "
            "(set BUILD_COMMIT when building or starting the backend), so it "
            f"cannot be shown to be {config.expected_commit[:12]}"
        )
    # Either side may be abbreviated; both are at least 7 hex digits.
    if not (
        deployed.startswith(config.expected_commit)
        or config.expected_commit.startswith(deployed)
    ):
        raise CheckFailed(
            f"the deployment was built from commit {deployed[:12]}, not from "
            f"the commit being released ({config.expected_commit[:12]})"
        )
    return f"deployment was built from commit {deployed[:12]}"


def check_auth_wall(config: SmokeConfig) -> str:
    reply = reach(config, "GET", "/api/v1/auth/me")
    if reply.status != 401:
        raise CheckFailed(
            "GET /api/v1/auth/me without a token returned HTTP "
            f"{reply.status}, expected 401"
        )
    return "authenticated API refuses requests without a token"


def check_browser_access(config: SmokeConfig) -> str:
    """The preflight a browser sends before an authenticated API call.

    Without it a deployment can be healthy and serve this script while every
    request from the real frontend is blocked by the browser.
    """
    origin = config.frontend_origin
    if origin is None:
        return "skipped (SMOKE_FRONTEND_ORIGIN is not set)"
    reply = reach(
        config,
        "OPTIONS",
        "/api/v1/auth/me",
        extra_headers={
            "Origin": origin,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    allowed_origin = reply.headers.get("access-control-allow-origin", "")
    allowed_headers = reply.headers.get("access-control-allow-headers", "").lower()
    credentials = reply.headers.get("access-control-allow-credentials", "").lower()
    if reply.status != 200 or allowed_origin.rstrip("/").lower() != origin:
        raise CheckFailed(
            f"the API does not accept browser requests from {origin} "
            f"(preflight returned HTTP {reply.status}). Set "
            "NEXT_PUBLIC_APP_URL on the backend to the frontend's address."
        )
    if "authorization" not in allowed_headers and allowed_headers != "*":
        raise CheckFailed(
            f"the API accepts {origin} but not its Authorization header, so "
            "signed-in requests from the frontend would be blocked"
        )
    if credentials != "true":
        raise CheckFailed(
            f"the API accepts {origin} but does not allow credentials for it"
        )
    return f"API accepts signed-in browser requests from {origin}"


def check_sign_in(config: SmokeConfig) -> str:
    login = reach(
        config,
        "POST",
        "/api/v1/auth/login",
        form={"username": config.email, "password": config.password},
    )
    if login.status != 200:
        raise CheckFailed(
            f"login as the test account returned HTTP {login.status}. Check "
            "SMOKE_EMAIL and SMOKE_PASSWORD, and that the account exists and "
            "is verified."
        )
    token = login.json().get("access_token")
    if not token:
        raise CheckFailed("login succeeded but returned no access token")

    me = reach(config, "GET", "/api/v1/auth/me", token=token)
    if me.status != 200:
        raise CheckFailed(
            f"GET /api/v1/auth/me with a fresh token returned HTTP {me.status}"
        )
    if str(me.json().get("email", "")).lower() != config.email.lower():
        raise CheckFailed("GET /api/v1/auth/me returned a different account")
    return "test account signed in and read its profile"


def check_sample_accounts_rejected(config: SmokeConfig) -> str:
    if config.allow_sample_accounts:
        return "skipped (SMOKE_ALLOW_SAMPLE_ACCOUNTS is set: development only)"
    for email, password in SAMPLE_ACCOUNTS:
        reply = reach(
            config,
            "POST",
            "/api/v1/auth/login",
            form={"username": email, "password": password},
        )
        if reply.status == 200:
            raise CheckFailed(
                f"the development sample account {email} can sign in with "
                "its documented password. The deployment is not running with "
                "ENVIRONMENT=staging or production."
            )
        if reply.status != 401:
            raise CheckFailed(
                f"login as the sample account {email} returned HTTP "
                f"{reply.status}, expected 401"
            )
    return "development sample accounts are rejected"


CHECKS = (
    ("startup", check_startup),
    ("health", check_health),
    ("mode", check_mode),
    ("commit", check_commit),
    ("auth wall", check_auth_wall),
    ("browser", check_browser_access),
    ("sign-in", check_sign_in),
    ("samples", check_sample_accounts_rejected),
)


def run(config: SmokeConfig, out=sys.stdout, err=sys.stderr) -> int:
    print(f"Smoke check: {config.base_url}", file=out)
    for name, check in CHECKS:
        try:
            detail = check(config)
        except CheckFailed as failure:
            print(f"  [FAIL] {name}: {failure}", file=out)
            print(
                f"SMOKE CHECK FAILED at '{name}': {failure}\n"
                "Do not release until this is fixed and the check passes.",
                file=err,
            )
            if os.environ.get("GITHUB_ACTIONS") == "true":
                # Shows the failure on the workflow run and pull request page.
                print(f"::error title=Smoke check failed ({name})::{failure}", file=out)
            return EXIT_CHECK_FAILED
        print(f"  [ ok ] {name}: {detail}", file=out)
    print("SMOKE CHECK PASSED", file=out)
    return EXIT_OK


def main(env: dict[str, str] | None = None) -> int:
    try:
        config = SmokeConfig.from_env(dict(os.environ if env is None else env))
    except NotConfigured as problem:
        print(f"SMOKE CHECK NOT RUN: {problem}", file=sys.stderr)
        return EXIT_NOT_CONFIGURED
    return run(config)


if __name__ == "__main__":
    sys.exit(main())
