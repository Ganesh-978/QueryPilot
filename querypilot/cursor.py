"""
querypilot.cursor — Keyset cursor encoding and decoding.

A cursor is a signed, opaque string that encodes:
  - ``values``:    dict mapping field_name -> serialised boundary value
  - ``direction``: ``"next"`` or ``"prev"``

Signing uses ``django.core.signing`` with a configurable salt and max-age,
giving the same tamper-resistance as the existing ``CursorPaginator``.

Value serialisation (version 2)
-------------------------------
Not all Python types are natively JSON-serialisable.  Version 2 tokens carry
``"ver": 2`` in the signed payload and represent non-JSON types using explicit
2-element tagged pairs ``[tag, string_value]``:

  ==============================  ========================================
  Python type                     Serialised representation (v2)
  ==============================  ========================================
  ``datetime.datetime`` (aware)   ``["dt", "<ISO 8601 string>"]``
  ``datetime.date``               ``["d", "<ISO 8601 string>"]``
  ``decimal.Decimal``             ``["dec", "<decimal string>"]``
  ``uuid.UUID``                   ``["uuid", "<UUID string>"]``
  int, float, str, bool, None     native JSON primitive (no conversion)
  ==============================  ========================================

Because strings are represented as native JSON strings and typed values are
represented as 2-element JSON arrays, ordinary strings beginning with
``"dt:"``, ``"d:"``, ``"dec:"``, or ``"uuid:"`` never collide with typed
values.

Backward compatibility (version 1)
----------------------------------
Legacy tokens without a ``"ver"`` key (which used string sentinel prefixes
``"dt:"``, ``"d:"``, ``"dec:"``, ``"uuid:"``) are still accepted on decode so
tokens issued prior to v2 remain valid until they expire.  All newly encoded
tokens use version 2.

Any value whose type is not in the table above is rejected at encode time.
Attempting to decode a payload with an unknown tag or malformed value raises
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

CURSOR_FORMAT_VERSION = 2

_DT_TAG = "dt"
_DATE_TAG = "d"
_DEC_TAG = "dec"
_UUID_TAG = "uuid"

# Legacy v1 sentinel prefixes (kept for backward-compatible decoding only).
_V1_DT_PREFIX = "dt:"
_V1_DATE_PREFIX = "d:"
_V1_DEC_PREFIX = "dec:"
_V1_UUID_PREFIX = "uuid:"


def _parse_datetime(raw: str, field_name: str) -> datetime.datetime:
    try:
        return datetime.datetime.fromisoformat(raw)
    except ValueError as exc:
        raise BadCursorValue(
            f"Invalid datetime cursor value for field {field_name!r}: {raw!r}."
        ) from exc


def _parse_date(raw: str, field_name: str) -> datetime.date:
    try:
        return datetime.date.fromisoformat(raw)
    except ValueError as exc:
        raise BadCursorValue(
            f"Invalid date cursor value for field {field_name!r}: {raw!r}."
        ) from exc


def _parse_decimal(raw: str, field_name: str) -> decimal.Decimal:
    try:
        return decimal.Decimal(raw)
    except decimal.InvalidOperation as exc:
        raise BadCursorValue(
            f"Invalid Decimal cursor value for field {field_name!r}: {raw!r}."
        ) from exc


def _parse_uuid(raw: str, field_name: str) -> uuid.UUID:
    try:
        return uuid.UUID(raw)
    except ValueError as exc:
        raise BadCursorValue(
            f"Invalid UUID cursor value for field {field_name!r}: {raw!r}."
        ) from exc


_TAG_PARSERS = {
    _DT_TAG: _parse_datetime,
    _DATE_TAG: _parse_date,
    _DEC_TAG: _parse_decimal,
    _UUID_TAG: _parse_uuid,
}


def _serialise_value(value: Any, field_name: str) -> Any:
    """
    Convert ``value`` to a JSON-safe v2 representation.

    Raises
    ------
    BadCursorValue
        If the value's type is not supported.
    """
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, datetime.datetime):
        return [_DT_TAG, value.isoformat()]
    if isinstance(value, datetime.date):
        return [_DATE_TAG, value.isoformat()]
    if isinstance(value, decimal.Decimal):
        return [_DEC_TAG, str(value)]
    if isinstance(value, uuid.UUID):
        return [_UUID_TAG, str(value)]
    raise BadCursorValue(
        f"Cannot serialise cursor value for field {field_name!r}: "
        f"unsupported type {type(value).__name__!r}. Supported types are "
        "int, float, str, bool, None, datetime.datetime, datetime.date, "
        "decimal.Decimal, uuid.UUID."
    )


def _deserialise_value_v2(raw: Any, field_name: str) -> Any:
    """
    Reverse ``_serialise_value`` for version 2 tagged payloads.

    Raises
    ------
    BadCursorValue
        If ``raw`` is an unrecognised container or contains an invalid tagged value.
    """
    if raw is None or isinstance(raw, (bool, int, float, str)):
        return raw
    if isinstance(raw, list):
        if len(raw) != 2 or not isinstance(raw[0], str) or not isinstance(raw[1], str):
            raise BadCursorValue(
                f"Malformed tagged cursor value for field {field_name!r}: {raw!r}."
            )
        tag, encoded = raw
        parser = _TAG_PARSERS.get(tag)
        if parser is None:
            raise BadCursorValue(
                f"Unknown cursor value tag {tag!r} for field {field_name!r}."
            )
        return parser(encoded, field_name)
    raise BadCursorValue(
        f"Unsupported cursor value type {type(raw).__name__!r} for field {field_name!r}."
    )


def _deserialise_value_v1(raw: Any, field_name: str) -> Any:
    """
    Decode legacy v1 sentinel-prefixed payloads for backward compatibility.

    Raises
    ------
    BadCursorValue
        If the raw value contains an invalid sentinel payload or unsupported container.
    """
    if raw is None or isinstance(raw, (bool, int, float)):
        return raw
    if not isinstance(raw, str):
        raise BadCursorValue(
            f"Unsupported legacy cursor value type {type(raw).__name__!r} for field {field_name!r}."
        )
    if raw.startswith(_V1_DT_PREFIX):
        return _parse_datetime(raw[len(_V1_DT_PREFIX):], field_name)
    if raw.startswith(_V1_DATE_PREFIX):
        return _parse_date(raw[len(_V1_DATE_PREFIX):], field_name)
    if raw.startswith(_V1_DEC_PREFIX):
        return _parse_decimal(raw[len(_V1_DEC_PREFIX):], field_name)
    if raw.startswith(_V1_UUID_PREFIX):
        return _parse_uuid(raw[len(_V1_UUID_PREFIX):], field_name)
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
        payload = {"ver": CURSOR_FORMAT_VERSION, "v": serialised, "d": direction}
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
            If the token is malformed, tampered, expired, has an unsupported
            format version, or is missing required keys.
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

        if "ver" not in payload:
            deserialiser = _deserialise_value_v1
        else:
            version = payload["ver"]
            if isinstance(version, bool) or version != CURSOR_FORMAT_VERSION:
                raise BadCursorToken(
                    f"Unsupported cursor format version {version!r}."
                )
            deserialiser = _deserialise_value_v2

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
            k: deserialiser(v, k) for k, v in raw_values.items()
        }
        return values, direction
