"""
Pagination engine for QueryPilot.

Two strategies:
  - OffsetPaginator  — conventional OFFSET/LIMIT pagination.
  - CursorPaginator  — keyset pagination using signed cursor tokens.

Design decisions
----------------
* Neither class touches the HTTP request; they receive a queryset and return
  dataclasses.  Views do input validation and delegate here.
* SQL capture requires DEBUG=True (Django only populates connection.queries in
  debug mode).  Both paginators fall back gracefully when DEBUG=False.
* CursorPaginator uses django.core.signing so cursors are tamper-resistant.
  Any manipulation raises BadCursor.

Cursor limitations
------------------
* Inserts between pages: a new record whose id falls in the gap between two
  page fetches may appear on both the previous page (if the cursor was set
  before the insert) and the next page.  This is an inherent property of
  keyset pagination and not a bug.
* Deletes between pages: if the record whose id is stored in the cursor is
  deleted, the next page starts from the next available id; no records are
  skipped for forward navigation.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from django.core import signing
from django.db import connection

from pagination.models import Order

VALID_PAGE_SIZES = (10, 20, 50, 100)
CURSOR_SALT = "querypilot.cursor"
CURSOR_MAX_AGE = 3600  # seconds


class BadCursor(Exception):
    """Raised when a cursor token is malformed, tampered, or expired."""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _capture_sql_since(start_index: int) -> str:
    """Return the SQL of the most recently executed query since start_index, or ''."""
    queries = connection.queries
    if len(queries) > start_index:
        return queries[-1].get("sql", "")
    return ""


# ---------------------------------------------------------------------------
# OFFSET pagination
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class OffsetPage:
    results: list[Order]
    page: int
    page_size: int
    total_count: int
    total_pages: int
    has_next: bool
    has_previous: bool
    sql: str
    execution_time_ms: float


class OffsetPaginator:
    """
    Paginate a queryset using OFFSET/LIMIT.

    Parameters
    ----------
    queryset:
        A Django QuerySet, typically Order.objects.all() ordered by id.
    page_size:
        Number of records per page.  Must be in VALID_PAGE_SIZES.
    """

    def __init__(self, queryset, page_size: int = 20) -> None:
        if page_size not in VALID_PAGE_SIZES:
            raise ValueError(f"page_size must be one of {VALID_PAGE_SIZES}, got {page_size}")
        self.queryset = queryset
        self.page_size = page_size

    def get_page(self, page_number: int) -> OffsetPage:
        """
        Return the requested page.

        Parameters
        ----------
        page_number:
            1-based page index.  Must be >= 1.
        """
        if page_number < 1:
            raise ValueError(f"page_number must be >= 1, got {page_number}")

        t_start = time.perf_counter()
        total_count: int = self.queryset.count()
        total_pages: int = max(1, -(-total_count // self.page_size))  # ceiling division

        offset = (page_number - 1) * self.page_size
        limit = self.page_size

        before_select = len(connection.queries)
        results = list(self.queryset[offset : offset + limit])
        t_end = time.perf_counter()

        sql = _capture_sql_since(before_select)
        execution_time_ms = (t_end - t_start) * 1000

        has_previous = page_number > 1
        has_next = offset + limit < total_count

        return OffsetPage(
            results=results,
            page=page_number,
            page_size=self.page_size,
            total_count=total_count,
            total_pages=total_pages,
            has_next=has_next,
            has_previous=has_previous,
            sql=sql,
            execution_time_ms=execution_time_ms,
        )


# ---------------------------------------------------------------------------
# Cursor pagination
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CursorPage:
    results: list[Order]
    next_cursor: str | None
    previous_cursor: str | None
    page_size: int
    has_next: bool
    has_previous: bool
    sql: str
    execution_time_ms: float


class CursorPaginator:
    """
    Paginate a queryset using keyset/cursor pagination on the ``id`` column.

    Cursors are signed with django.core.signing and expire after CURSOR_MAX_AGE
    seconds (default 3600).  Any tampered or expired token raises BadCursor.

    Navigation
    ----------
    * First page  — call get_page() with no arguments.
    * Next page   — call get_page(cursor=<next_cursor from previous response>).
    * Prev page   — call get_page(cursor=<previous_cursor>, direction="prev").
    """

    def __init__(self, queryset, page_size: int = 20) -> None:
        if page_size not in VALID_PAGE_SIZES:
            raise ValueError(f"page_size must be one of {VALID_PAGE_SIZES}, got {page_size}")
        self.queryset = queryset
        self.page_size = page_size

    # ------------------------------------------------------------------
    # Cursor encoding / decoding
    # ------------------------------------------------------------------

    @staticmethod
    def encode_cursor(order_id: int) -> str:
        """Return a signed, opaque cursor token for the given order id."""
        return signing.dumps({"id": order_id}, salt=CURSOR_SALT)

    @staticmethod
    def decode_cursor(token: str) -> int:
        """
        Return the order id encoded in ``token``.

        Raises
        ------
        BadCursor
            If the token is malformed, tampered, or expired.
        """
        try:
            payload = signing.loads(token, salt=CURSOR_SALT, max_age=CURSOR_MAX_AGE)
        except signing.SignatureExpired as exc:
            raise BadCursor("Cursor token has expired.") from exc
        except signing.BadSignature as exc:
            raise BadCursor("Cursor token is invalid or tampered.") from exc

        try:
            return int(payload["id"])
        except (KeyError, TypeError, ValueError) as exc:
            raise BadCursor("Cursor payload is malformed.") from exc

    # ------------------------------------------------------------------
    # Page fetching
    # ------------------------------------------------------------------

    def get_page(
        self,
        cursor: str | None = None,
        direction: str = "next",
    ) -> CursorPage:
        """
        Return the requested page.

        Parameters
        ----------
        cursor:
            Opaque signed token from a previous response's ``next_cursor`` or
            ``previous_cursor`` field.  Absent for the first page.
        direction:
            ``"next"`` (default) or ``"prev"``.
        """
        if direction not in ("next", "prev"):
            raise ValueError(f"direction must be 'next' or 'prev', got {direction!r}")

        if cursor is None:
            return self._first_page()

        cursor_id = self.decode_cursor(cursor)  # raises BadCursor on bad token

        if direction == "next":
            return self._forward_page(cursor_id)
        else:
            return self._backward_page(cursor_id)

    def _first_page(self) -> CursorPage:
        """Fetch the very first page (no cursor)."""
        fetch_limit = self.page_size + 1

        before = len(connection.queries)
        t_start = time.perf_counter()
        rows = list(self.queryset.order_by("id")[:fetch_limit])
        t_end = time.perf_counter()

        sql = _capture_sql_since(before)
        execution_time_ms = (t_end - t_start) * 1000

        has_next = len(rows) > self.page_size
        results = rows[: self.page_size]

        next_cursor = self.encode_cursor(results[-1].id) if has_next else None
        previous_cursor = None  # first page never has a previous cursor

        return CursorPage(
            results=results,
            next_cursor=next_cursor,
            previous_cursor=None,
            page_size=self.page_size,
            has_next=has_next,
            has_previous=False,
            sql=sql,
            execution_time_ms=execution_time_ms,
        )

    def _forward_page(self, cursor_id: int) -> CursorPage:
        """Fetch the page of records with id > cursor_id."""
        fetch_limit = self.page_size + 1

        before = len(connection.queries)
        t_start = time.perf_counter()
        rows = list(
            self.queryset.filter(id__gt=cursor_id).order_by("id")[:fetch_limit]
        )
        t_end = time.perf_counter()

        sql = _capture_sql_since(before)
        execution_time_ms = (t_end - t_start) * 1000

        has_next = len(rows) > self.page_size
        results = rows[: self.page_size]

        next_cursor = self.encode_cursor(results[-1].id) if (has_next and results) else None
        # previous_cursor encodes the first id on this page so that _backward_page
        # can recover it exactly with id < results[0].id.
        previous_cursor = self.encode_cursor(results[0].id) if results else None

        return CursorPage(
            results=results,
            next_cursor=next_cursor,
            previous_cursor=previous_cursor,
            page_size=self.page_size,
            has_next=has_next,
            has_previous=bool(results),  # we arrived here via a next_cursor
            sql=sql,
            execution_time_ms=execution_time_ms,
        )

    def _backward_page(self, cursor_id: int) -> CursorPage:
        """
        Fetch the page of records with id < cursor_id.

        ``cursor_id`` is the id of the first record on the page we're
        navigating away from.  Rows are fetched descending (cheapest seek),
        then reversed so the client always receives ascending order.

        Cursor semantics
        ----------------
        * next_cursor  — encodes the last id of this page (``results[-1].id``)
          so the caller can go forward back to the page they came from.
        * previous_cursor — encodes the first id of this backward page so a
          further backward step can be taken.
        """
        fetch_limit = self.page_size + 1

        before = len(connection.queries)
        t_start = time.perf_counter()
        rows = list(
            self.queryset.filter(id__lt=cursor_id).order_by("-id")[:fetch_limit]
        )
        t_end = time.perf_counter()

        sql = _capture_sql_since(before)
        execution_time_ms = (t_end - t_start) * 1000

        has_previous = len(rows) > self.page_size
        rows = rows[: self.page_size]
        # Restore ascending order for the client.
        results = list(reversed(rows))

        # next_cursor: encode the last item of this page so forward navigation uses id > results[-1].id.
        next_cursor = self.encode_cursor(results[-1].id) if results else None
        # previous_cursor: encode the first id of this page for further backward steps.
        previous_cursor = self.encode_cursor(results[0].id) if (has_previous and results) else None

        return CursorPage(
            results=results,
            next_cursor=next_cursor,
            previous_cursor=previous_cursor,
            page_size=self.page_size,
            has_next=bool(results),   # we arrived here via a previous_cursor
            has_previous=has_previous,
            sql=sql,
            execution_time_ms=execution_time_ms,
        )
