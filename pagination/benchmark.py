"""
Benchmark engine for QueryPilot.

Compares OFFSET and cursor pagination at specified page depths by running
multiple timed iterations and reporting median/min/max execution times.

Methodology
-----------
1. For each (method, page_depth) pair, perform one warm-up iteration
   (result discarded) to bring the SQLite page cache to a warm state.
2. Run ``iterations`` measured iterations using time.perf_counter().
3. Report statistics.median as the representative time.

Pre-flight navigation
---------------------
To benchmark page depth D, we must arrive at page D before timing starts.
For OFFSET, the offset is computed arithmetically.  For cursor, we navigate
D-1 pages forward without timing to obtain the cursor for page D.

Known limitations (reported in every benchmark response)
---------------------------------------------------------
* SQLite page cache: results reflect warm-cache performance, not cold-start.
* Single-process, local-file measurement: no network or connection overhead.
* Python interpreter overhead is included in every measurement.
* Results are for relative comparison between methods, not absolute guarantees.
* OS scheduler jitter may affect individual measurements; median mitigates this.
"""

from __future__ import annotations

import statistics
import time
from dataclasses import dataclass, field

from django.db import connection

from pagination.models import Order
from pagination.paginator import CursorPaginator, OffsetPaginator

VALID_DATASET_SIZES = (1000, 10000, 50000)
VALID_PAGE_SIZES = (10, 20, 50, 100)
MIN_ITERATIONS = 2
MAX_ITERATIONS = 20
DEFAULT_ITERATIONS = 5
DEFAULT_PAGE_DEPTHS = [1, 10, 50, 100]

LIMITATIONS = [
    "SQLite page cache warms up after the first query; results reflect warm-cache performance, "
    "not cold-start latency.",
    "Measurements are single-process, local-file; no network or connection-pool overhead is modelled.",
    "Python interpreter overhead (function calls, object allocation) is included in every measurement.",
    "Results are for relative comparison between OFFSET and cursor methods only, "
    "not absolute performance guarantees.",
    "OS scheduler jitter may affect individual measurements; median over multiple iterations "
    "mitigates this but does not eliminate it.",
    "SQLite is single-writer; concurrent workloads are not modelled.",
]


class DatasetMismatch(Exception):
    """Raised when the database row count does not match the requested dataset_size."""

    def __init__(self, current_count: int, requested: int) -> None:
        self.current_count = current_count
        self.requested = requested
        super().__init__(
            f"Database has {current_count} rows but benchmark requested {requested}."
        )


@dataclass
class MethodResult:
    method: str           # "offset" or "cursor"
    page_depth: int
    median_time_ms: float
    min_time_ms: float
    max_time_ms: float
    query_count: int
    result_count: int


@dataclass
class BenchmarkResult:
    results: list[MethodResult]
    limitations: list[str] = field(default_factory=lambda: LIMITATIONS)


class BenchmarkEngine:
    """
    Run timing benchmarks comparing OFFSET and cursor pagination.

    Parameters
    ----------
    dataset_size:
        Expected row count in the database.  Raises DatasetMismatch if the
        actual count differs.
    page_size:
        Number of records per page (default 20).
    page_depths:
        List of page numbers to benchmark (default [1, 10, 50, 100]).
    iterations:
        Number of timed iterations per (method, depth) pair (default 5).
    """

    def __init__(
        self,
        dataset_size: int,
        page_size: int = 20,
        page_depths: list[int] | None = None,
        iterations: int = DEFAULT_ITERATIONS,
    ) -> None:
        actual_count = Order.objects.count()
        if actual_count != dataset_size:
            raise DatasetMismatch(current_count=actual_count, requested=dataset_size)

        self.dataset_size = dataset_size
        self.page_size = page_size
        self.page_depths = page_depths if page_depths is not None else DEFAULT_PAGE_DEPTHS
        self.iterations = iterations
        self._queryset = Order.objects.all()

    def run(self) -> BenchmarkResult:
        results: list[MethodResult] = []

        for depth in self.page_depths:
            results.append(self._benchmark_offset(depth))
            results.append(self._benchmark_cursor(depth))

        return BenchmarkResult(results=results)

    # ------------------------------------------------------------------
    # OFFSET benchmarking
    # ------------------------------------------------------------------

    def _benchmark_offset(self, page_depth: int) -> MethodResult:
        paginator = OffsetPaginator(self._queryset, page_size=self.page_size)

        # Warm-up (discarded)
        paginator.get_page(page_depth)

        times: list[float] = []
        query_count = 0
        result_count = 0

        for i in range(self.iterations):
            connection.queries_log.clear()
            t_start = time.perf_counter()
            page = paginator.get_page(page_depth)
            t_end = time.perf_counter()

            elapsed_ms = (t_end - t_start) * 1000
            times.append(elapsed_ms)

            if i == 0:
                query_count = len(connection.queries)
                result_count = len(page.results)

        return MethodResult(
            method="offset",
            page_depth=page_depth,
            median_time_ms=statistics.median(times),
            min_time_ms=min(times),
            max_time_ms=max(times),
            query_count=query_count,
            result_count=result_count,
        )

    # ------------------------------------------------------------------
    # Cursor benchmarking
    # ------------------------------------------------------------------

    def _get_cursor_for_depth(self, paginator: CursorPaginator, depth: int) -> str | None:
        """
        Navigate forward to reach ``depth`` without timing.

        Returns the cursor token that, when passed to get_page(), will return
        the records for page ``depth``.  Returns None for depth == 1.
        """
        if depth <= 1:
            return None

        cursor: str | None = None
        for _ in range(depth - 1):
            page = paginator.get_page(cursor=cursor, direction="next")
            cursor = page.next_cursor
            if cursor is None:
                # Dataset is smaller than requested depth; return last valid cursor.
                break

        return cursor

    def _benchmark_cursor(self, page_depth: int) -> MethodResult:
        paginator = CursorPaginator(self._queryset, page_size=self.page_size)

        # Pre-flight: navigate to page_depth to get starting cursor (not timed).
        start_cursor = self._get_cursor_for_depth(paginator, page_depth)

        # Warm-up (discarded)
        paginator.get_page(cursor=start_cursor, direction="next")

        times: list[float] = []
        query_count = 0
        result_count = 0

        for i in range(self.iterations):
            connection.queries_log.clear()
            t_start = time.perf_counter()
            page = paginator.get_page(cursor=start_cursor, direction="next")
            t_end = time.perf_counter()

            elapsed_ms = (t_end - t_start) * 1000
            times.append(elapsed_ms)

            if i == 0:
                query_count = len(connection.queries)
                result_count = len(page.results)

        return MethodResult(
            method="cursor",
            page_depth=page_depth,
            median_time_ms=statistics.median(times),
            min_time_ms=min(times),
            max_time_ms=max(times),
            query_count=query_count,
            result_count=result_count,
        )
