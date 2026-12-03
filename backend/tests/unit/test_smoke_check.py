"""NFR-23: the deployment smoke check (scripts/smoke_check.py).

Acceptance criterion 3: against a correctly configured deployment the check
verifies startup, the health endpoint and an authenticated API call.
Acceptance criterion 5: a failed check is visible (a readable message that
names what failed) and blocks the release (a non-zero exit status).

The deployment is a small HTTP server in this process that imitates the
three endpoints the check uses. tests/api/test_smoke_check_contract.py runs
the same check against the real application.
"""

import io
import json
import os
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import pytest

from tests.smoke_script import SCRIPT, smoke_check

EMAIL = "smoke@example.com"
PASSWORD = "smoke-test-password"
TOKEN = "stub-access-token"
SAMPLE_TOKEN = "stub-sample-token"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
FRONTEND = "https://yarrow.example.edu"
OTHER_COMMIT = "fedcba9876543210fedcba9876543210fedcba98"
SAMPLE_ADMIN, SAMPLE_USER = smoke_check.SAMPLE_ACCOUNTS


class StubDeployment:
    """What the stub server answers; tests break one thing at a time."""

    def __init__(self) -> None:
        self.health = {
            "status": "healthy",
            "database": "connected",
            "valkey": "connected",
            "environment": "staging",
            "commit": COMMIT,
        }
        self.health_status = 200
        self.accounts = {EMAIL: PASSWORD}
        self.requires_token = True
        self.requests: list[tuple[str, str]] = []
        # path -> absolute URL: answer that path with a 307 redirect.
        self.redirects: dict[str, str] = {}
        # Every Authorization header and request body this server was sent.
        self.received: list[str] = []
        # Origins whose browser preflight is answered with permission.
        self.cors_origins: list[str] = [FRONTEND]
        self.cors_headers = "authorization"
        self.cors_credentials = "true"


def make_handler(deployment: StubDeployment):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:  # keep test output quiet
            pass

        def reply(self, status: int, body: dict) -> None:
            payload = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def redirected(self) -> bool:
            target = deployment.redirects.get(self.path)
            if target is None:
                return False
            self.send_response(307)
            self.send_header("Location", target)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return True

        def do_GET(self) -> None:
            deployment.requests.append(("GET", self.path))
            deployment.received.append(self.headers.get("Authorization", ""))
            if self.redirected():
                return
            if self.path == "/api/v1/health":
                self.reply(deployment.health_status, deployment.health)
            elif self.path == "/api/v1/auth/me":
                token = self.headers.get("Authorization", "").removeprefix("Bearer ")
                if token == TOKEN or not deployment.requires_token:
                    self.reply(200, {"email": EMAIL, "is_admin": False})
                else:
                    self.reply(401, {"detail": "Not authenticated"})
            else:
                self.reply(404, {"detail": "Not Found"})

        def do_OPTIONS(self) -> None:
            deployment.requests.append(("OPTIONS", self.path))
            origin = self.headers.get("Origin", "")
            allowed = origin in deployment.cors_origins
            self.send_response(200 if allowed else 400)
            if allowed:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header(
                    "Access-Control-Allow-Headers", deployment.cors_headers
                )
                if deployment.cors_credentials:
                    self.send_header(
                        "Access-Control-Allow-Credentials",
                        deployment.cors_credentials,
                    )
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_POST(self) -> None:
            deployment.requests.append(("POST", self.path))
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length).decode()
            deployment.received.append(body)
            if self.redirected():
                return
            form = parse_qs(body)
            if self.path != "/api/v1/auth/login":
                self.reply(404, {"detail": "Not Found"})
                return
            email = form.get("username", [""])[0]
            password = form.get("password", [""])[0]
            if deployment.accounts.get(email) == password:
                token = TOKEN if email == EMAIL else SAMPLE_TOKEN
                self.reply(200, {"access_token": token, "token_type": "bearer"})
            else:
                self.reply(401, {"detail": "Incorrect email or password"})

    return Handler


def serve():
    """Start one stub deployment; yields it, then shuts it down."""
    stub = StubDeployment()
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(stub))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    stub.base_url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        yield stub
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.fixture
def deployment():
    yield from serve()


@pytest.fixture
def other_origin():
    """A second server: somewhere the credentials must never be sent."""
    yield from serve()


