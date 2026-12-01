"""
Benchmark engine for QueryPilot.

Compares four pagination strategies at specified page depths by running
multiple timed iterations and reporting median/min/max execution times.

Strategies benchmarked
-----------------------
  ``offset``    — OFFSET/LIMIT with COUNT(*) (original OffsetPaginator)
  ``cursor``    — ID-only cursor paginator (original CursorPaginator)
  ``keyset``    — Multi-column KeysetPaginator from the querypilot library
  ``countless`` — OFFSET/LIMIT *without* COUNT(*) (CountlessPaginator)

Methodology
-----------
1. For each (method, page_depth) pair, perform one warm-up iteration
   (result discarded) to bring the SQLite page cache to a warm state.
2. Run ``iterations`` measured iterations using time.perf_counter().
3. Report statistics.median as the representative time.
4. Measure ``query_count`` using ``CaptureQueriesContext`` on a dedicated
   un-timed pass (accurate regardless of ``DEBUG`` setting), and set
   ``uses_count`` from the strategy's exact-count semantics.

Pre-flight navigation
---------------------
To benchmark page depth D, we must arrive at page D before timing starts.
For OFFSET/countless, the offset is computed arithmetically.
For cursor/keyset, we navigate D-1 pages forward without timing.

Known limitations (reported in every benchmark response)
---------------------------------------------------------
* SQLite page cache: results reflect warm-cache performance, not cold-start.
* Single-process, local-file measurement: no network or connection overhead.
* Python interpreter overhead is included in every measurement.
* Results are for relative comparison between methods, not absolute guarantees.
* OS scheduler jitter may affect individual measurements; median mitigates this.
* SQLite is single-writer; concurrent workloads are not modelled.
"""

from __future__ import annotations

import statistics
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from django.db import connection
from django.test.utils import CaptureQueriesContext

from pagination.models import Order
from pagination.paginator import CursorPaginator, OffsetPaginator
from querypilot.countless import CountlessPaginator
from querypilot.paginator import KeysetPaginator

VALID_DATASET_SIZES = (1000, 10000, 50000)
VALID_PAGE_SIZES = (10, 20, 50, 100)
MIN_ITERATIONS = 2
MAX_ITERATIONS = 20
DEFAULT_ITERATIONS = 5
DEFAULT_PAGE_DEPTHS = [1, 10, 50, 100]

STRATEGY_USES_COUNT: dict[str, bool] = {
    "offset": True,
    "cursor": False,
    "keyset": False,
    "countless": False,
}

