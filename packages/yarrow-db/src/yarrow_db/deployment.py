"""Production configuration checks (NFR-23), shared by the backend and worker.

Every setting in this project has a default that makes ``docker compose up``
work with no setup. Those defaults are public: they are in this repository.
A staging or production deployment that silently falls back to one of them
is signing tokens with a published key, or talking to its database with a
published password.

So outside development, each service checks its critical settings once at
startup and refuses to start if any is missing, empty, or still a known
default. Every problem is reported in a single error. The error names
settings and says what is wrong with them; it never includes a value.
"""

import ipaddress
import re
import socket
from collections.abc import Iterable
from dataclasses import dataclass

DEVELOPMENT = "development"
PRODUCTION = "production"
# The environments that real people reach. Both get the same checks, so that
# staging catches a bad configuration before production does.
DEPLOYED_ENVIRONMENTS = frozenset({"staging", "production"})

# Defaults published in this repository (.env.example, docker-compose.yml and
# the settings classes). None of them may be used outside development.
DEFAULT_SECRET_KEY = "supersecretkey_please_change_in_production"
DEFAULT_POSTGRES_PASSWORD = "yarrow_password"
DEFAULT_S3_KEY = "rustfsadmin"
# Shortest signing key accepted: 32 characters, the size of an HS256 key.
MIN_SECRET_KEY_LENGTH = 32


class ConfigurationError(RuntimeError):
    """The deployment's settings are unsafe or incomplete; do not start."""


@dataclass(frozen=True)
class Problem:
    """One offending setting. ``reason`` describes it without its value."""

    setting: str
    reason: str


def is_deployed(environment: str) -> bool:
    """True for staging and production, where the checks are enforced."""
    return environment in DEPLOYED_ENVIRONMENTS


def is_blank(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def normalize_hostname(host: str | None) -> str:
    """A hostname in the one form the checks compare: no surrounding space,
    lower case, no trailing root dot, no IPv6 brackets. "MAILPIT", "mailpit."
    and " mailpit " are all the host that "mailpit" names."""
    return (host or "").strip().lower().rstrip(".").strip("[]")


def is_loopback_host(host: str | None) -> bool:
    """True when ``host`` can only mean the machine that resolves it:
    localhost in any spelling, a *.localhost name, or a loopback or
    unspecified IP address (127.0.0.0/8, ::1, 0.0.0.0, ::)."""
    name = normalize_hostname(host)
    if name == "localhost" or name.endswith(".localhost"):
        return True
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        address = _legacy_ipv4(name)
        if address is None:
            return False
    if getattr(address, "ipv4_mapped", None) is not None:
        address = address.ipv4_mapped
    return address.is_loopback or address.is_unspecified


_NUMERIC_HOST = re.compile(r"[0-9a-fx.]+")


def _legacy_ipv4(name: str) -> ipaddress.IPv4Address | None:
    """The address a browser reaches for a shorthand numeric host.

    "127.1", "2130706433" and "0x7f.0.0.1" are not valid dotted quads, so
    ``ipaddress`` rejects them, but browsers and the C library read all three
    as 127.0.0.1.
    """
    if not _NUMERIC_HOST.fullmatch(name):
        return None
    try:
        return ipaddress.IPv4Address(socket.inet_aton(name))
    except OSError:
        return None


def secret_problems(
    setting: str,
    value: str | None,
    *,
    known_defaults: Iterable[str] = (),
    min_length: int = 0,
) -> list[Problem]:
    """Problems with one required secret: missing, a known default, too short."""
    if is_blank(value):
        return [Problem(setting, "is missing or empty")]
    if value in known_defaults:
        return [Problem(setting, "is still set to a known development default")]
    if len(value) < min_length:
        return [Problem(setting, f"must be at least {min_length} characters long")]
    return []


def database_problems(db) -> list[Problem]:
    """Checks for a ``DatabaseSettings`` (or anything with the same fields)."""
    problems = []
    for name in ("POSTGRES_HOST", "POSTGRES_DB", "POSTGRES_USER"):
        if is_blank(getattr(db, name)):
            problems.append(Problem(name, "is missing or empty"))
    problems += secret_problems(
        "POSTGRES_PASSWORD",
        db.POSTGRES_PASSWORD,
        known_defaults=(DEFAULT_POSTGRES_PASSWORD,),
    )
    return problems


def storage_problems(storage) -> list[Problem]:
    """Checks for a ``StorageSettings`` (or anything with the same fields).

    Takes the object rather than importing yarrow_storage, so that this
    package does not depend on it.

    The key pair is required whenever S3_ENDPOINT names a server, because
    that server (rustfs, MinIO) authenticates with it. With S3_ENDPOINT
    unset the store is AWS, where leaving both keys unset means "use the
    instance role" and is allowed. Local disk storage has no credentials.
    """
    if storage.USE_LOCAL_STORAGE:
        return []

    keys = {
        "S3_ACCESS_KEY": storage.S3_ACCESS_KEY,
        "S3_SECRET_KEY": storage.S3_SECRET_KEY,
    }
    uses_instance_role = is_blank(storage.S3_ENDPOINT) and all(
        is_blank(value) for value in keys.values()
    )
    if uses_instance_role:
        return []

    problems = []
    for name, value in keys.items():
        problems += secret_problems(name, value, known_defaults=(DEFAULT_S3_KEY,))
    return problems


def format_problems(service: str, environment: str, problems: list[Problem]) -> str:
    heading = (
        f"Configuration error: the {service} will not start with "
        f"ENVIRONMENT={environment} because {len(problems)} setting(s) are "
        "unsafe or missing:"
    )
    lines = [heading]
    lines += [f"  - {problem.setting} {problem.reason}" for problem in problems]
    lines.append(
        "Set them in the deployment's environment (see docs/deployment.md). "
        "Development defaults are accepted only with ENVIRONMENT=development."
    )
    return "\n".join(lines)


def enforce(service: str, environment: str, problems: list[Problem]) -> None:
    """Raise one ConfigurationError naming every problem, if deployed.

    In development the problems are ignored: the defaults are the point.
    """
    if is_deployed(environment) and problems:
        raise ConfigurationError(format_problems(service, environment, problems))
