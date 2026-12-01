"""Optional PostgreSQL Django settings for isolated Core integration tests.

Reads connection settings strictly from environment variables (no hardcoded
credentials). Supports either:

1. ``DATABASE_URL`` (e.g. ``postgresql://user:pass@host:5432/dbname?sslmode=require``)
2. Individual variables:
   - Required: ``PGDATABASE`` (or ``POSTGRES_DB``) and ``PGUSER`` (or ``POSTGRES_USER``)
   - Optional: ``PGPASSWORD`` / ``POSTGRES_PASSWORD`` (default ``""``),
     ``PGHOST`` / ``POSTGRES_HOST`` (default ``"localhost"``),
     ``PGPORT`` / ``POSTGRES_PORT`` (default ``"5432"``),
     ``PGSSLMODE`` (optional SSL mode passed to psycopg).

Optional ``PG_TEST_DATABASE`` overrides ``DATABASES["default"]["TEST"]["NAME"]``
for hosted environments where ``CREATEDB`` is restricted.
"""

import os
from urllib.parse import parse_qs, unquote, urlparse

from django.core.exceptions import ImproperlyConfigured

from tests.settings import *  # noqa: F401, F403


def _env(primary: str, fallback: str, default: str | None = None) -> str:
    value = os.environ.get(primary) or os.environ.get(fallback)
    if value:
        return value
    if default is not None:
        return default
    raise ImproperlyConfigured(
        f"PostgreSQL test settings require {primary} (or {fallback}) or DATABASE_URL to be set."
    )


def _build_postgres_db_config() -> dict:
    database_url = os.environ.get("DATABASE_URL")
    options: dict[str, str] = {}

    if database_url:
        parsed = urlparse(database_url)
        if parsed.scheme not in ("postgres", "postgresql"):
            raise ImproperlyConfigured(
                f"Unsupported DATABASE_URL scheme {parsed.scheme!r}; expected postgres/postgresql."
            )
        name = unquote(parsed.path.lstrip("/"))
        user = unquote(parsed.username or "")
        password = unquote(parsed.password or "")
        host = parsed.hostname or "localhost"
        port = str(parsed.port or 5432)
        query = parse_qs(parsed.query)
        if "sslmode" in query and query["sslmode"]:
            options["sslmode"] = query["sslmode"][0]
        if not name or not user:
            raise ImproperlyConfigured(
                "DATABASE_URL must include both a database name and username."
            )
    else:
        name = _env("PGDATABASE", "POSTGRES_DB")
        user = _env("PGUSER", "POSTGRES_USER")
        password = os.environ.get("PGPASSWORD") or os.environ.get("POSTGRES_PASSWORD") or ""
        host = _env("PGHOST", "POSTGRES_HOST", "localhost")
        port = _env("PGPORT", "POSTGRES_PORT", "5432")

    if os.environ.get("PGSSLMODE"):
        options["sslmode"] = os.environ["PGSSLMODE"]

    config: dict = {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": name,
        "USER": user,
        "PASSWORD": password,
        "HOST": host,
        "PORT": port,
    }
    if options:
        config["OPTIONS"] = options
    if os.environ.get("PG_TEST_DATABASE"):
        config["TEST"] = {"NAME": os.environ["PG_TEST_DATABASE"]}
    return config


DATABASES = {
    "default": _build_postgres_db_config(),
}
