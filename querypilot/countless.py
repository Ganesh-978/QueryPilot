"""
querypilot.countless — Count-free offset pagination.

``CountlessPaginator`` provides page-number navigation without issuing a
``SELECT COUNT(*)`` query.  It uses the ``page_size + 1`` fetch trick to
determine whether a next page exists:

  - Fetch ``page_size + 1`` rows at the requested offset.
  - If more than ``page_size`` rows come back, ``has_next = True``.
  - Return only ``page_size`` rows to the caller.

Limitations compared to the standard Django ``Paginator``
-----------------------------------------------------------
* ``total_count`` is ``None`` — the total number of records is not known.
* ``total_pages`` is ``None`` — cannot be computed without a count.
* Navigating to a specific page number by arithmetic is still supported,
  but there is no way to know the last page number ahead of time.
* Deep pages are still subject to the OFFSET scan performance problem.
  This paginator only removes the ``COUNT(*)`` cost, not the OFFSET cost.

Usage
------
::

    from querypilot.countless import CountlessPaginator

    p = CountlessPaginator(queryset, page_size=20)
    page = p.get_page(1)
    # page.total_count is None
    # page.has_next is True/False based on +1 fetch
    # page.results has up to page_size records
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CountlessPage:
    """
    A single page from ``CountlessPaginator``.

    Attributes
    ----------
    results:
        ORM model instances for this page.
    page:
        The 1-based page number.
    page_size:
        The page size requested.
    has_next:
        ``True`` when more records follow this page.  Determined by fetching
        ``page_size + 1`` rows and checking whether the extra row exists.
        **No COUNT query is issued.**
    has_previous:
        ``True`` when ``page > 1``.
    total_count:
        Always ``None``.  The total record count is not known because no
        ``COUNT(*)`` query is issued.
    total_pages:
        Always ``None``.  Cannot be determined without a count.
    """

    results: list
    page: int
    page_size: int
    has_next: bool
    has_previous: bool
    total_count: None = None
    total_pages: None = None


class CountlessPaginator:
    """
    Offset paginator that avoids ``COUNT(*)``.

    Parameters
    ----------
    queryset:
        A Django ``QuerySet``.  Should have a defined ordering for stable
        results.
    page_size:
        Number of records per page.

    Raises
    ------
    ValueError
        If ``page_size < 1``.
    """

    def __init__(self, queryset, page_size: int = 20) -> None:
        if isinstance(page_size, bool) or not isinstance(page_size, int) or page_size < 1:
            raise ValueError(f"page_size must be a positive integer (>= 1), got {page_size!r}.")
        self._queryset = queryset
        self._page_size = page_size

    @property
    def page_size(self) -> int:
        return self._page_size

    def get_page(self, page_number: int) -> CountlessPage:
        """
        Return the requested page **without** issuing a ``COUNT(*)`` query.

        Parameters
        ----------
        page_number:
            1-based page index.  Must be >= 1.

        Returns
        -------
        CountlessPage
            ``total_count`` and ``total_pages`` are always ``None``.
        """
        if isinstance(page_number, bool) or not isinstance(page_number, int) or page_number < 1:
            raise ValueError(f"page_number must be a positive integer (>= 1), got {page_number!r}.")

        offset = (page_number - 1) * self._page_size
        fetch_limit = self._page_size + 1

        rows = list(self._queryset[offset: offset + fetch_limit])

        has_next = len(rows) > self._page_size
        results = rows[: self._page_size]
        has_previous = page_number > 1

        return CountlessPage(
            results=results,
            page=page_number,
            page_size=self._page_size,
            has_next=has_next,
            has_previous=has_previous,
            total_count=None,
            total_pages=None,
        )
