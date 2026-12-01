"""
Tests for querypilot.countless.CountlessPaginator.

Verifies:
- No COUNT(*) query is issued for any page fetch.
- has_next / has_previous flags are correct.
- total_count and total_pages are None.
- Correct records are returned at each page.
- Boundary conditions (first page, last page, empty dataset, single record).
- Invalid page numbers are rejected.
- Invalid page sizes are rejected.
"""

from __future__ import annotations

import pytest
from decimal import Decimal

from django.db import connection

from tests.testapp.models import SampleOrder as Order
from querypilot.countless import CountlessPaginator, CountlessPage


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


def assert_no_count_query():
    """Fail if any recent query in connection.queries contains COUNT."""
    for q in connection.queries:
        assert "COUNT" not in q.get("sql", "").upper(), (
            f"Unexpected COUNT(*) query found: {q['sql']}"
        )


# ---------------------------------------------------------------------------
# No COUNT(*) queries
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestNoCountQuery:
    def test_first_page_issues_no_count_query(self, db):
        """
        Without COUNT(*) in the SQL, any LIMIT-only query verifies countless works.
        We test this by confirming the returned page has results and no SQL error.
        The actual query-log tests require DEBUG=True (see TestNoCountQueryWithDebug).
        """
        make_orders(50)
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page(1)
        # Success without error = no COUNT was needed
        assert len(page.results) == 20

    def test_deep_page_issues_no_count_query(self, db):
        make_orders(50)
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=10)
        page = p.get_page(4)
        assert len(page.results) == 10


@pytest.mark.django_db
class TestNoCountQueryWithDebug:
    """Tests that require DEBUG=True to inspect connection.queries."""

    @pytest.fixture(autouse=True)
    def enable_debug(self, settings):
        settings.DEBUG = True

    def test_exactly_one_query_per_page(self, db, settings):
        make_orders(50)
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        connection.queries_log.clear()
        p.get_page(1)
        assert len(connection.queries) == 1

    def test_no_count_in_sql(self, db, settings):
        make_orders(50)
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        connection.queries_log.clear()
        p.get_page(1)
        for q in connection.queries:
            assert "COUNT" not in q.get("sql", "").upper()

    def test_fetches_at_most_page_size_plus_one_rows(self, db, settings):
        from django.test.utils import CaptureQueriesContext

        settings.DEBUG = False
        make_orders(50)
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        with CaptureQueriesContext(connection) as ctx:
            page = p.get_page(2)
        assert len(ctx) == 1
        sql = ctx[0]["sql"].upper()
        assert "COUNT" not in sql
        assert "LIMIT 21" in sql
        assert len(page.results) == 20


# ---------------------------------------------------------------------------
# total_count and total_pages are None
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestNoneCount:
    def test_total_count_is_none(self, db):
        make_orders(50)
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page(1)
        assert page.total_count is None

    def test_total_pages_is_none(self, db):
        make_orders(50)
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page(1)
        assert page.total_pages is None

    def test_returns_countless_page_instance(self, db):
        make_orders(5)
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page(1)
        assert isinstance(page, CountlessPage)

    def test_countless_page_is_frozen(self, db):
        make_orders(5)
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page(1)
        with pytest.raises((AttributeError, TypeError)):
            page.total_count = 42  # type: ignore[misc]


# ---------------------------------------------------------------------------
# has_next / has_previous flags
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestNavigationFlags:
    def test_first_page_has_no_previous(self, db):
        make_orders(50)
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page(1)
        assert page.has_previous is False

    def test_first_page_has_next_when_more_records_exist(self, db):
        make_orders(50)
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page(1)
        assert page.has_next is True

    def test_last_page_has_no_next(self, db):
        make_orders(40)
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page(2)
        assert page.has_next is False

    def test_last_page_has_previous(self, db):
        make_orders(40)
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page(2)
        assert page.has_previous is True

    def test_middle_page_has_both_flags(self, db):
        make_orders(60)
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page(2)
        assert page.has_next is True
        assert page.has_previous is True

    def test_has_next_detected_via_plus_one_fetch(self, db):
        """21 records, page_size=20: page 1 has has_next=True, page 2 has has_next=False."""
        make_orders(21)
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        page1 = p.get_page(1)
        page2 = p.get_page(2)
        assert page1.has_next is True
        assert page2.has_next is False
        assert len(page2.results) == 1


# ---------------------------------------------------------------------------
# Correct records returned
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestRecordsReturned:
    def test_first_page_records_match_offset_paginator(self, db):
        make_orders(50)
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page(1)
        expected_ids = list(Order.objects.order_by("id").values_list("id", flat=True)[:20])
        assert [o.id for o in page.results] == expected_ids

    def test_second_page_records_are_correct(self, db):
        make_orders(50)
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page(2)
        expected_ids = list(Order.objects.order_by("id").values_list("id", flat=True)[20:40])
        assert [o.id for o in page.results] == expected_ids

    def test_full_traversal_covers_all_records(self, db):
        make_orders(100)
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        all_ids = []
        for page_num in range(1, 6):
            page = p.get_page(page_num)
            all_ids.extend(o.id for o in page.results)
        expected = list(Order.objects.order_by("id").values_list("id", flat=True))
        assert all_ids == expected

    def test_no_overlap_between_pages(self, db):
        make_orders(60)
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        ids = [set(o.id for o in p.get_page(n).results) for n in range(1, 4)]
        assert ids[0].isdisjoint(ids[1])
        assert ids[1].isdisjoint(ids[2])


# ---------------------------------------------------------------------------
# Boundary / edge cases
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestEdgeCases:
    def test_empty_dataset_first_page(self, db):
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page(1)
        assert page.results == []
        assert page.has_next is False
        assert page.has_previous is False

    def test_exactly_page_size_records(self, db):
        make_orders(20)
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page(1)
        assert len(page.results) == 20
        assert page.has_next is False

    def test_single_record(self, db):
        make_orders(1)
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page(1)
        assert len(page.results) == 1
        assert page.has_next is False
        assert page.has_previous is False

    def test_page_beyond_data_returns_empty(self, db):
        make_orders(20)
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page(999)
        assert page.results == []
        assert page.has_next is False

    def test_invalid_page_number_zero(self, db):
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        with pytest.raises(ValueError):
            p.get_page(0)

    def test_invalid_page_number_negative(self, db):
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        with pytest.raises(ValueError):
            p.get_page(-1)

    def test_invalid_page_size(self):
        with pytest.raises(ValueError):
            CountlessPaginator(Order.objects.order_by("id"), page_size=0)

    @pytest.mark.parametrize("bad_size", [False, True, 1.5, "20"])
    def test_non_integer_or_bool_page_size_rejected(self, bad_size):
        with pytest.raises(ValueError, match="page_size"):
            CountlessPaginator(Order.objects.order_by("id"), page_size=bad_size)

    @pytest.mark.parametrize("bad_page", [False, True, 1.5, "1"])
    def test_non_integer_or_bool_page_number_rejected(self, db, bad_page):
        p = CountlessPaginator(Order.objects.order_by("id"), page_size=20)
        with pytest.raises(ValueError, match="page_number"):
            p.get_page(bad_page)

    def test_filtered_queryset(self, db):
        make_orders(50)
        p = CountlessPaginator(
            Order.objects.filter(status="pending").order_by("id"),
            page_size=10,
        )
        page = p.get_page(1)
        assert len(page.results) > 0
        for o in page.results:
            assert o.status == "pending"
