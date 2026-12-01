"""
querypilot.pages — immutable result dataclasses returned by KeysetPaginator.

The library returns ORM instances, not dicts.  Serialisation is the
application's responsibility.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class KeysetPage:
    """
    A single page of results produced by ``KeysetPaginator``.

    Attributes
    ----------
    results:
        ORM model instances for this page, in the ordering specified by the
        queryset.
    next_cursor:
        Opaque signed token to pass as ``cursor`` to retrieve the next page.
        ``None`` when this is the last page.
    previous_cursor:
        Opaque signed token to pass as ``cursor`` (with ``direction="prev"``)
        to retrieve the previous page.  ``None`` when this is the first page.
    page_size:
        The page size requested.  The length of ``results`` may be smaller on
        the last page.
    has_next:
        ``True`` when more records follow this page.
    has_previous:
        ``True`` when records precede this page.
    """

    results: list
    next_cursor: str | None
    previous_cursor: str | None
    page_size: int
    has_next: bool
    has_previous: bool
