"""
querypilot.cursor — Keyset cursor encoding and decoding.

A cursor is a signed, opaque string that encodes:
  - ``values``:    dict mapping field_name -> serialised boundary value
  - ``direction``: ``"next"`` or ``"prev"``

Signing uses ``django.core.signing`` with a configurable salt and max-age,
giving the same tamper-resistance as the existing ``CursorPaginator``.

Value serialisation
-------------------
Not all Python types are natively JSON-serialisable.  The following types are
converted before signing and restored after decoding:

  ==============================  ======================  =================
  Python type                     Serialised as           Sentinel prefix
  ==============================  ======================  =================
  ``datetime.datetime`` (aware)   ISO 8601 string         ``"dt:"``
  ``datetime.date``               ISO 8601 string         ``"d:"``
  ``decimal.Decimal``             str                     ``"dec:"``
  ``uuid.UUID``                   str                     ``"uuid:"``
  int, float, str, bool, None     native (no conversion)  —
  ==============================  ======================  =================

Any value whose type is not in the table above is rejected at encode time.
Attempting to decode a payload with an unrecognised sentinel raises
``BadCursorValue``.

Limitations
-----------
``datetime.datetime`` values without timezone information (naive datetimes)
are accepted but their serialised form does not include timezone.  The
restored value will also be naive, which is consistent.  When ``USE_TZ=True``
in Django settings, the ORM returns timezone-aware datetimes; callers are
responsible for ensuring consistency.
"""

from __future__ import annotations

import datetime
import decimal
import uuid
from typing import Any

from django.core import signing


# ---------------------------------------------------------------------------
# Default configuration
# ---------------------------------------------------------------------------

DEFAULT_SALT = "querypilot.keyset"
DEFAULT_MAX_AGE = 3600  # seconds


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class BadCursorToken(Exception):
    """
    Raised when a cursor token cannot be decoded.

    Covers: tampered signatures, expired tokens, malformed JSON payloads, and
    missing required keys.
    """


class BadCursorValue(Exception):
    """
    Raised when a cursor payload contains an unserialisable or undeserialisable
    value type.
    """


# ---------------------------------------------------------------------------
# Value serialisation helpers
# ---------------------------------------------------------------------------

_DT_PREFIX = "dt:"
_DATE_PREFIX = "d:"
_DEC_PREFIX = "dec:"
_UUID_PREFIX = "uuid:"


def _serialise_value(value: Any, field_name: str) -> Any:
    """
    Convert ``value`` to a JSON-safe type.

    Raises
    ------
    BadCursorValue
        If the value's type is not supported.
    """
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, datetime.datetime):
        return _DT_PREFIX + value.isoformat()
    if isinstance(value, datetime.date):
        return _DATE_PREFIX + value.isoformat()
    if isinstance(value, decimal.Decimal):
        return _DEC_PREFIX + str(value)
    if isinstance(value, uuid.UUID):
        return _UUID_PREFIX + str(value)
    raise BadCursorValue(
        f"Cannot serialise cursor value for field {field_name!r}: "
        f"unsupported type {type(value).__name__!r}. Supported types are "
        "int, float, str, bool, None, datetime.datetime, datetime.date, "
        "decimal.Decimal, uuid.UUID."
    )


