"""
querypilot.paginator — Multi-column keyset paginator.

``KeysetPaginator`` paginates any ordered Django QuerySet using keyset
(cursor-based) pagination.  It delegates:
  - Ordering analysis to ``OrderingInspector``.
  - Cursor encoding/decoding to ``KeysetCursor``.
  - SQL predicate construction to ``build_forward_predicate`` /
    ``build_backward_predicate``.

Supported orderings
--------------------
Any ordering accepted by ``OrderingInspector.inspect()`` that is deterministic
(``is_deterministic=True``) and has no nullable fields.  Examples:

  ``order_by("id")``                  — single ascending PK
  ``order_by("-id")``                 — single descending PK
  ``order_by("created_at", "id")``    — compound, PK tiebreaker
  ``order_by("-created_at", "id")``   — compound, mixed directions
  ``order_by("-created_at", "-id")``  — compound, both descending

Unsupported orderings (rejected with ``InvalidOrdering``):
  - Non-deterministic: ordering without a unique field or constraint.
  - Nullable fields: NULL comparison semantics are database-specific.
  - Random, related-field, or expression-based orderings.
  - Explicitly cleared ordering (``.order_by()`` with no arguments).

Navigation
-----------
  First page:   ``paginator.get_page()`` — no cursor argument.
  Next page:    ``paginator.get_page(cursor=<next_cursor>)``
  Prev page:    ``paginator.get_page(cursor=<previous_cursor>, direction="prev")``

Consistency guarantees
-----------------------
On an **unchanged** dataset, full forward traversal returns every record
exactly once with no duplicates or gaps.  Full backward traversal from the
last page returns them in reverse order, also without duplicates.

Concurrent inserts/deletes during traversal may cause gaps or duplicates at
the page boundary.  This is an inherent property of keyset pagination and is
documented in ``KeysetPage``'s docstring.
"""

from __future__ import annotations

from typing import Any

from querypilot.cursor import BadCursorToken, KeysetCursor
from querypilot.ordering import InvalidOrdering, OrderingInspector, OrderingResult
from querypilot.pages import KeysetPage
from querypilot.predicate import UnsupportedOrdering, build_backward_predicate, build_forward_predicate


VALID_PAGE_SIZES = (10, 20, 50, 100)