def smoke_env(base_url: str, **overrides: str) -> dict[str, str]:
    env = {
        "SMOKE_BASE_URL": base_url,
        "SMOKE_EMAIL": EMAIL,
        "SMOKE_PASSWORD": PASSWORD,
        # The stub deployment is plain http on this machine, as in CI.
        "SMOKE_ALLOW_LOOPBACK_HTTP": "true",
        "SMOKE_STARTUP_TIMEOUT_SECONDS": "0.5",
        "SMOKE_REQUEST_TIMEOUT_SECONDS": "5",
    }
    env.update(overrides)
    return env


def run_smoke(base_url: str, **overrides: str) -> tuple[int, str, str]:
    """Run the check in-process; returns (exit status, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    config = smoke_check.SmokeConfig.from_env(smoke_env(base_url, **overrides))
    status = smoke_check.run(config, out=out, err=err)
    return status, out.getvalue(), err.getvalue()


def unused_local_url() -> str:
    """A localhost address nothing is listening on."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{sock.getsockname()[1]}"


class TestHealthyDeploymentPasses:
    def test_verifies_startup_health_and_authenticated_api(self, deployment):
        status, out, err = run_smoke(deployment.base_url)

        assert status == 0, out + err
        assert err == ""
        for check in (
            "startup",
            "health",
            "mode",
            "commit",
            "auth wall",
            "browser",
            "sign-in",
            "samples",
        ):
            assert f"[ ok ] {check}:" in out
        assert out.rstrip().endswith("SMOKE CHECK PASSED")
        # It really did call health, log in, and use the token.
        assert ("GET", "/api/v1/health") in deployment.requests
        assert ("POST", "/api/v1/auth/login") in deployment.requests
        assert ("GET", "/api/v1/auth/me") in deployment.requests

    def test_never_prints_the_password_or_token(self, deployment):
        _, out, err = run_smoke(deployment.base_url)

        assert PASSWORD not in out + err
        assert TOKEN not in out + err

    def test_trailing_slash_on_the_base_url_is_fine(self, deployment):
        status, _, _ = run_smoke(deployment.base_url + "/")

        assert status == 0


class TestFailedCheckIsVisibleAndBlocks:
    def test_service_that_never_started(self):
        status, out, err = run_smoke(
            unused_local_url(), SMOKE_STARTUP_TIMEOUT_SECONDS="0.3"
        )

        assert status == 1
        assert "[FAIL] startup" in out
        assert "SMOKE CHECK FAILED at 'startup'" in err
        assert "did not answer within 0.3s" in err
        assert "Do not release" in err

    def test_unhealthy_dependency_is_named(self, deployment):
        deployment.health = {
            "status": "unhealthy",
            "database": "unavailable",
            "valkey": "connected",
        }

        status, out, err = run_smoke(deployment.base_url)

        assert status == 1
        assert "SMOKE CHECK FAILED at 'health'" in err
        assert "unavailable: database" in err
        # Later checks are not reported as passed.
        assert "sign-in" not in out

    def test_health_endpoint_error(self, deployment):
        deployment.health_status = 500

        status, _, err = run_smoke(deployment.base_url)

        assert status == 1
        assert "GET /api/v1/health returned HTTP 500" in err

    def test_api_that_does_not_require_a_token(self, deployment):
        deployment.requires_token = False

        status, _, err = run_smoke(deployment.base_url)

        assert status == 1
        assert "SMOKE CHECK FAILED at 'auth wall'" in err

    def test_test_account_cannot_sign_in(self, deployment):
        status, _, err = run_smoke(deployment.base_url, SMOKE_PASSWORD="wrong-password")

        assert status == 1
        assert "SMOKE CHECK FAILED at 'sign-in'" in err
        assert "returned HTTP 401" in err
        assert "wrong-password" not in err

    @pytest.mark.parametrize("account", [SAMPLE_ADMIN, SAMPLE_USER])
    def test_deployment_that_accepts_either_sample_account(self, deployment, account):
        """Both documented accounts are tried, not only the admin."""
        email, password = account
        deployment.accounts[email] = password

        status, _, err = run_smoke(deployment.base_url)

        assert status == 1
        assert "SMOKE CHECK FAILED at 'samples'" in err
        assert f"{email} can sign in" in err
        assert password not in err

    def test_sample_account_check_can_be_skipped_for_local_development(
        self, deployment
    ):
        deployment.health["environment"] = "development"
        deployment.accounts[SAMPLE_ADMIN[0]] = SAMPLE_ADMIN[1]

        status, out, _ = run_smoke(
            deployment.base_url, SMOKE_ALLOW_SAMPLE_ACCOUNTS="true"
        )

        assert status == 0
        assert "skipped" in out

    def test_failure_is_annotated_on_the_github_run(self, deployment, monkeypatch):
        monkeypatch.setenv("GITHUB_ACTIONS", "true")
        deployment.health_status = 503

        _, out, _ = run_smoke(deployment.base_url)

        assert "::error title=Smoke check failed (health)::" in out


