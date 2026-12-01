"""
Views for QueryPilot.

All views are class-based.  API views return JsonResponse; the dashboard
returns a rendered template.

Input validation lives here; all pagination and benchmark logic is delegated
to paginator.py and benchmark.py respectively.
"""

from __future__ import annotations

import json
import logging
import traceback

from django.http import JsonResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from django.views.generic import TemplateView

from pagination.benchmark import (
    VALID_DATASET_SIZES,
    MAX_ITERATIONS,
    MIN_ITERATIONS,
    DEFAULT_ITERATIONS,
    DEFAULT_PAGE_DEPTHS,
    BenchmarkEngine,
    DatasetMismatch,
)
from pagination.models import Order
from pagination.paginator import BadCursor, CursorPaginator, OffsetPaginator, VALID_PAGE_SIZES
from querypilot.countless import CountlessPaginator
from querypilot.cursor import BadCursorToken, BadCursorValue
from querypilot.ordering import InvalidOrdering
from querypilot.paginator import KeysetPaginator
from querypilot.predicate import UnsupportedOrdering
from pagination.serializers import (
    serialize_benchmark_result,
    serialize_cursor_page,
    serialize_keyset_page,
    serialize_countless_page,
    serialize_offset_page,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _error(code: str, detail: str = "", status: int = 400) -> JsonResponse:
    body: dict = {"error": code}
    if detail:
        body["detail"] = detail
    return JsonResponse(body, status=status)


def _parse_json_body(request) -> tuple[dict | None, JsonResponse | None]:
    """Parse a JSON request body.  Returns (data, None) or (None, error_response)."""
    if not request.body:
        return {}, None
    try:
        data = json.loads(request.body)
        if not isinstance(data, dict):
            return None, _error("invalid_json", "Request body must be a JSON object.")
        return data, None
    except json.JSONDecodeError as exc:
        return None, _error("invalid_json", str(exc))


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

class DashboardView(TemplateView):
    template_name = "pagination/dashboard.html"

    def get_context_data(self, **kwargs) -> dict:
        ctx = super().get_context_data(**kwargs)
        ctx["order_count"] = Order.objects.count()
        return ctx


# ---------------------------------------------------------------------------
# OFFSET pagination API
# ---------------------------------------------------------------------------

class OffsetAPIView(View):
    """GET /api/orders/offset/?page=1&page_size=20"""

    def get(self, request) -> JsonResponse:
        # --- page ---
        try:
            page = int(request.GET.get("page", 1))
        except (TypeError, ValueError):
            return _error("invalid_page", "page must be an integer.")
        if page < 1:
            return _error("invalid_page", "page must be >= 1.")

        # --- page_size ---
        try:
            page_size = int(request.GET.get("page_size", 20))
        except (TypeError, ValueError):
            return _error("invalid_page_size", f"page_size must be one of {list(VALID_PAGE_SIZES)}.")
        if page_size not in VALID_PAGE_SIZES:
            return _error("invalid_page_size", f"page_size must be one of {list(VALID_PAGE_SIZES)}.")

        paginator = OffsetPaginator(Order.objects.all(), page_size=page_size)
        offset_page = paginator.get_page(page)
        return JsonResponse(serialize_offset_page(offset_page))


# ---------------------------------------------------------------------------
# Cursor pagination API
# ---------------------------------------------------------------------------

class CursorAPIView(View):
    """GET /api/orders/cursor/?cursor=<token>&direction=next&page_size=20"""

    def get(self, request) -> JsonResponse:
        cursor_token: str | None = request.GET.get("cursor") or None
        direction: str = request.GET.get("direction", "next")

        if direction not in ("next", "prev"):
            return _error("invalid_direction", "direction must be 'next' or 'prev'.")

        # --- page_size ---
        try:
            page_size = int(request.GET.get("page_size", 20))
        except (TypeError, ValueError):
            return _error("invalid_page_size", f"page_size must be one of {list(VALID_PAGE_SIZES)}.")
        if page_size not in VALID_PAGE_SIZES:
            return _error("invalid_page_size", f"page_size must be one of {list(VALID_PAGE_SIZES)}.")

        paginator = CursorPaginator(Order.objects.all(), page_size=page_size)
        try:
            cursor_page = paginator.get_page(cursor=cursor_token, direction=direction)
        except BadCursor:
            return _error("invalid_cursor")

        return JsonResponse(serialize_cursor_page(cursor_page))


# ---------------------------------------------------------------------------
# Data generation API
# ---------------------------------------------------------------------------

@method_decorator(csrf_exempt, name="dispatch")
class GenerateAPIView(View):
    """POST /api/data/generate/  body: {"count": N, "clear": bool}"""

    def post(self, request) -> JsonResponse:
        data, err = _parse_json_body(request)
        if err:
            return err

        # --- count ---
        count = data.get("count")
        if count is None:
            return _error("invalid_count", "count is required.")
        try:
            count = int(count)
        except (TypeError, ValueError):
            return _error("invalid_count", "count must be an integer.")
        if count not in VALID_DATASET_SIZES:
            return _error("invalid_count", f"count must be one of {list(VALID_DATASET_SIZES)}.")

        # --- clear ---
        clear = bool(data.get("clear", False))

        if clear:
            Order.objects.all().delete()

        # Bulk-create in batches of 1000.
        from pagination.management.commands.generate_orders import (
            _random_amount,
            _random_name,
            _random_status,
        )

        BATCH = 1000
        created = 0
        batch: list[Order] = []
        for _ in range(count):
            batch.append(
                Order(
                    customer_name=_random_name(),
                    total_amount=_random_amount(),
                    status=_random_status(),
                )
            )
            if len(batch) >= BATCH:
                Order.objects.bulk_create(batch)
                created += len(batch)
                batch = []
        if batch:
            Order.objects.bulk_create(batch)
            created += len(batch)

        total = Order.objects.count()
        return JsonResponse({"created": created, "total": total})


@method_decorator(csrf_exempt, name="dispatch")
class ClearAPIView(View):
    """DELETE /api/data/clear/"""

    def delete(self, request) -> JsonResponse:
        deleted, _ = Order.objects.all().delete()
        return JsonResponse({"deleted": deleted})


# ---------------------------------------------------------------------------
# Benchmark API
# ---------------------------------------------------------------------------

@method_decorator(csrf_exempt, name="dispatch")
class BenchmarkAPIView(View):
    """POST /api/benchmark/"""

    def post(self, request) -> JsonResponse:
        data, err = _parse_json_body(request)
        if err:
            return err

        # --- dataset_size ---
        dataset_size = data.get("dataset_size")
        if dataset_size is None:
            return _error("invalid_dataset_size", "dataset_size is required.")
        try:
            dataset_size = int(dataset_size)
        except (TypeError, ValueError):
            return _error("invalid_dataset_size", f"dataset_size must be one of {list(VALID_DATASET_SIZES)}.")
        if dataset_size not in VALID_DATASET_SIZES:
            return _error("invalid_dataset_size", f"dataset_size must be one of {list(VALID_DATASET_SIZES)}.")

        # --- page_size ---
        try:
            page_size = int(data.get("page_size", 20))
        except (TypeError, ValueError):
            return _error("invalid_page_size", f"page_size must be one of {list(VALID_PAGE_SIZES)}.")
        if page_size not in VALID_PAGE_SIZES:
            return _error("invalid_page_size", f"page_size must be one of {list(VALID_PAGE_SIZES)}.")

        # --- page_depths ---
        page_depths_raw = data.get("page_depths", DEFAULT_PAGE_DEPTHS)
        if not isinstance(page_depths_raw, list) or not page_depths_raw:
            return _error("invalid_page_depths", "page_depths must be a non-empty list of integers.")
        try:
            if any(isinstance(d, bool) for d in page_depths_raw):
                raise TypeError
            page_depths = [int(d) for d in page_depths_raw]
        except (TypeError, ValueError):
            return _error("invalid_page_depths", "page_depths must be a non-empty list of integers.")
        if any(d < 1 for d in page_depths):
            return _error("invalid_page_depths", "All page_depths must be >= 1.")

        # --- iterations ---
        try:
            iterations = int(data.get("iterations", DEFAULT_ITERATIONS))
        except (TypeError, ValueError):
            return _error("invalid_iterations", f"iterations must be between {MIN_ITERATIONS} and {MAX_ITERATIONS}.")
        if not (MIN_ITERATIONS <= iterations <= MAX_ITERATIONS):
            return _error(
                "invalid_iterations",
                f"iterations must be between {MIN_ITERATIONS} and {MAX_ITERATIONS}.",
            )

        # --- methods ---
        methods_raw = data.get("methods")
        if methods_raw is not None:
            if not isinstance(methods_raw, list) or not methods_raw:
                return _error("invalid_methods", "methods must be a non-empty list of strings.")
            for m in methods_raw:
                if not isinstance(m, str) or m not in BenchmarkEngine.ALL_METHODS:
                    return _error(
                        "invalid_methods",
                        f"Invalid method {m!r}. Valid values: {list(BenchmarkEngine.ALL_METHODS)}.",
                    )
            methods_raw = list(dict.fromkeys(methods_raw))

        # --- run benchmark ---
        try:
            engine = BenchmarkEngine(
                dataset_size=dataset_size,
                page_size=page_size,
                page_depths=page_depths,
                iterations=iterations,
                methods=methods_raw,
            )
        except DatasetMismatch as exc:
            return JsonResponse(
                {
                    "error": "dataset_mismatch",
                    "current_count": exc.current_count,
                    "requested": exc.requested,
                },
                status=409,
            )

        try:
            result = engine.run()
        except Exception:
            logger.error("Benchmark failed:\n%s", traceback.format_exc())
            return _error("internal_error", status=500)

        return JsonResponse(serialize_benchmark_result(result))


# ---------------------------------------------------------------------------
# Keyset pagination API  (uses querypilot.KeysetPaginator)
# ---------------------------------------------------------------------------

class KeysetAPIView(View):
    """
    GET /api/orders/keyset/

    Multi-column keyset pagination via the querypilot library.

    Query parameters
    ----------------
    cursor      : opaque signed token (absent → first page)
    direction   : "next" (default) | "prev"
    page_size   : one of 10, 20, 50, 100 (default 20)
    ordering    : "id" | "-id" | "created_at,id" | "-created_at,id" |
                  "-created_at,-id" | "created_at,-id"  (default "id")
    """

    _SUPPORTED_ORDERINGS: dict[str, list[str]] = {
        "id":              ["id"],
        "-id":             ["-id"],
        "created_at,id":   ["created_at", "id"],
        "-created_at,id":  ["-created_at", "id"],
        "-created_at,-id": ["-created_at", "-id"],
        "created_at,-id":  ["created_at", "-id"],
    }

    def get(self, request) -> JsonResponse:
        import time
        from django.db import connection

        cursor_token: str | None = request.GET.get("cursor") or None
        direction: str = request.GET.get("direction", "next")

        if direction not in ("next", "prev"):
            return _error("invalid_direction", "direction must be 'next' or 'prev'.")

        try:
            page_size = int(request.GET.get("page_size", 20))
        except (TypeError, ValueError):
            return _error("invalid_page_size", f"page_size must be one of {list(VALID_PAGE_SIZES)}.")
        if page_size not in VALID_PAGE_SIZES:
            return _error("invalid_page_size", f"page_size must be one of {list(VALID_PAGE_SIZES)}.")

        ordering_key = request.GET.get("ordering", "id")
        if ordering_key not in self._SUPPORTED_ORDERINGS:
            return _error(
                "invalid_ordering",
                f"ordering must be one of {list(self._SUPPORTED_ORDERINGS.keys())}.",
            )
        order_fields = self._SUPPORTED_ORDERINGS[ordering_key]
        queryset = Order.objects.order_by(*order_fields)

        try:
            paginator = KeysetPaginator(queryset, page_size=page_size)
        except (InvalidOrdering, UnsupportedOrdering) as exc:
            return _error("invalid_ordering", str(exc))

        before = len(connection.queries)
        t_start = time.perf_counter()
        try:
            keyset_page = paginator.get_page(cursor=cursor_token, direction=direction)
        except (BadCursorToken, BadCursorValue):
            return _error("invalid_cursor")
        except ValueError as exc:
            return _error("invalid_direction", str(exc))
        t_end = time.perf_counter()

        sql = connection.queries[-1].get("sql", "") if len(connection.queries) > before else ""
        execution_time_ms = (t_end - t_start) * 1000

        return JsonResponse(serialize_keyset_page(keyset_page, sql=sql, execution_time_ms=execution_time_ms))


# ---------------------------------------------------------------------------
# Count-free offset pagination API  (uses querypilot.CountlessPaginator)
# ---------------------------------------------------------------------------

class CountlessAPIView(View):
    """
    GET /api/orders/countless/

    OFFSET pagination that skips the COUNT(*) query.
    Returns has_next/has_previous but total_count and total_pages are null.

    Query parameters
    ----------------
    page      : 1-based page number (default 1)
    page_size : one of 10, 20, 50, 100 (default 20)
    """

    def get(self, request) -> JsonResponse:
        import time
        from django.db import connection

        try:
            page = int(request.GET.get("page", 1))
        except (TypeError, ValueError):
            return _error("invalid_page", "page must be an integer.")
        if page < 1:
            return _error("invalid_page", "page must be >= 1.")

        try:
            page_size = int(request.GET.get("page_size", 20))
        except (TypeError, ValueError):
            return _error("invalid_page_size", f"page_size must be one of {list(VALID_PAGE_SIZES)}.")
        if page_size not in VALID_PAGE_SIZES:
            return _error("invalid_page_size", f"page_size must be one of {list(VALID_PAGE_SIZES)}.")

        paginator = CountlessPaginator(Order.objects.all(), page_size=page_size)

        before = len(connection.queries)
        t_start = time.perf_counter()
        countless_page = paginator.get_page(page)
        t_end = time.perf_counter()

        sql = connection.queries[-1].get("sql", "") if len(connection.queries) > before else ""
        execution_time_ms = (t_end - t_start) * 1000

        return JsonResponse(
            serialize_countless_page(countless_page, sql=sql, execution_time_ms=execution_time_ms)
        )