LIMITATIONS = [
    "SQLite page cache warms up after the first query; results reflect warm-cache performance, "
    "not cold-start latency.",
    "Measurements are single-process, local-file on SQLite; no network, connection-pool, or "
    "PostgreSQL query-planner behaviour is modelled.",
    "Python interpreter overhead (function calls, object allocation) is included in every measurement.",
    "Results are for relative comparison between methods on this local dataset; not universal or "
    "cross-database performance guarantees.",
    "OS scheduler jitter may affect individual measurements; median over multiple iterations "
    "mitigates this but does not eliminate it.",
    "SQLite is single-writer; concurrent workloads are not modelled.",
    "Pre-flight cursor navigation for keyset/cursor methods is not counted in timing.",
    "Keyset benchmarks compound (created_at, id) ordering without a composite index in the demo "
    "schema, whereas offset/cursor/countless order by id; on PostgreSQL, OR-expanded multi-column "
    "predicates may use an Index Scan filter rather than a direct B-tree Index Cond seek.",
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
    method: str           # "offset" | "cursor" | "keyset" | "countless"
    page_depth: int
    median_time_ms: float
    min_time_ms: float
    max_time_ms: float
    query_count: int
    result_count: int
    uses_count: bool = False  # True when a COUNT(*) query was issued


@dataclass
class BenchmarkResult:
    results: list[MethodResult]
    limitations: list[str] = field(default_factory=lambda: list(LIMITATIONS))


class BenchmarkEngine:
    """
    Run timing benchmarks comparing OFFSET, cursor, keyset, and countless pagination.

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
    methods:
        List of method names to benchmark.  Valid values: "offset", "cursor",
        "keyset", "countless".  Defaults to ("offset", "cursor") to preserve
        backward compatibility with the original benchmark API contract.
    """

    DEFAULT_METHODS = ("offset", "cursor")
    ALL_METHODS = ("offset", "cursor", "keyset", "countless")

    def __init__(
        self,
        dataset_size: int,
        page_size: int = 20,
        page_depths: list[int] | None = None,
        iterations: int = DEFAULT_ITERATIONS,
        methods: list[str] | None = None,
    ) -> None:
        actual_count = Order.objects.count()
        if actual_count != dataset_size:
            raise DatasetMismatch(current_count=actual_count, requested=dataset_size)

        if page_size not in VALID_PAGE_SIZES:
            raise ValueError(f"page_size must be one of {VALID_PAGE_SIZES}, got {page_size!r}.")

        resolved_depths = list(page_depths) if page_depths is not None else list(DEFAULT_PAGE_DEPTHS)
        if not resolved_depths or any(
            isinstance(d, bool) or not isinstance(d, int) or d < 1 for d in resolved_depths
        ):
            raise ValueError("page_depths must be a non-empty list of integers >= 1.")

        if isinstance(iterations, bool) or not isinstance(iterations, int) or not (
            MIN_ITERATIONS <= iterations <= MAX_ITERATIONS
        ):
            raise ValueError(
                f"iterations must be between {MIN_ITERATIONS} and {MAX_ITERATIONS}, got {iterations!r}."
            )

        if methods is None:
            resolved_methods = list(self.DEFAULT_METHODS)
        else:
            if not methods:
                raise ValueError("methods must be a non-empty list.")
            invalid = [m for m in methods if m not in self.ALL_METHODS]
            if invalid:
                raise ValueError(f"Invalid benchmark method(s): {invalid!r}")
            resolved_methods = list(dict.fromkeys(methods))

        self.dataset_size = dataset_size
        self.page_size = page_size
        self.page_depths = resolved_depths
        self.iterations = iterations
        self.methods = resolved_methods
        self._queryset = Order.objects.all()

    def run(self) -> BenchmarkResult:
        results: list[MethodResult] = []

        _method_map = {
            "offset":    self._benchmark_offset,
            "cursor":    self._benchmark_cursor,
            "keyset":    self._benchmark_keyset,
            "countless": self._benchmark_countless,
        }

        for depth in self.page_depths:
            for method_name in self.methods:
                fn = _method_map[method_name]
                results.append(fn(depth))

        return BenchmarkResult(results=results)

    # ------------------------------------------------------------------
    # Shared measurement and cursor-navigation helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _get_cursor_for_depth(paginator: Any, depth: int) -> str | None:
        """Navigate forward to reach ``depth`` without timing."""
        if depth <= 1:
            return None
        cursor: str | None = None
        for _ in range(depth - 1):
            page = paginator.get_page(cursor=cursor, direction="next")
            cursor = page.next_cursor
            if cursor is None:
                break
        return cursor

    def _measure_strategy(
        self,
        method_name: str,
        page_depth: int,
        fetch_fn: Callable[[], Any],
    ) -> MethodResult:
        """Run warm-up, timed iterations, and an un-timed query-count pass."""
        # Warm-up (discarded)
        fetch_fn()

        times: list[float] = []
        for _ in range(self.iterations):
            t_start = time.perf_counter()
            fetch_fn()
            t_end = time.perf_counter()
            times.append((t_end - t_start) * 1000)

        with CaptureQueriesContext(connection) as ctx:
            page = fetch_fn()

        return MethodResult(
            method=method_name,
            page_depth=page_depth,
            median_time_ms=statistics.median(times),
            min_time_ms=min(times),
            max_time_ms=max(times),
            query_count=len(ctx),
            result_count=len(page.results),
            uses_count=STRATEGY_USES_COUNT[method_name],
        )

    # ------------------------------------------------------------------
    # Per-strategy entry points
    # ------------------------------------------------------------------

    def _benchmark_offset(self, page_depth: int) -> MethodResult:
        paginator = OffsetPaginator(self._queryset, page_size=self.page_size)
        return self._measure_strategy(
            "offset", page_depth, lambda: paginator.get_page(page_depth)
        )

    def _benchmark_cursor(self, page_depth: int) -> MethodResult:
        paginator = CursorPaginator(self._queryset, page_size=self.page_size)
        start_cursor = self._get_cursor_for_depth(paginator, page_depth)
        return self._measure_strategy(
            "cursor",
            page_depth,
            lambda: paginator.get_page(cursor=start_cursor, direction="next"),
        )

    def _benchmark_keyset(self, page_depth: int) -> MethodResult:
        paginator = KeysetPaginator(
            self._queryset.order_by("created_at", "id"),
            page_size=self.page_size,
        )
        start_cursor = self._get_cursor_for_depth(paginator, page_depth)
        return self._measure_strategy(
            "keyset",
            page_depth,
            lambda: paginator.get_page(cursor=start_cursor, direction="next"),
        )

    def _benchmark_countless(self, page_depth: int) -> MethodResult:
        paginator = CountlessPaginator(self._queryset, page_size=self.page_size)
        return self._measure_strategy(
            "countless", page_depth, lambda: paginator.get_page(page_depth)
        )
