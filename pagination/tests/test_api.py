"""
Tests for all JSON API views.
"""

import json
from decimal import Decimal

import pytest

from pagination.models import Order


def post_json(client, url, data):
    return client.post(url, json.dumps(data), content_type="application/json")


def delete_json(client, url):
    return client.delete(url)


# ──────────────────────────────────────────────────────────────────────────
# OFFSET API
# ──────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestOffsetAPI:
    BASE = "/api/orders/offset/"

    def test_200_on_valid_request(self, client, orders_100):
        res = client.get(self.BASE)
        assert res.status_code == 200

    def test_response_has_required_fields(self, client, orders_100):
        res = client.get(self.BASE)
        data = res.json()
        for field in ("results", "page", "page_size", "total_count", "total_pages",
                      "has_next", "has_previous", "sql", "execution_time_ms"):
            assert field in data, f"Missing field: {field}"

    def test_default_page_size_is_20(self, client, orders_100):
        res = client.get(self.BASE)
        assert res.json()["page_size"] == 20

    def test_total_count_is_correct(self, client, orders_100):
        res = client.get(self.BASE)
        assert res.json()["total_count"] == 100

    def test_results_count_matches_page_size(self, client, orders_100):
        res = client.get(self.BASE)
        assert len(res.json()["results"]) == 20

    def test_page_param(self, client, orders_100):
        res = client.get(self.BASE + "?page=2")
        assert res.status_code == 200
        assert res.json()["page"] == 2

    def test_page_size_param(self, client, orders_100):
        res = client.get(self.BASE + "?page_size=10")
        assert res.status_code == 200
        assert len(res.json()["results"]) == 10

    def test_400_on_page_zero(self, client, orders_100):
        res = client.get(self.BASE + "?page=0")
        assert res.status_code == 400
        assert res.json()["error"] == "invalid_page"

    def test_400_on_negative_page(self, client, orders_100):
        res = client.get(self.BASE + "?page=-1")
        assert res.status_code == 400

    def test_400_on_invalid_page_size(self, client, orders_100):
        res = client.get(self.BASE + "?page_size=99")
        assert res.status_code == 400
        assert res.json()["error"] == "invalid_page_size"

    def test_400_on_non_integer_page(self, client, orders_100):
        res = client.get(self.BASE + "?page=abc")
        assert res.status_code == 400

    def test_200_empty_results_on_page_beyond_total(self, client, orders_100):
        res = client.get(self.BASE + "?page=999")
        assert res.status_code == 200
        assert res.json()["results"] == []

    def test_405_on_post(self, client, orders_100):
        res = post_json(client, self.BASE, {})
        assert res.status_code == 405

    def test_result_total_amount_is_string(self, client, orders_100):
        res = client.get(self.BASE)
        for order in res.json()["results"]:
            assert isinstance(order["total_amount"], str)

    def test_result_has_all_order_fields(self, client, orders_100):
        res = client.get(self.BASE)
        for order in res.json()["results"]:
            for field in ("id", "customer_name", "total_amount", "status", "created_at"):
                assert field in order

    def test_empty_dataset_returns_200(self, client, empty_db):
        res = client.get(self.BASE)
        assert res.status_code == 200
        assert res.json()["results"] == []
        assert res.json()["total_count"] == 0