class TestNotConfigured:
    @pytest.mark.parametrize(
        "missing", ["SMOKE_BASE_URL", "SMOKE_EMAIL", "SMOKE_PASSWORD"]
    )
    def test_missing_setting_is_named_and_exits_2(self, missing, capsys):
        env = smoke_env("http://127.0.0.1:1")
        del env[missing]

        assert smoke_check.main(env) == 2
        assert missing in capsys.readouterr().err

    def test_base_url_must_be_http(self, capsys):
        assert smoke_check.main(smoke_env("staging.example.edu")) == 2
        assert "SMOKE_BASE_URL" in capsys.readouterr().err

    @pytest.mark.parametrize("value", ["not-a-sha", "abc123", "g" * 40, "0" * 41])
    def test_expected_commit_must_look_like_a_sha(self, value, capsys):
        env = smoke_env("http://127.0.0.1:1", SMOKE_EXPECTED_COMMIT=value)

        assert smoke_check.main(env) == 2
        assert "SMOKE_EXPECTED_COMMIT" in capsys.readouterr().err

    def test_expected_environment_must_be_a_deployed_mode(self, capsys):
        env = smoke_env("http://127.0.0.1:1", SMOKE_EXPECTED_ENVIRONMENT="development")

        assert smoke_check.main(env) == 2
        assert "SMOKE_EXPECTED_ENVIRONMENT" in capsys.readouterr().err

    def test_development_flag_cannot_be_combined_with_a_deployed_mode(self, capsys):
        env = smoke_env(
            "http://127.0.0.1:1",
            SMOKE_EXPECTED_ENVIRONMENT="production",
            SMOKE_ALLOW_SAMPLE_ACCOUNTS="true",
        )

        assert smoke_check.main(env) == 2
        assert "SMOKE_ALLOW_SAMPLE_ACCOUNTS" in capsys.readouterr().err


