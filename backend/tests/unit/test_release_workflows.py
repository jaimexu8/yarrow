"""NFR-23: the release gate as it is checked into the repository.

Acceptance criterion 5: a failed deployment check is visible and blocks the
release. These tests pin the properties of the two workflow files that make
that true, so that a later edit cannot quietly undo them. The files are read
as text: the backend has no YAML parser among its dependencies.
"""

import re

from tests.repo_files import repo_file_or_skip_module

# Not present in the compose backend container: the module is skipped there.
SMOKE = repo_file_or_skip_module(".github", "workflows", "smoke-check.yml").read_text()
RELEASE = repo_file_or_skip_module(".github", "workflows", "release.yml").read_text()


def without_comments(text: str) -> str:
    return "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith("#")
    )


def job(text: str, name: str) -> str:
    """The body of one top-level job (two-space indented key)."""
    match = re.search(
        rf"^  {re.escape(name)}:\n(.*?)(?=^  \S|\Z)", text, re.MULTILINE | re.DOTALL
    )
    assert match, f"job {name!r} not found"
    return match.group(1)


def trigger(text: str, name: str) -> str:
    """The body of one trigger under ``on:``."""
    match = re.search(
        rf"^  {re.escape(name)}:\n(.*?)(?=^  \S|^\S|\Z)", text, re.MULTILINE | re.DOTALL
    )
    assert match, f"trigger {name!r} not found"
    return match.group(1)


class TestCredentialsStayWithTheirEnvironment:
    """Finding 1."""

    def test_no_url_can_be_typed_into_the_workflow(self):
        code = without_comments(SMOKE)

        assert "base_url" not in code
        assert "inputs.url" not in code

    def test_deployed_job_reads_the_url_from_its_own_environment(self):
        deployed = without_comments(job(SMOKE, "deployed"))

        assert "environment: ${{ inputs.target }}" in deployed
        assert "SMOKE_BASE_URL: ${{ vars.SMOKE_BASE_URL }}" in deployed
        assert "SMOKE_EMAIL: ${{ secrets.SMOKE_EMAIL }}" in deployed
        assert "SMOKE_PASSWORD: ${{ secrets.SMOKE_PASSWORD }}" in deployed
        # The only free-text input may not reach an address or a credential.
        for line in deployed.splitlines():
            if "inputs.expected_commit" in line:
                assert line.strip().startswith("SMOKE_EXPECTED_COMMIT:")

    def test_manual_target_is_a_fixed_choice(self):
        dispatch = trigger(SMOKE, "workflow_dispatch")

        assert "type: choice" in dispatch
        options = re.findall(r"^\s+- (\w+)$", dispatch, re.MULTILINE)
        assert options == ["build", "staging", "production"]

    def test_deployed_job_only_runs_for_a_named_environment(self):
        deployed = job(SMOKE, "deployed")

        assert (
            "if: ${{ inputs.target == 'staging' || inputs.target == 'production' }}"
            in deployed
        )

    def test_only_the_loopback_build_uses_plain_http(self):
        urls = re.findall(r"SMOKE_BASE_URL: (\S+)", without_comments(SMOKE))

        assert sorted(urls) == ["$" + "{{", "http://127.0.0.1:8000"]

    def test_loopback_http_is_switched_on_only_in_the_build_job(self):
        """Second review, item 7: the deployed job requires https."""
        build = without_comments(job(SMOKE, "build"))
        deployed = without_comments(job(SMOKE, "deployed"))

        assert 'SMOKE_ALLOW_LOOPBACK_HTTP: "true"' in build
        assert 'SMOKE_ALLOW_LOOPBACK_HTTP: "false"' in deployed
        assert "SMOKE_ALLOW_SAMPLE_ACCOUNTS" not in without_comments(SMOKE)
        assert "SMOKE_ALLOW" not in without_comments(RELEASE)

    def test_both_jobs_send_the_frontend_preflight(self):
        build = without_comments(job(SMOKE, "build"))
        deployed = without_comments(job(SMOKE, "deployed"))

        # The build job's frontend origin is the origin of its app URL.
        assert "NEXT_PUBLIC_APP_URL: https://yarrow.example.edu" in build
        assert "SMOKE_FRONTEND_ORIGIN: https://yarrow.example.edu" in build
        assert "SMOKE_FRONTEND_ORIGIN: ${{ vars.SMOKE_FRONTEND_ORIGIN }}" in deployed


class TestEveryPullRequestGetsAResult:
    """Finding 9."""

    def test_pull_request_trigger_has_no_path_filter(self):
        pull_request = trigger(SMOKE, "pull_request")

        assert "paths" not in pull_request
        assert "paths-ignore" not in without_comments(SMOKE)
        assert 'branches: ["main"]' in pull_request

    def test_build_job_runs_for_pushes_and_pull_requests(self):
        build = job(SMOKE, "build")

        assert "if: ${{ inputs.target == '' || inputs.target == 'build' }}" in build
        assert "name: Smoke check (this commit, staging mode)" in build


class TestReleaseDependsOnTheSmokeCheck:
    """Finding 6."""

    def test_build_job_verifies_the_commit_it_started(self):
        build = job(SMOKE, "build")

        assert "BUILD_COMMIT: ${{ github.sha }}" in build
        assert "SMOKE_EXPECTED_COMMIT: ${{ github.sha }}" in build
        assert "SMOKE_EXPECTED_ENVIRONMENT: staging" in build
        assert "python -m app.core.config_checks --expect staging" in build

    def test_deployed_job_always_expects_a_commit_and_a_mode(self):
        deployed = job(SMOKE, "deployed")

        assert (
            "SMOKE_EXPECTED_COMMIT: ${{ inputs.expected_commit || github.sha }}"
            in deployed
        )
        assert "SMOKE_EXPECTED_ENVIRONMENT: ${{ inputs.target }}" in deployed

    def test_smoke_workflow_can_be_called_by_the_release_gate(self):
        assert "target:" in trigger(SMOKE, "workflow_call")

    def test_release_gate_checks_staging_for_this_exact_commit(self):
        staging = job(RELEASE, "staging-smoke")

        assert "uses: ./.github/workflows/smoke-check.yml" in staging
        assert "target: staging" in staging
        assert "expected_commit: ${{ github.sha }}" in staging

    def test_promotion_cannot_start_without_a_passing_smoke_check(self):
        promote = without_comments(job(RELEASE, "promote"))

        assert "needs: staging-smoke" in promote
        assert "environment: production" in promote
        # Nothing lets it run after a failed or skipped dependency.
        assert "if:" not in promote
        assert "continue-on-error" not in without_comments(RELEASE)
        assert "continue-on-error" not in without_comments(SMOKE)

    def test_workflows_ask_for_no_more_than_read_access(self):
        for text in (SMOKE, RELEASE):
            assert "permissions:\n  contents: read\n" in text