# ──────────────────────────────────────────────────────────────────────────
# Cursor API
# ──────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestCursorAPI:
    BASE = "/api/orders/cursor/"

    def test_200_first_page(self, client, orders_100):
        res = client.get(self.BASE)
        assert res.status_code == 200

    def test_response_has_required_fields(self, client, orders_100):
        res = client.get(self.BASE)
        data = res.json()
        for field in ("results", "next_cursor", "previous_cursor", "page_size",
                      "has_next", "has_previous", "sql", "execution_time_ms"):
            assert field in data, f"Missing field: {field}"

    def test_first_page_previous_cursor_is_null(self, client, orders_100):
        res = client.get(self.BASE)
        assert res.json()["previous_cursor"] is None

    def test_first_page_has_next(self, client, orders_100):
        res = client.get(self.BASE)
        assert res.json()["has_next"] is True

    def test_400_on_tampered_cursor(self, client, orders_100):
        res = client.get(self.BASE + "?cursor=totally-invalid-token")
        assert res.status_code == 400
        assert res.json()["error"] == "invalid_cursor"

    def test_400_on_invalid_page_size(self, client, orders_100):
        res = client.get(self.BASE + "?page_size=99")
        assert res.status_code == 400
        assert res.json()["error"] == "invalid_page_size"

    def test_200_empty_dataset(self, client, empty_db):
        res = client.get(self.BASE)
        assert res.status_code == 200
        data = res.json()
        assert data["results"] == []
        assert data["next_cursor"] is None
        assert data["previous_cursor"] is None

    def test_next_cursor_navigates_forward(self, client, orders_100):
        res1 = client.get(self.BASE)
        next_cursor = res1.json()["next_cursor"]
        assert next_cursor is not None
        res2 = client.get(f"{self.BASE}?cursor={next_cursor}&direction=next")
        assert res2.status_code == 200
        ids1 = {o["id"] for o in res1.json()["results"]}
        ids2 = {o["id"] for o in res2.json()["results"]}
        assert ids1.isdisjoint(ids2)

    def test_405_on_post(self, client, orders_100):
        res = post_json(client, self.BASE, {})
        assert res.status_code == 405

    def test_result_total_amount_is_string(self, client, orders_100):
        res = client.get(self.BASE)
        for order in res.json()["results"]:
            assert isinstance(order["total_amount"], str)


# ──────────────────────────────────────────────────────────────────────────
# Data generation API
# ──────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestGenerateAPI:
    URL = "/api/data/generate/"

    def test_200_with_valid_count(self, client, db):
        res = post_json(client, self.URL, {"count": 1000, "clear": True})
        assert res.status_code == 200

    def test_created_count_matches_request(self, client, db):
        res = post_json(client, self.URL, {"count": 1000, "clear": True})
        data = res.json()
        assert data["created"] == 1000
        assert data["total"] == 1000

    def test_clear_flag_removes_existing_rows(self, client, orders_100):
        res = post_json(client, self.URL, {"count": 1000, "clear": True})
        assert res.json()["total"] == 1000

    def test_without_clear_appends(self, client, orders_100):
        res = post_json(client, self.URL, {"count": 1000, "clear": False})
        assert res.json()["total"] == 1100

    def test_400_on_invalid_count(self, client, db):
        res = post_json(client, self.URL, {"count": 9999})
        assert res.status_code == 400
        assert res.json()["error"] == "invalid_count"

    def test_400_on_missing_count(self, client, db):
        res = post_json(client, self.URL, {})
        assert res.status_code == 400

    def test_400_on_non_integer_count(self, client, db):
        res = post_json(client, self.URL, {"count": "lots"})
        assert res.status_code == 400

    def test_response_has_required_fields(self, client, db):
        res = post_json(client, self.URL, {"count": 1000, "clear": True})
        data = res.json()
        assert "created" in data
        assert "total" in data


# ──────────────────────────────────────────────────────────────────────────
# Clear API
# ──────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestClearAPI:
    URL = "/api/data/clear/"

    def test_200_with_correct_deleted_count(self, client, orders_100):
        res = delete_json(client, self.URL)
        assert res.status_code == 200
        assert res.json()["deleted"] == 100

    def test_database_is_empty_after_clear(self, client, orders_100):
        delete_json(client, self.URL)
        assert Order.objects.count() == 0

    def test_clear_on_empty_db_returns_zero(self, client, empty_db):
        res = delete_json(client, self.URL)
        assert res.status_code == 200
        assert res.json()["deleted"] == 0

    def test_response_has_deleted_field(self, client, orders_100):
        res = delete_json(client, self.URL)
        assert "deleted" in res.json()