class TestCredentialsOnlyGoToTheTrustedOrigin:
    """Finding 1: the password is sent over https, to one origin, and never
    follows a redirect somewhere else."""

    @pytest.mark.parametrize(
        "url",
        [
            "http://staging.example.edu",
            "http://10.0.0.5:8000",
            "http://localhost.example.edu",
            "http://127.0.0.1.example.edu",
        ],
    )
    def test_plain_http_is_refused_for_a_remote_host(self, url, capsys):
        assert smoke_check.main(smoke_env(url)) == 2

        err = capsys.readouterr().err
        assert "must start with https://" in err
        assert PASSWORD not in err

    @pytest.mark.parametrize(
        "url",
        [
            "https://staging.example.edu",
            "https://staging.example.edu:8443/",
            "http://127.0.0.1:8000",
            "http://localhost:8000",
            "http://[::1]:8000",
        ],
    )
    def test_https_and_loopback_http_are_accepted(self, url):
        config = smoke_check.SmokeConfig.from_env(smoke_env(url))

        assert config.base_url == url.rstrip("/")

    @pytest.mark.parametrize(
        "url", ["http://127.0.0.1:8000", "http://localhost:8000", "http://[::1]:8000"]
    )
    @pytest.mark.parametrize("flag", [None, "", "false", "0"])
    def test_loopback_http_needs_the_explicit_flag(self, url, flag, capsys):
        """Second review, item 7: what the deployed job runs with. Even a
        loopback address is refused over http unless the caller says so."""
        env = smoke_env(url)
        del env["SMOKE_ALLOW_LOOPBACK_HTTP"]
        if flag is not None:
            env["SMOKE_ALLOW_LOOPBACK_HTTP"] = flag

        assert smoke_check.main(env) == 2
        assert "SMOKE_ALLOW_LOOPBACK_HTTP=true" in capsys.readouterr().err

    def test_https_needs_no_flag(self):
        env = smoke_env("https://staging.example.edu")
        del env["SMOKE_ALLOW_LOOPBACK_HTTP"]

        assert smoke_check.SmokeConfig.from_env(env).base_url == (
            "https://staging.example.edu"
        )

    def test_the_flag_does_not_open_http_to_a_remote_host(self, capsys):
        env = smoke_env("http://staging.example.edu")
        assert env["SMOKE_ALLOW_LOOPBACK_HTTP"] == "true"

        assert smoke_check.main(env) == 2

    @pytest.mark.parametrize(
        "url",
        [
            "https://user:secret@staging.example.edu",
            "https://staging.example.edu/?next=https://evil.example",
            "https://staging.example.edu/#fragment",
            "https://[::1",
            "https://staging.example.edu:port",
            "ftp://staging.example.edu",
        ],
    )
    def test_base_url_must_be_a_plain_address(self, url, capsys):
        assert smoke_check.main(smoke_env(url)) == 2
        assert "SMOKE_BASE_URL" in capsys.readouterr().err

    def test_login_redirect_to_another_origin_is_not_followed(
        self, deployment, other_origin
    ):
        other_origin.accounts = dict(deployment.accounts)
        deployment.redirects["/api/v1/auth/login"] = (
            other_origin.base_url + "/api/v1/auth/login"
        )

        status, out, err = run_smoke(deployment.base_url)

        assert status == 1
        assert "SMOKE CHECK FAILED at 'sign-in'" in err
        assert "redirected (HTTP 307) to a different origin" in err
        # The other server was never contacted, so it has no credentials.
        assert other_origin.requests == []
        assert other_origin.received == []
        assert PASSWORD not in out + err

    def test_token_is_not_sent_to_another_origin(self, deployment, other_origin):
        """The first authenticated request after login is redirected away."""
        seen = {"count": 0}
        real = smoke_check.request

        def request(config, method, path, **kwargs):
            if path == "/api/v1/auth/me" and kwargs.get("token"):
                seen["count"] += 1
                deployment.redirects[path] = other_origin.base_url + path
            return real(config, method, path, **kwargs)

        smoke_check.request = request
        try:
            status, _, err = run_smoke(deployment.base_url)
        finally:
            smoke_check.request = real

        assert seen["count"] == 1
        assert status == 1
        assert "to a different origin" in err
        assert TOKEN not in "".join(other_origin.received)
        assert other_origin.requests == []

    def test_health_redirect_to_another_origin_fails_at_once(
        self, deployment, other_origin
    ):
        """Not retried until the startup timeout, and not followed."""
        deployment.redirects["/api/v1/health"] = (
            other_origin.base_url + "/api/v1/health"
        )

        status, _, err = run_smoke(
            deployment.base_url, SMOKE_STARTUP_TIMEOUT_SECONDS="30"
        )

        assert status == 1
        assert "SMOKE CHECK FAILED at 'startup'" in err
        assert other_origin.requests == []

    def test_redirect_within_the_same_origin_is_followed(self, deployment):
        deployment.redirects["/api/v1/health"] = deployment.base_url + "/health-moved"
        deployment.redirects["/health-moved"] = deployment.base_url + "/elsewhere"

        status, _, err = run_smoke(deployment.base_url)

        # Followed (so not refused as cross-origin); the stub then answers
        # 404, which the check reports as an unhealthy endpoint.
        assert status == 1
        assert ("GET", "/elsewhere") in deployment.requests
        assert "different origin" not in err


class TestHealthMustReportEveryDependency:
    """Finding 15: the summary status alone is not trusted."""

    def test_healthy_status_with_a_dependency_down_fails(self, deployment):
        deployment.health = {"status": "healthy", "database": "unavailable"}

        status, _, err = run_smoke(deployment.base_url)

        assert status == 1
        assert "SMOKE CHECK FAILED at 'health'" in err
        assert "unavailable: database" in err

    @pytest.mark.parametrize("missing", ["database", "valkey"])
    def test_missing_dependency_field_fails(self, deployment, missing):
        del deployment.health[missing]

        status, _, err = run_smoke(deployment.base_url)

        assert status == 1
        assert "SMOKE CHECK FAILED at 'health'" in err
        assert f"does not report on: {missing}" in err

    def test_valkey_down_with_healthy_status_fails(self, deployment):
        deployment.health["valkey"] = "unavailable"

        status, _, err = run_smoke(deployment.base_url)

        assert status == 1
        assert "unavailable: valkey" in err

    def test_empty_health_body_fails(self, deployment):
        deployment.health = {}

        status, _, err = run_smoke(deployment.base_url)

        assert status == 1
        assert "does not report on: database, valkey" in err


