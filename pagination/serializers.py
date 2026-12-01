"""
Plain-function serialisers that convert model instances and result objects
to JSON-safe dicts.  No DRF dependency.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pagination.models import Order
    from pagination.paginator import CursorPage, OffsetPage
    from pagination.benchmark import BenchmarkResult
    from querypilot.pages import KeysetPage
    from querypilot.countless import CountlessPage


def serialize_order(order: "Order") -> dict:
    """Convert an Order instance to a JSON-safe dict."""
    return {
        "id": order.id,
        "customer_name": order.customer_name,
        # Decimal is not JSON-serialisable; use str to preserve precision.
        "total_amount": str(order.total_amount),
        "status": order.status,
        "created_at": order.created_at.isoformat(),
    }


def serialize_offset_page(page: "OffsetPage") -> dict:
    """Convert an OffsetPage dataclass to a JSON-safe dict."""
    return {
        "results": [serialize_order(o) for o in page.results],
        "page": page.page,
        "page_size": page.page_size,
        "total_count": page.total_count,
        "total_pages": page.total_pages,
        "has_next": page.has_next,
        "has_previous": page.has_previous,
        "sql": page.sql,
        "execution_time_ms": round(page.execution_time_ms, 4),
    }


def serialize_cursor_page(page: "CursorPage") -> dict:
    """Convert a CursorPage dataclass to a JSON-safe dict."""
    return {
        "results": [serialize_order(o) for o in page.results],
        "next_cursor": page.next_cursor,
        "previous_cursor": page.previous_cursor,
        "page_size": page.page_size,
        "has_next": page.has_next,
        "has_previous": page.has_previous,
        "sql": page.sql,
        "execution_time_ms": round(page.execution_time_ms, 4),
    }


def serialize_benchmark_result(result: "BenchmarkResult") -> dict:
    """Convert a BenchmarkResult to a JSON-safe dict."""
    return {
        "results": [
            {
                "method": r.method,
                "page_depth": r.page_depth,
                "median_time_ms": round(r.median_time_ms, 4),
                "min_time_ms": round(r.min_time_ms, 4),
                "max_time_ms": round(r.max_time_ms, 4),
                "query_count": r.query_count,
                "result_count": r.result_count,
                "uses_count": getattr(r, "uses_count", False),
            }
            for r in result.results
        ],
        "limitations": result.limitations,
    }


def serialize_keyset_page(page: "KeysetPage", sql: str = "", execution_time_ms: float = 0.0) -> dict:
    """Convert a KeysetPage (from querypilot library) to a JSON-safe dict."""
    return {
        "results": [serialize_order(o) for o in page.results],
        "next_cursor": page.next_cursor,
        "previous_cursor": page.previous_cursor,
        "page_size": page.page_size,
        "has_next": page.has_next,
        "has_previous": page.has_previous,
        "sql": sql,
        "execution_time_ms": round(execution_time_ms, 4),
    }


def serialize_countless_page(page: "CountlessPage", sql: str = "", execution_time_ms: float = 0.0) -> dict:
    """Convert a CountlessPage (from querypilot library) to a JSON-safe dict."""
    return {
        "results": [serialize_order(o) for o in page.results],
        "page": page.page,
        "page_size": page.page_size,
        "has_next": page.has_next,
        "has_previous": page.has_previous,
        "total_count": None,
        "total_pages": None,
        "sql": sql,
        "execution_time_ms": round(execution_time_ms, 4),
    }