def _deserialise_value(raw: Any, field_name: str) -> Any:
    """
    Reverse ``_serialise_value``.

    Raises
    ------
    BadCursorValue
        If the raw value contains an invalid sentinel payload.
    """
    if not isinstance(raw, str):
        return raw
    if raw.startswith(_DT_PREFIX):
        try:
            return datetime.datetime.fromisoformat(raw[len(_DT_PREFIX):])
        except ValueError as exc:
            raise BadCursorValue(
                f"Invalid datetime cursor value for field {field_name!r}: {raw!r}."
            ) from exc
    if raw.startswith(_DATE_PREFIX):
        try:
            return datetime.date.fromisoformat(raw[len(_DATE_PREFIX):])
        except ValueError as exc:
            raise BadCursorValue(
                f"Invalid date cursor value for field {field_name!r}: {raw!r}."
            ) from exc
    if raw.startswith(_DEC_PREFIX):
        try:
            return decimal.Decimal(raw[len(_DEC_PREFIX):])
        except decimal.InvalidOperation as exc:
            raise BadCursorValue(
                f"Invalid Decimal cursor value for field {field_name!r}: {raw!r}."
            ) from exc
    if raw.startswith(_UUID_PREFIX):
        try:
            return uuid.UUID(raw[len(_UUID_PREFIX):])
        except ValueError as exc:
            raise BadCursorValue(
                f"Invalid UUID cursor value for field {field_name!r}: {raw!r}."
            ) from exc
    return raw


# ---------------------------------------------------------------------------
# CursorPayload
# ---------------------------------------------------------------------------


class KeysetCursor:
    """
    Encodes and decodes multi-column keyset cursor tokens.

    Parameters
    ----------
    salt:
        Signing salt.  Defaults to ``DEFAULT_SALT``.
    max_age:
        Token expiry in seconds.  Defaults to ``DEFAULT_MAX_AGE`` (3600).
    """

    def __init__(
        self,
        salt: str = DEFAULT_SALT,
        max_age: int = DEFAULT_MAX_AGE,
    ) -> None:
        self.salt = salt
        self.max_age = max_age

    def encode(self, values: dict[str, Any], direction: str) -> str:
        """
        Encode ``values`` and ``direction`` into a signed token string.

        Parameters
        ----------
        values:
            Mapping of ``field_name -> boundary_value`` for all ordering
            fields.
        direction:
            ``"next"`` or ``"prev"``.

        Returns
        -------
        str
            Opaque signed token.

        Raises
        ------
        BadCursorValue
            If any value cannot be serialised.
        ValueError
            If ``direction`` is not ``"next"`` or ``"prev"``.
        """
        if direction not in ("next", "prev"):
            raise ValueError(
                f"direction must be 'next' or 'prev', got {direction!r}."
            )
        serialised = {
            k: _serialise_value(v, k) for k, v in values.items()
        }
        payload = {"v": serialised, "d": direction}
        return signing.dumps(payload, salt=self.salt)

    def decode(self, token: str) -> tuple[dict[str, Any], str]:
        """
        Decode a signed token and return ``(values, direction)``.

        Parameters
        ----------
        token:
            Opaque signed token produced by ``encode``.

        Returns
        -------
        tuple[dict[str, Any], str]
            ``(values_dict, direction_string)``

        Raises
        ------
        BadCursorToken
            If the token is malformed, tampered, expired, or missing
            required keys.
        BadCursorValue
            If any payload value cannot be deserialised.
        """
        try:
            payload = signing.loads(token, salt=self.salt, max_age=self.max_age)
        except signing.SignatureExpired as exc:
            raise BadCursorToken("Cursor token has expired.") from exc
        except signing.BadSignature as exc:
            raise BadCursorToken("Cursor token is invalid or has been tampered with.") from exc
        except Exception as exc:
            raise BadCursorToken(f"Cursor token could not be decoded: {exc}") from exc

        if not isinstance(payload, dict) or "v" not in payload or "d" not in payload:
            raise BadCursorToken(
                "Cursor token payload is malformed: missing required keys."
            )

        direction = payload["d"]
        if direction not in ("next", "prev"):
            raise BadCursorToken(
                f"Cursor token payload has invalid direction {direction!r}."
            )

        raw_values = payload["v"]
        if not isinstance(raw_values, dict):
            raise BadCursorToken(
                "Cursor token payload 'v' must be a dict of field values."
            )

        values = {
            k: _deserialise_value(v, k) for k, v in raw_values.items()
        }
        return values, direction