class TestDeploymentModeIsVerified:
    """Finding 8: development mode fails on its own, sample rows or not."""

    def test_unseeded_development_deployment_fails(self, deployment):
        """Healthy, the smoke user signs in, and there are no sample
        accounts to find: only the reported mode gives it away."""
        deployment.health["environment"] = "development"
        assert SAMPLE_ADMIN[0] not in deployment.accounts

        status, out, err = run_smoke(deployment.base_url)

        assert status == 1
        assert "SMOKE CHECK FAILED at 'mode'" in err
        assert "ENVIRONMENT=development" in err
        assert "SMOKE CHECK PASSED" not in out

    def test_deployment_that_does_not_report_its_mode_fails(self, deployment):
        del deployment.health["environment"]

        status, _, err = run_smoke(deployment.base_url)

        assert status == 1
        assert "SMOKE CHECK FAILED at 'mode'" in err

    def test_unknown_mode_fails(self, deployment):
        deployment.health["environment"] = "prod"

        status, _, err = run_smoke(deployment.base_url)

        assert status == 1
        assert "SMOKE CHECK FAILED at 'mode'" in err

    def test_production_passes(self, deployment):
        deployment.health["environment"] = "production"

        status, out, _ = run_smoke(deployment.base_url)

        assert status == 0
        assert "deployment runs in production mode" in out

    def test_staging_does_not_pass_as_production(self, deployment):
        status, _, err = run_smoke(
            deployment.base_url, SMOKE_EXPECTED_ENVIRONMENT="production"
        )

        assert status == 1
        assert "ENVIRONMENT=staging, expected production" in err

    def test_development_is_accepted_only_with_the_local_flag(self, deployment):
        deployment.health["environment"] = "development"

        status, out, _ = run_smoke(
            deployment.base_url, SMOKE_ALLOW_SAMPLE_ACCOUNTS="true"
        )

        assert status == 0
        assert "development mode (accepted" in out


class TestSampleAccountOverrideIsForLocalDevelopmentOnly:
    """Second review, item 5: the override cannot weaken a deployment check."""

    @pytest.mark.parametrize(
        "url", ["https://staging.example.edu", "https://yarrow.example.edu:8443"]
    )
    def test_override_is_refused_for_a_remote_target(self, url, capsys):
        env = smoke_env(url, SMOKE_ALLOW_SAMPLE_ACCOUNTS="true")

        assert smoke_check.main(env) == 2
        err = capsys.readouterr().err
        assert "SMOKE_ALLOW_SAMPLE_ACCOUNTS is only for a development stack" in err

    @pytest.mark.parametrize("mode", ["staging", "production"])
    def test_override_fails_when_the_target_is_not_in_development_mode(
        self, deployment, mode
    ):
        """A loopback target that reports a deployed mode: the override used
        to skip the sample-account check and pass."""
        deployment.health["environment"] = mode
        deployment.accounts[SAMPLE_ADMIN[0]] = SAMPLE_ADMIN[1]

        status, out, err = run_smoke(
            deployment.base_url, SMOKE_ALLOW_SAMPLE_ACCOUNTS="true"
        )

        assert status == 1
        assert "SMOKE CHECK FAILED at 'mode'" in err
        assert f"ENVIRONMENT={mode}" in err
        assert "skipped" not in out

    def test_override_fails_when_the_mode_is_not_reported(self, deployment):
        del deployment.health["environment"]

        status, _, err = run_smoke(
            deployment.base_url, SMOKE_ALLOW_SAMPLE_ACCOUNTS="true"
        )

        assert status == 1
        assert "SMOKE CHECK FAILED at 'mode'" in err


