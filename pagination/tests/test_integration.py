"""
Phase 3 integration and regression tests.

Covers:
- API endpoints for new keyset and countless views.
- Forward, backward, and roundtrip navigation.
- No duplicates or skipped records on unchanged datasets.
- Mixed ordering navigation.
- Invalid cursors via HTTP.
- Filtered queryset pagination via API.
- Count-free operation (no COUNT in SQL).
- Exact-count operation (COUNT present for offset).
- Benchmark query counts.
"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from django.db import connection

from pagination.models import Order
from querypilot.countless import CountlessPaginator
from querypilot.paginator import KeysetPaginator


def post_json(client, url, data):
    return client.post(url, json.dumps(data), content_type="application/json")


def make_orders(n: int) -> list[Order]:
    orders = [
        Order(
            customer_name=f"Customer {i}",
            total_amount=Decimal(f"{(i % 100) + 1}.00"),
            status=["pending", "processing", "completed", "cancelled"][i % 4],
        )
        for i in range(n)
    ]
    return Order.objects.bulk_create(orders)


# ---------------------------------------------------------------------------
# Keyset API endpoint
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestKeysetAPIEndpoint:
    BASE = "/api/orders/keyset/"

    def test_200_on_valid_first_page(self, client, db):
        make_orders(50)
        res = client.get(self.BASE)
        assert res.status_code == 200

    def test_response_has_required_fields(self, client, db):
        make_orders(50)
        res = client.get(self.BASE)
        data = res.json()
        for f in ("results", "next_cursor", "previous_cursor", "page_size",
                  "has_next", "has_previous", "sql", "execution_time_ms"):
            assert f in data, f"Missing field: {f}"

    def test_first_page_no_previous_cursor(self, client, db):
        make_orders(50)
        res = client.get(self.BASE)
        assert res.json()["previous_cursor"] is None

    def test_first_page_has_next(self, client, db):
        make_orders(50)
        res = client.get(self.BASE)
        assert res.json()["has_next"] is True

    def test_next_cursor_navigates_forward(self, client, db):
        make_orders(50)
        res1 = client.get(self.BASE)
        next_cursor = res1.json()["next_cursor"]
        assert next_cursor is not None
        res2 = client.get(f"{self.BASE}?cursor={next_cursor}&direction=next")
        assert res2.status_code == 200
        ids1 = {o["id"] for o in res1.json()["results"]}
        ids2 = {o["id"] for o in res2.json()["results"]}
        assert ids1.isdisjoint(ids2)

    def test_previous_cursor_navigates_back(self, client, db):
        make_orders(60)
        res1 = client.get(self.BASE)
        res2 = client.get(f"{self.BASE}?cursor={res1.json()['next_cursor']}&direction=next")
        prev_cursor = res2.json()["previous_cursor"]
        assert prev_cursor is not None
        res_back = client.get(f"{self.BASE}?cursor={prev_cursor}&direction=prev")
        assert res_back.status_code == 200
        ids1 = [o["id"] for o in res1.json()["results"]]
        ids_back = [o["id"] for o in res_back.json()["results"]]
        assert ids1 == ids_back

    def test_400_on_tampered_cursor(self, client, db):
        make_orders(50)
        res = client.get(f"{self.BASE}?cursor=garbage-not-a-valid-token")
        assert res.status_code == 400
        assert res.json()["error"] == "invalid_cursor"

    def test_400_on_invalid_page_size(self, client, db):
        make_orders(50)
        res = client.get(f"{self.BASE}?page_size=99")
        assert res.status_code == 400
        assert res.json()["error"] == "invalid_page_size"

    def test_400_on_invalid_ordering(self, client, db):
        make_orders(50)
        res = client.get(f"{self.BASE}?ordering=not_valid")
        assert res.status_code == 400
        assert res.json()["error"] == "invalid_ordering"

    def test_empty_dataset_returns_200(self, client, db):
        res = client.get(self.BASE)
        assert res.status_code == 200
        data = res.json()
        assert data["results"] == []
        assert data["next_cursor"] is None

    def test_405_on_post(self, client, db):
        res = post_json(client, self.BASE, {})
        assert res.status_code == 405

    def test_all_orderings_work(self, client, db):
        make_orders(30)
        orderings = ["id", "-id", "created_at,id", "-created_at,id",
                     "-created_at,-id", "created_at,-id"]
        for o in orderings:
            res = client.get(f"{self.BASE}?ordering={o}")
            assert res.status_code == 200, f"ordering={o} returned {res.status_code}"
            assert len(res.json()["results"]) > 0

    def test_full_forward_traversal_no_duplicates(self, client, db):
        make_orders(60)
        all_ids = []
        cursor = None
        while True:
            url = self.BASE + "?page_size=20"
            if cursor:
                url += f"&cursor={cursor}&direction=next"
            res = client.get(url)
            assert res.status_code == 200
            data = res.json()
            all_ids.extend(o["id"] for o in data["results"])
            if not data["has_next"]:
                break
            cursor = data["next_cursor"]
        assert len(all_ids) == 60
        assert len(all_ids) == len(set(all_ids))

    def test_result_total_amount_is_string(self, client, db):
        make_orders(5)
        res = client.get(self.BASE)
        for order in res.json()["results"]:
            assert isinstance(order["total_amount"], str)

    def test_backward_then_forward_api_roundtrip(self, client, db):
        make_orders(60)
        for ordering in ("id", "created_at,-id"):
            r1 = client.get(f"{self.BASE}?page_size=20&ordering={ordering}").json()
            r2 = client.get(
                f"{self.BASE}?page_size=20&ordering={ordering}&cursor={r1['next_cursor']}&direction=next"
            ).json()
            r1_back = client.get(
                f"{self.BASE}?page_size=20&ordering={ordering}&cursor={r2['previous_cursor']}&direction=prev"
            ).json()
            assert [o["id"] for o in r1_back["results"]] == [o["id"] for o in r1["results"]]
            r2_again = client.get(
                f"{self.BASE}?page_size=20&ordering={ordering}&cursor={r1_back['next_cursor']}&direction=next"
            ).json()
            assert [o["id"] for o in r2_again["results"]] == [o["id"] for o in r2["results"]]

    def test_400_on_incompatible_ordering_cursor(self, client, db):
        make_orders(30)
        r1 = client.get(f"{self.BASE}?ordering=id").json()
        res = client.get(f"{self.BASE}?ordering=created_at,id&cursor={r1['next_cursor']}")
        assert res.status_code == 400
        assert res.json()["error"] == "invalid_cursor"

    def test_400_on_invalid_direction(self, client, db):
        make_orders(10)
        res = client.get(f"{self.BASE}?direction=sideways")
        assert res.status_code == 400
        assert res.json()["error"] == "invalid_direction"


# ---------------------------------------------------------------------------
# Countless API endpoint
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestCountlessAPIEndpoint:
    BASE = "/api/orders/countless/"

    def test_200_on_valid_request(self, client, db):
        make_orders(50)
        res = client.get(self.BASE)
        assert res.status_code == 200

    def test_response_has_required_fields(self, client, db):
        make_orders(50)
        res = client.get(self.BASE)
        data = res.json()
        for f in ("results", "page", "page_size", "has_next", "has_previous",
                  "total_count", "total_pages", "sql", "execution_time_ms"):
            assert f in data, f"Missing field: {f}"

    def test_total_count_is_null(self, client, db):
        make_orders(50)
        res = client.get(self.BASE)
        assert res.json()["total_count"] is None

    def test_total_pages_is_null(self, client, db):
        make_orders(50)
        res = client.get(self.BASE)
        assert res.json()["total_pages"] is None

    def test_has_next_true_when_more_records(self, client, db):
        make_orders(50)
        res = client.get(self.BASE)
        assert res.json()["has_next"] is True

    def test_first_page_no_previous(self, client, db):
        make_orders(50)
        res = client.get(self.BASE)
        assert res.json()["has_previous"] is False

    def test_400_on_page_zero(self, client, db):
        make_orders(50)
        res = client.get(f"{self.BASE}?page=0")
        assert res.status_code == 400

    def test_400_on_invalid_page_size(self, client, db):
        make_orders(50)
        res = client.get(f"{self.BASE}?page_size=99")
        assert res.status_code == 400

    def test_200_empty_results_on_page_beyond_data(self, client, db):
        make_orders(20)
        res = client.get(f"{self.BASE}?page=999")
        assert res.status_code == 200
        assert res.json()["results"] == []

    def test_empty_dataset_returns_200(self, client, db):
        res = client.get(self.BASE)
        assert res.status_code == 200
        assert res.json()["results"] == []

    def test_405_on_post(self, client, db):
        res = post_json(client, self.BASE, {})
        assert res.status_code == 405

    def test_records_are_correct(self, client, db):
        make_orders(50)
        res = client.get(f"{self.BASE}?page=2&page_size=20")
        expected_ids = list(
            Order.objects.order_by("id").values_list("id", flat=True)[20:40]
        )
        returned_ids = [o["id"] for o in res.json()["results"]]
        assert returned_ids == expected_ids


# ---------------------------------------------------------------------------
# Count-free vs count-using correctness
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestCountFreeVsCountUsing:
    """Tests that verify behavioral differences; query-log tests require DEBUG=True."""

    @pytest.fixture(autouse=True)
    def enable_debug(self, settings):
        settings.DEBUG = True

    def test_countless_issues_no_count_query(self, db):
        make_orders(50)
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        connection.queries_log.clear()
        p.get_page(1)
        for q in connection.queries:
            assert "COUNT" not in q.get("sql", "").upper(), (
                f"Unexpected COUNT query: {q['sql']}"
            )

    def test_offset_issues_count_query(self, db):
        make_orders(50)
        from pagination.paginator import OffsetPaginator
        p = OffsetPaginator(Order.objects.all(), page_size=20)
        connection.queries_log.clear()
        p.get_page(1)
        count_queries = [
            q for q in connection.queries
            if "COUNT" in q.get("sql", "").upper()
        ]
        assert len(count_queries) >= 1, "OffsetPaginator should have issued a COUNT query"

    def test_keyset_issues_no_count_query(self, db):
        make_orders(50)
        p = KeysetPaginator(Order.objects.order_by("id"), page_size=20)
        connection.queries_log.clear()
        p.get_page()
        for q in connection.queries:
            assert "COUNT" not in q.get("sql", "").upper(), (
                f"Unexpected COUNT query: {q['sql']}"
            )

    def test_countless_query_count_is_one(self, db):
        make_orders(50)
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        connection.queries_log.clear()
        p.get_page(2)
        assert len(connection.queries) == 1

    def test_offset_query_count_is_two(self, db):
        """OffsetPaginator issues COUNT + SELECT = 2 queries."""
        make_orders(50)
        from pagination.paginator import OffsetPaginator
        p = OffsetPaginator(Order.objects.all(), page_size=20)
        connection.queries_log.clear()
        p.get_page(1)
        assert len(connection.queries) == 2


# ---------------------------------------------------------------------------
# Navigation correctness — forward, backward, roundtrip
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestNavigationCorrectness:
    def test_forward_traversal_no_duplicates_keyset(self, db):
        make_orders(100)
        p = KeysetPaginator(Order.objects.order_by("created_at", "id"), page_size=20)
        all_ids = []
        cursor = None
        while True:
            page = p.get_page(cursor=cursor)
            all_ids.extend(o.id for o in page.results)
            if not page.has_next:
                break
            cursor = page.next_cursor
        assert len(all_ids) == 100
        assert len(all_ids) == len(set(all_ids))

    def test_backward_then_forward_roundtrip(self, db):
        make_orders(60)
        p = KeysetPaginator(Order.objects.order_by("id"), page_size=20)
        page1 = p.get_page()
        page2 = p.get_page(cursor=page1.next_cursor)
        page1_back = p.get_page(cursor=page2.previous_cursor, direction="prev")
        assert [o.id for o in page1.results] == [o.id for o in page1_back.results]

    def test_mixed_ordering_no_skips(self, db):
        make_orders(60)
        p = KeysetPaginator(Order.objects.order_by("-created_at", "id"), page_size=20)
        all_ids = []
        cursor = None
        while True:
            page = p.get_page(cursor=cursor)
            all_ids.extend(o.id for o in page.results)
            if not page.has_next:
                break
            cursor = page.next_cursor
        assert len(all_ids) == 60
        assert len(all_ids) == len(set(all_ids))

    def test_duplicate_leading_field_no_skips(self, db):
        """status has 4 values cycling over 60 rows — many duplicates."""
        make_orders(60)
        p = KeysetPaginator(Order.objects.order_by("status", "id"), page_size=10)
        all_ids = []
        cursor = None
        while True:
            page = p.get_page(cursor=cursor)
            all_ids.extend(o.id for o in page.results)
            if not page.has_next:
                break
            cursor = page.next_cursor
        assert len(all_ids) == 60
        assert len(all_ids) == len(set(all_ids))

    def test_filtered_queryset_keyset_no_skips(self, db):
        make_orders(80)
        qs = Order.objects.filter(status="pending").order_by("id")
        p = KeysetPaginator(qs, page_size=10)
        all_ids = []
        cursor = None
        while True:
            page = p.get_page(cursor=cursor)
            all_ids.extend(o.id for o in page.results)
            if not page.has_next:
                break
            cursor = page.next_cursor
        expected = list(
            Order.objects.filter(status="pending").order_by("id").values_list("id", flat=True)
        )
        assert all_ids == expected

    def test_countless_full_traversal_no_missing_records(self, db):
        make_orders(60)
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        all_ids = []
        for page_num in range(1, 4):
            page = p.get_page(page_num)
            all_ids.extend(o.id for o in page.results)
        expected = list(Order.objects.order_by("id").values_list("id", flat=True))
        assert all_ids == expected


# ---------------------------------------------------------------------------
# Benchmark correctness
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestBenchmarkWithNewMethods:
    def test_benchmark_keyset_method_produces_result(self, db):
        make_orders(1000)
        from pagination.benchmark import BenchmarkEngine
        engine = BenchmarkEngine(
            dataset_size=1000,
            page_size=20,
            page_depths=[1],
            iterations=2,
            methods=["keyset"],
        )
        result = engine.run()
        assert len(result.results) == 1
        assert result.results[0].method == "keyset"
        assert result.results[0].median_time_ms > 0

    def test_benchmark_countless_method_produces_result(self, db):
        make_orders(1000)
        from pagination.benchmark import BenchmarkEngine
        engine = BenchmarkEngine(
            dataset_size=1000,
            page_size=20,
            page_depths=[1],
            iterations=2,
            methods=["countless"],
        )
        result = engine.run()
        assert len(result.results) == 1
        assert result.results[0].method == "countless"
        assert result.results[0].median_time_ms > 0

    def test_offset_uses_count_true(self, db, settings):
        settings.DEBUG = True
        make_orders(1000)
        from pagination.benchmark import BenchmarkEngine
        engine = BenchmarkEngine(
            dataset_size=1000, page_size=20, page_depths=[1], iterations=2,
            methods=["offset"],
        )
        result = engine.run()
        assert result.results[0].uses_count is True

    def test_countless_uses_count_false(self, db, settings):
        settings.DEBUG = True
        make_orders(1000)
        from pagination.benchmark import BenchmarkEngine
        engine = BenchmarkEngine(
            dataset_size=1000, page_size=20, page_depths=[1], iterations=2,
            methods=["countless"],
        )
        result = engine.run()
        assert result.results[0].uses_count is False

    def test_keyset_uses_count_false(self, db, settings):
        settings.DEBUG = True
        make_orders(1000)
        from pagination.benchmark import BenchmarkEngine
        engine = BenchmarkEngine(
            dataset_size=1000, page_size=20, page_depths=[1], iterations=2,
            methods=["keyset"],
        )
        result = engine.run()
        assert result.results[0].uses_count is False

    def test_benchmark_api_accepts_methods_param(self, client, db):
        make_orders(1000)
        res = post_json(client, "/api/benchmark/", {
            "dataset_size": 1000,
            "page_size": 20,
            "page_depths": [1],
            "iterations": 2,
            "methods": ["offset", "countless"],
        })
        assert res.status_code == 200
        methods = {r["method"] for r in res.json()["results"]}
        assert methods == {"offset", "countless"}

    def test_benchmark_api_uses_count_field_present(self, client, db):
        make_orders(1000)
        res = post_json(client, "/api/benchmark/", {
            "dataset_size": 1000,
            "page_size": 20,
            "page_depths": [1],
            "iterations": 2,
            "methods": ["offset", "countless"],
        })
        for r in res.json()["results"]:
            assert "uses_count" in r

    def test_benchmark_api_all_four_methods(self, client, db):
        make_orders(1000)
        res = post_json(client, "/api/benchmark/", {
            "dataset_size": 1000,
            "page_size": 20,
            "page_depths": [1],
            "iterations": 2,
            "methods": ["offset", "cursor", "keyset", "countless"],
        })
        assert res.status_code == 200
        assert len(res.json()["results"]) == 4

    def test_benchmark_api_invalid_method_rejected(self, client, db):
        make_orders(1000)
        res = post_json(client, "/api/benchmark/", {
            "dataset_size": 1000,
            "page_size": 20,
            "page_depths": [1],
            "iterations": 2,
            "methods": ["offset", "invalidmethod"],
        })
        assert res.status_code == 400

    def test_benchmark_api_empty_methods_rejected(self, client, db):
        make_orders(1000)
        res = post_json(client, "/api/benchmark/", {
            "dataset_size": 1000,
            "page_size": 20,
            "page_depths": [1],
            "iterations": 2,
            "methods": [],
        })
        assert res.status_code == 400
        assert res.json()["error"] == "invalid_methods"

    def test_all_four_strategies_metadata_accurate_with_debug_false(self, db, settings):
        settings.DEBUG = False
        make_orders(1000)
        from pagination.benchmark import BenchmarkEngine
        engine = BenchmarkEngine(
            dataset_size=1000,
            page_size=20,
            page_depths=[1, 10],
            iterations=2,
            methods=["offset", "cursor", "keyset", "countless"],
        )
        result = engine.run()
        assert len(result.results) == 8
        for r in result.results:
            if r.method == "offset":
                assert r.uses_count is True
                assert r.query_count == 2
            else:
                assert r.uses_count is False
                assert r.query_count == 1

    def test_dashboard_renders_all_four_strategies_and_selectors(self, client, db):
        res = client.get("/")
        assert res.status_code == 200
        html = res.content.decode()
        for btn_id in ("btn-method-offset", "btn-method-cursor", "btn-method-keyset", "btn-method-countless"):
            assert btn_id in html
        for method in ("offset", "cursor", "keyset", "countless"):
            assert f'name="bench-method" value="{method}"' in html

    def test_dashboard_renders_redesigned_views_and_controls(self, client, db):
        res = client.get("/")
        assert res.status_code == 200
        html = res.content.decode()
        for el_id in (
            "app-sidebar",
            "btn-theme-toggle",
            "view-overview",
            "view-benchmark",
            "view-docs",
            "view-about",
            "keyset-ordering-select",
            "benchmark-chart",
            "benchmark-query-chart",
            "btn-chart-bar",
            "btn-chart-line",
        ):
            assert el_id in html
        assert 'name="bench-depth"' in html
