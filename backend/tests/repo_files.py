"""Repository files outside ``backend/`` that some tests read.

A few NFR-23 tests check files that live at the repository root: the smoke
check script, the GitHub workflows, docker-compose.yml, the deployment
guide. In a checkout they are always there. Inside the compose backend
container they are not: only ``backend/`` and ``packages/`` are mounted, so
``docker compose exec backend pytest`` cannot see them. Those tests are
skipped there, with the reason, instead of failing collection.

YARROW_TEST_REPO_ROOT points the lookup somewhere else. It exists so that a
test can reproduce the container's situation; nothing else sets it.
"""

import os
from pathlib import Path

import pytest

REPO_DIR = Path(
    os.environ.get("YARROW_TEST_REPO_ROOT") or Path(__file__).resolve().parents[2]
)


def _reason(path: Path) -> str:
    return (
        f"{path.relative_to(REPO_DIR)} is not available here (only backend/ "
        "and packages/ are mounted in the compose backend container); run "
        "this test from a checkout of the repository"
    )


def repo_file(*parts: str) -> Path:
    """Path of a repository file; skips the calling test if it is absent."""
    path = REPO_DIR.joinpath(*parts)
    if not path.is_file():
        pytest.skip(_reason(path))
    return path


def repo_file_or_skip_module(*parts: str) -> Path:
    """As ``repo_file``, for use at import time: skips the whole module."""
    path = REPO_DIR.joinpath(*parts)
    if not path.is_file():
        pytest.skip(_reason(path), allow_module_level=True)
    return path
