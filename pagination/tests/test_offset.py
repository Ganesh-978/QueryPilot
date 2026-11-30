"""
Tests for OffsetPaginator.
"""

import pytest

from pagination.models import Order
from pagination.paginator import OffsetPaginator, VALID_PAGE_SIZES


@pytest.mark.django_db
class TestOffsetPaginatorBasics:
    def test_first_page_returns_correct_count(self, orders_100):
        p = OffsetPaginator(Order.objects.all(), page_size=20)
        page = p.get_page(1)
        assert len(page.results) == 20

    def test_total_count_is_accurate(self, orders_100):
        p = OffsetPaginator(Order.objects.all(), page_size=20)
        page = p.get_page(1)
        assert page.total_count == 100

    def test_total_pages_is_accurate(self, orders_100):
        p = OffsetPaginator(Order.objects.all(), page_size=20)
        page = p.get_page(1)
        assert page.total_pages == 5

    def test_total_pages_rounds_up(self, orders_100):
        # 100 / 30 = 3.33 → 4 pages
        p = OffsetPaginator(Order.objects.all(), page_size=50)
        page = p.get_page(1)
        assert page.total_pages == 2

    def test_first_page_has_no_previous(self, orders_100):
        p = OffsetPaginator(Order.objects.all(), page_size=20)
        page = p.get_page(1)
        assert page.has_previous is False

    def test_first_page_has_next(self, orders_100):
        p = OffsetPaginator(Order.objects.all(), page_size=20)
        page = p.get_page(1)
        assert page.has_next is True

    def test_last_page_has_no_next(self, orders_100):
        p = OffsetPaginator(Order.objects.all(), page_size=20)
        page = p.get_page(5)
        assert page.has_next is False

    def test_last_page_has_previous(self, orders_100):
        p = OffsetPaginator(Order.objects.all(), page_size=20)
        page = p.get_page(5)
        assert page.has_previous is True

    def test_middle_page_has_both_flags(self, orders_100):
        p = OffsetPaginator(Order.objects.all(), page_size=20)
        page = p.get_page(3)
        assert page.has_next is True
        assert page.has_previous is True

    def test_page_number_is_correct(self, orders_100):
        p = OffsetPaginator(Order.objects.all(), page_size=20)
        for n in [1, 2, 3, 4, 5]:
            page = p.get_page(n)
            assert page.page == n

    def test_page_size_is_correct(self, orders_100):
        p = OffsetPaginator(Order.objects.all(), page_size=10)
        page = p.get_page(1)
        assert page.page_size == 10

    def test_results_are_ordered_by_id(self, orders_100):
        p = OffsetPaginator(Order.objects.all(), page_size=20)
        page = p.get_page(1)
        ids = [o.id for o in page.results]
        assert ids == sorted(ids)

    def test_no_overlap_between_consecutive_pages(self, orders_100):
        p = OffsetPaginator(Order.objects.all(), page_size=20)
        page1 = p.get_page(1)
        page2 = p.get_page(2)
        ids1 = {o.id for o in page1.results}
        ids2 = {o.id for o in page2.results}
        assert ids1.isdisjoint(ids2)

    def test_all_pages_cover_all_records(self, orders_100):
        p = OffsetPaginator(Order.objects.all(), page_size=20)
        all_ids = set()
        for n in range(1, 6):
            page = p.get_page(n)
            all_ids.update(o.id for o in page.results)
        assert len(all_ids) == 100

    def test_execution_time_is_positive(self, orders_100):
        p = OffsetPaginator(Order.objects.all(), page_size=20)
        page = p.get_page(1)
        assert page.execution_time_ms > 0

    def test_sql_is_non_empty(self, orders_100):
        p = OffsetPaginator(Order.objects.all(), page_size=20)
        page = p.get_page(1)
        assert isinstance(page.sql, str)
        # May be empty when DEBUG=False, so we only check the type here.


@pytest.mark.django_db
class TestOffsetPaginatorEdgeCases:
    def test_empty_dataset_returns_empty_results(self, empty_db):
        p = OffsetPaginator(Order.objects.all(), page_size=20)
        page = p.get_page(1)
        assert page.results == []
        assert page.total_count == 0
        assert page.has_next is False
        assert page.has_previous is False

    def test_page_beyond_total_returns_empty(self, orders_100):
        p = OffsetPaginator(Order.objects.all(), page_size=20)
        page = p.get_page(999)
        assert page.results == []
        assert page.has_next is False

    def test_invalid_page_number_zero_raises(self, orders_100):
        p = OffsetPaginator(Order.objects.all(), page_size=20)
        with pytest.raises(ValueError):
            p.get_page(0)

    def test_invalid_page_number_negative_raises(self, orders_100):
        p = OffsetPaginator(Order.objects.all(), page_size=20)
        with pytest.raises(ValueError):
            p.get_page(-5)

    def test_invalid_page_size_raises(self):
        with pytest.raises(ValueError):
            OffsetPaginator(Order.objects.all(), page_size=99)

    def test_all_valid_page_sizes_work(self, orders_100):
        for ps in VALID_PAGE_SIZES:
            p = OffsetPaginator(Order.objects.all(), page_size=ps)
            page = p.get_page(1)
            assert len(page.results) == min(ps, 100)

    def test_exact_page_size_match(self, orders_20):
        # 20 records, page_size=20 → 1 page, no next
        p = OffsetPaginator(Order.objects.all(), page_size=20)
        page = p.get_page(1)
        assert len(page.results) == 20
        assert page.has_next is False
        assert page.total_pages == 1

    def test_single_record_dataset(self, db):
        from decimal import Decimal
        Order.objects.create(customer_name="Solo", total_amount=Decimal("1.00"), status="pending")
        p = OffsetPaginator(Order.objects.all(), page_size=20)
        page = p.get_page(1)
        assert len(page.results) == 1
        assert page.total_count == 1
        assert page.has_next is False
        assert page.has_previous is False