class KeysetPaginator:
    """
    Keyset paginator for any ordered Django QuerySet.

    Parameters
    ----------
    queryset:
        A Django ``QuerySet``.  The ordering must be deterministic and must
        not contain nullable fields.
    page_size:
        Number of records per page.  Must be one of ``VALID_PAGE_SIZES``
        (10, 20, 50, 100).
    cursor_salt:
        Optional signing salt override.  Defaults to the ``KeysetCursor``
        default (``"querypilot.keyset"``).
    cursor_max_age:
        Optional token expiry override in seconds.  Defaults to 3600.

    Raises
    ------
    ValueError
        If ``page_size`` is not in ``VALID_PAGE_SIZES``.
    InvalidOrdering
        If the queryset ordering is missing, non-deterministic, or contains
        unsupported expressions.
    UnsupportedOrdering
        If the ordering contains nullable fields.
    """

    def __init__(
        self,
        queryset,
        page_size: int = 20,
        cursor_salt: str | None = None,
        cursor_max_age: int | None = None,
    ) -> None:
        if page_size not in VALID_PAGE_SIZES:
            raise ValueError(
                f"page_size must be one of {VALID_PAGE_SIZES}, got {page_size!r}."
            )

        # Analyse ordering — raises InvalidOrdering if unsupported
        inspector = OrderingInspector(queryset)
        self._ordering: OrderingResult = inspector.inspect()

        if not self._ordering.is_deterministic:
            raise InvalidOrdering(
                "KeysetPaginator requires a deterministic ordering. "
                "The queryset ordering does not guarantee uniqueness: "
                "no field is a primary key or declared unique, and no "
                "applicable UniqueConstraint or unique_together covers "
                "all ordering fields. Add the primary key as a tiebreaker "
                "(e.g. .order_by('status', 'id'))."
            )

        if self._ordering.has_nullable_fields:
            nullable = [f.field_name for f in self._ordering.fields if f.nullable]
            raise UnsupportedOrdering(
                f"KeysetPaginator does not support nullable ordering fields: "
                f"{nullable!r}. NULL comparison semantics are database-specific "
                "and not safely handled by this paginator. Remove the nullable "
                "field from the ordering or use a non-nullable column."
            )

        self._queryset = queryset
        self._page_size = page_size

        cursor_kwargs: dict[str, Any] = {}
        if cursor_salt is not None:
            cursor_kwargs["salt"] = cursor_salt
        if cursor_max_age is not None:
            cursor_kwargs["max_age"] = cursor_max_age
        self._cursor = KeysetCursor(**cursor_kwargs)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @property
    def page_size(self) -> int:
        return self._page_size

    @property
    def ordering(self) -> OrderingResult:
        """The resolved ordering analysis.  Useful for diagnostics."""
        return self._ordering

    def get_page(
        self,
        cursor: str | None = None,
        direction: str = "next",
    ) -> KeysetPage:
        """
        Return a page of results.

        Parameters
        ----------
        cursor:
            Opaque signed token from a previous response's ``next_cursor``
            or ``previous_cursor``.  Pass ``None`` (the default) for the
            first page.
        direction:
            ``"next"`` (default) for forward navigation;
            ``"prev"`` for backward navigation.

        Returns
        -------
        KeysetPage

        Raises
        ------
        ValueError
            If ``direction`` is not ``"next"`` or ``"prev"``.
        BadCursorToken
            If the cursor is malformed, tampered, or expired.
        """
        if direction not in ("next", "prev"):
            raise ValueError(
                f"direction must be 'next' or 'prev', got {direction!r}."
            )

        if cursor is None:
            return self._first_page()

        try:
            cursor_values, encoded_direction = self._cursor.decode(cursor)
        except BadCursorToken:
            raise  # propagate as-is; callers check for BadCursorToken

        # Validate that cursor covers exactly the ordering fields
        self._validate_cursor_values(cursor_values)

        if direction == "next":
            return self._forward_page(cursor_values)
        else:
            return self._backward_page(cursor_values)

    # ------------------------------------------------------------------
    # Page fetching
    # ------------------------------------------------------------------

    def _first_page(self) -> KeysetPage:
        """Fetch the first page (no cursor)."""
        fetch_limit = self._page_size + 1
        rows = list(self._queryset[:fetch_limit])

        has_next = len(rows) > self._page_size
        results = rows[: self._page_size]

        next_cursor = self._encode_cursor(results[-1], "next") if (has_next and results) else None

        return KeysetPage(
            results=results,
            next_cursor=next_cursor,
            previous_cursor=None,
            page_size=self._page_size,
            has_next=has_next,
            has_previous=False,
        )

    def _forward_page(self, cursor_values: dict) -> KeysetPage:
        """Fetch the page of records strictly after cursor_values."""
        predicate = build_forward_predicate(self._ordering, cursor_values)
        fetch_limit = self._page_size + 1

        rows = list(self._queryset.filter(predicate)[:fetch_limit])

        has_next = len(rows) > self._page_size
        results = rows[: self._page_size]

        next_cursor = self._encode_cursor(results[-1], "next") if (has_next and results) else None
        # previous_cursor encodes the boundary at the START of this page;
        # a backward fetch from that boundary re-fetches exactly this page.
        previous_cursor = self._encode_cursor(results[0], "prev") if results else None

        return KeysetPage(
            results=results,
            next_cursor=next_cursor,
            previous_cursor=previous_cursor,
            page_size=self._page_size,
            has_next=has_next,
            has_previous=bool(results),  # we arrived here via a forward cursor
        )

    def _backward_page(self, cursor_values: dict) -> KeysetPage:
        """
        Fetch the page of records strictly before cursor_values.

        The database returns them in reversed ordering (we invert the predicate
        and sort direction to do an efficient index seek).  We then reverse the
        list in Python to restore the original presentation order.
        """
        predicate = build_backward_predicate(self._ordering, cursor_values)
        fetch_limit = self._page_size + 1

        # Reverse the queryset ordering to scan backwards efficiently
        reversed_qs = self._queryset.reverse()
        rows = list(reversed_qs.filter(predicate)[:fetch_limit])

        has_previous = len(rows) > self._page_size
        rows = rows[: self._page_size]

        # Re-reverse to restore ascending/original presentation order
        results = list(reversed(rows))

        # next_cursor encodes the last item on this page so a subsequent forward
        # navigation resumes at the exact boundary without skipping records.
        next_cursor = self._encode_cursor(results[-1], "next") if results else None
        previous_cursor = self._encode_cursor(results[0], "prev") if (has_previous and results) else None

        return KeysetPage(
            results=results,
            next_cursor=next_cursor,
            previous_cursor=previous_cursor,
            page_size=self._page_size,
            has_next=bool(results),     # we arrived here via a backward cursor
            has_previous=has_previous,
        )

    # ------------------------------------------------------------------
    # Cursor helpers
    # ------------------------------------------------------------------

    def _extract_values(self, instance) -> dict[str, Any]:
        """Extract ordering field values from a model instance."""
        return {
            of.field_name: getattr(instance, of.field_name)
            for of in self._ordering.fields
        }

    def _encode_cursor(self, source, direction: str) -> str:
        """
        Encode a cursor from either a model instance or an already-extracted
        values dict.
        """
        if isinstance(source, dict):
            values = source
        else:
            values = self._extract_values(source)
        return self._cursor.encode(values, direction)

    def _validate_cursor_values(self, cursor_values: dict) -> None:
        """
        Verify the decoded cursor contains exactly the expected ordering fields.

        Raises
        ------
        BadCursorToken
            If any ordering field is missing from the cursor payload.
        """
        expected = {of.field_name for of in self._ordering.fields}
        got = set(cursor_values.keys())
        missing = expected - got
        if missing:
            raise BadCursorToken(
                f"Cursor payload is missing values for ordering fields: "
                f"{sorted(missing)!r}. The cursor is incompatible with the "
                "current queryset ordering."
            )