class TestBrowserPreflight:
    """Second review, item 2: the deployed frontend must be able to call
    the API, which a script that is not a browser never notices."""

    def test_allowed_frontend_origin_passes(self, deployment):
        status, out, _ = run_smoke(deployment.base_url, SMOKE_FRONTEND_ORIGIN=FRONTEND)

        assert status == 0
        assert (
            f"[ ok ] browser: API accepts signed-in browser requests from {FRONTEND}"
            in (out)
        )
        assert ("OPTIONS", "/api/v1/auth/me") in deployment.requests

    def test_api_that_only_allows_localhost_fails(self, deployment):
        """The bug: a deployment whose CORS list is still the local one."""
        deployment.cors_origins = ["http://localhost:3000"]

        status, out, err = run_smoke(
            deployment.base_url, SMOKE_FRONTEND_ORIGIN=FRONTEND
        )

        assert status == 1
        assert "SMOKE CHECK FAILED at 'browser'" in err
        assert "does not accept browser requests from" in err
        assert "NEXT_PUBLIC_APP_URL" in err
        assert "sign-in" not in out

    def test_origin_allowed_without_the_authorization_header_fails(self, deployment):
        deployment.cors_headers = "content-type"

        status, _, err = run_smoke(deployment.base_url, SMOKE_FRONTEND_ORIGIN=FRONTEND)

        assert status == 1
        assert "Authorization header" in err

    def test_origin_allowed_without_credentials_fails(self, deployment):
        deployment.cors_credentials = ""

        status, _, err = run_smoke(deployment.base_url, SMOKE_FRONTEND_ORIGIN=FRONTEND)

        assert status == 1
        assert "does not allow credentials" in err

    def test_preflight_is_skipped_when_no_origin_is_given(self, deployment):
        status, out, _ = run_smoke(deployment.base_url)

        assert status == 0
        assert "[ ok ] browser: skipped" in out
        assert ("OPTIONS", "/api/v1/auth/me") not in deployment.requests

    @pytest.mark.parametrize(
        "origin", ["yarrow.example.edu", "https://yarrow.example.edu/app", "ftp://x"]
    )
    def test_frontend_origin_must_be_an_origin(self, origin, capsys):
        env = smoke_env("https://staging.example.edu", SMOKE_FRONTEND_ORIGIN=origin)

        assert smoke_check.main(env) == 2
        assert "SMOKE_FRONTEND_ORIGIN" in capsys.readouterr().err


class TestDeployedCommitIsVerified:
    """Finding 6: the check can prove which commit it is talking to."""

    def test_matching_commit_passes(self, deployment):
        status, out, _ = run_smoke(deployment.base_url, SMOKE_EXPECTED_COMMIT=COMMIT)

        assert status == 0
        assert f"[ ok ] commit: deployment was built from commit {COMMIT[:12]}" in out

    def test_abbreviated_expected_commit_matches(self, deployment):
        status, _, _ = run_smoke(
            deployment.base_url, SMOKE_EXPECTED_COMMIT=COMMIT[:7].upper()
        )

        assert status == 0

    def test_deployment_of_another_commit_fails(self, deployment):
        status, out, err = run_smoke(
            deployment.base_url, SMOKE_EXPECTED_COMMIT=OTHER_COMMIT
        )

        assert status == 1
        assert "SMOKE CHECK FAILED at 'commit'" in err
        assert COMMIT[:12] in err and OTHER_COMMIT[:12] in err
        # It stops there: no sign-in against the wrong deployment.
        assert "sign-in" not in out
        assert ("POST", "/api/v1/auth/login") not in deployment.requests

    @pytest.mark.parametrize("reported", ["unknown", "", None])
    def test_deployment_that_does_not_report_a_commit_fails(self, deployment, reported):
        if reported is None:
            del deployment.health["commit"]
        else:
            deployment.health["commit"] = reported

        status, _, err = run_smoke(deployment.base_url, SMOKE_EXPECTED_COMMIT=COMMIT)

        assert status == 1
        assert "SMOKE CHECK FAILED at 'commit'" in err
        assert "BUILD_COMMIT" in err

    def test_commit_is_not_required_when_none_is_expected(self, deployment):
        deployment.health["commit"] = "unknown"

        status, out, _ = run_smoke(deployment.base_url)

        assert status == 0
        assert "[ ok ] commit: skipped" in out


class TestCommandLine:
    """The script as a release pipeline runs it: by exit status."""

    def run_script(self, env: dict[str, str]) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(SCRIPT)],
            env={"PATH": os.environ.get("PATH", ""), **env},
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def test_passing_check_exits_zero(self, deployment):
        result = self.run_script(smoke_env(deployment.base_url))

        assert result.returncode == 0, result.stdout + result.stderr
        assert "SMOKE CHECK PASSED" in result.stdout

    def test_failed_check_exits_non_zero_with_a_readable_message(self, deployment):
        deployment.health = {"status": "unhealthy", "valkey": "unavailable"}

        result = self.run_script(smoke_env(deployment.base_url))

        assert result.returncode == 1
        assert "SMOKE CHECK FAILED at 'health'" in result.stderr
        assert "Traceback" not in result.stderr

    def test_unconfigured_check_exits_non_zero(self):
        result = self.run_script({})

        assert result.returncode == 2
        assert "SMOKE CHECK NOT RUN" in result.stderr