# ──────────────────────────────────────────────────────────────────────────
# Benchmark API
# ──────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestBenchmarkAPI:
    URL = "/api/benchmark/"

    def test_200_with_valid_params(self, client, orders_1000):
        res = post_json(client, self.URL, {
            "dataset_size": 1000,
            "page_size": 20,
            "page_depths": [1, 5],
            "iterations": 2,
        })
        assert res.status_code == 200

    def test_results_contains_correct_number_of_entries(self, client, orders_1000):
        res = post_json(client, self.URL, {
            "dataset_size": 1000,
            "page_size": 20,
            "page_depths": [1, 5],
            "iterations": 2,
        })
        # 2 depths × 2 methods = 4 entries
        assert len(res.json()["results"]) == 4

    def test_all_median_times_are_positive(self, client, orders_1000):
        res = post_json(client, self.URL, {
            "dataset_size": 1000,
            "page_size": 20,
            "page_depths": [1],
            "iterations": 2,
        })
        for r in res.json()["results"]:
            assert r["median_time_ms"] > 0

    def test_limitations_list_is_non_empty(self, client, orders_1000):
        res = post_json(client, self.URL, {
            "dataset_size": 1000,
            "page_size": 20,
            "page_depths": [1],
            "iterations": 2,
        })
        assert len(res.json()["limitations"]) > 0

    def test_result_has_required_fields(self, client, orders_1000):
        res = post_json(client, self.URL, {
            "dataset_size": 1000,
            "page_size": 20,
            "page_depths": [1],
            "iterations": 2,
        })
        for r in res.json()["results"]:
            for f in ("method", "page_depth", "median_time_ms", "min_time_ms",
                      "max_time_ms", "query_count", "result_count"):
                assert f in r, f"Missing field: {f}"

    def test_400_on_invalid_iterations(self, client, orders_1000):
        res = post_json(client, self.URL, {
            "dataset_size": 1000,
            "page_size": 20,
            "page_depths": [1],
            "iterations": 25,
        })
        assert res.status_code == 400
        assert res.json()["error"] == "invalid_iterations"

    def test_400_on_iterations_too_low(self, client, orders_1000):
        res = post_json(client, self.URL, {
            "dataset_size": 1000,
            "page_size": 20,
            "page_depths": [1],
            "iterations": 1,
        })
        assert res.status_code == 400

    def test_400_on_invalid_dataset_size(self, client, orders_1000):
        res = post_json(client, self.URL, {
            "dataset_size": 9999,
            "page_size": 20,
            "page_depths": [1],
            "iterations": 2,
        })
        assert res.status_code == 400
        assert res.json()["error"] == "invalid_dataset_size"

    def test_409_on_dataset_mismatch(self, client, orders_100):
        res = post_json(client, self.URL, {
            "dataset_size": 1000,
            "page_size": 20,
            "page_depths": [1],
            "iterations": 2,
        })
        assert res.status_code == 409
        data = res.json()
        assert data["error"] == "dataset_mismatch"
        assert "current_count" in data
        assert "requested" in data

    def test_400_on_invalid_page_size(self, client, orders_1000):
        res = post_json(client, self.URL, {
            "dataset_size": 1000,
            "page_size": 99,
            "page_depths": [1],
            "iterations": 2,
        })
        assert res.status_code == 400

    def test_400_on_missing_dataset_size(self, client, orders_1000):
        res = post_json(client, self.URL, {"page_depths": [1], "iterations": 2})
        assert res.status_code == 400

    def test_methods_are_offset_and_cursor(self, client, orders_1000):
        res = post_json(client, self.URL, {
            "dataset_size": 1000,
            "page_size": 20,
            "page_depths": [1],
            "iterations": 2,
        })
        methods = {r["method"] for r in res.json()["results"]}
        assert methods == {"offset", "cursor"}

    def test_405_on_get(self, client, orders_1000):
        res = client.get(self.URL)
        assert res.status_code == 405


# ──────────────────────────────────────────────────────────────────────────
# Dashboard
# ──────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestDashboard:
    def test_200_on_get(self, client, db):
        res = client.get("/")
        assert res.status_code == 200

    def test_contains_order_count(self, client, orders_100):
        res = client.get("/")
        assert b"100" in res.content

    def test_uses_correct_template(self, client, db):
        res = client.get("/")
        assert "pagination/dashboard.html" in [t.name for t in res.templates]
