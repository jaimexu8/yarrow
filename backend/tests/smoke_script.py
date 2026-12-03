"""Loads scripts/smoke_check.py for the tests.

The script lives outside the backend package (it must run with nothing
installed), so it is loaded by path. Importing it from here gives every
test file the same module object.

Where the script is not present (the compose backend container mounts only
backend/ and packages/), importing this module skips the importing test
module with a clear reason instead of failing collection.
"""

import importlib.util
import sys

from tests.repo_files import repo_file_or_skip_module

SCRIPT = repo_file_or_skip_module("scripts", "smoke_check.py")

_spec = importlib.util.spec_from_file_location("smoke_check", SCRIPT)
smoke_check = importlib.util.module_from_spec(_spec)
# Registered before executing: the script's dataclasses look their module up.
sys.modules["smoke_check"] = smoke_check
_spec.loader.exec_module(smoke_check)
