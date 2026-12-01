"""
Tests for CursorPaginator.
"""

import pytest
from unittest.mock import patch

from django.core import signing

from pagination.models import Order
from pagination.paginator import BadCursor, CursorPaginator, VALID_PAGE_SIZES


@pytest.mark.django_db
class TestCursorPaginatorFirstPage:
    def test_first_page_has_no_previous_cursor(self, orders_100):
        p = CursorPaginator(Order.objects.all(), page_size=20)
        page = p.get_page()
        assert page.previous_cursor is None

    def test_first_page_has_next_cursor(self, orders_100):
        p = CursorPaginator(Order.objects.all(), page_size=20)
        page = p.get_page()
        assert page.next_cursor is not None

    def test_first_page_has_has_next_true(self, orders_100):
        p = CursorPaginator(Order.objects.all(), page_size=20)
        page = p.get_page()
        assert page.has_next is True

    def test_first_page_has_has_previous_false(self, orders_100):
        p = CursorPaginator(Order.objects.all(), page_size=20)
        page = p.get_page()
        assert page.has_previous is False

    def test_first_page_returns_page_size_records(self, orders_100):
        p = CursorPaginator(Order.objects.all(), page_size=20)
        page = p.get_page()
        assert len(page.results) == 20

    def test_results_are_ascending(self, orders_100):
        p = CursorPaginator(Order.objects.all(), page_size=20)
        page = p.get_page()
        ids = [o.id for o in page.results]
        assert ids == sorted(ids)


@pytest.mark.django_db
class TestCursorPaginatorForwardNavigation:
    def test_no_duplicate_ids_across_all_pages(self, orders_100):
        p = CursorPaginator(Order.objects.all(), page_size=20)
        all_ids: list[int] = []
        cursor = None
        while True:
            page = p.get_page(cursor=cursor, direction="next")
            all_ids.extend(o.id for o in page.results)
            if not page.has_next:
                break
            cursor = page.next_cursor
        assert len(all_ids) == len(set(all_ids)), "Duplicate IDs found during forward traversal"

    def test_all_records_returned_exactly_once(self, orders_100):
        p = CursorPaginator(Order.objects.all(), page_size=20)
        all_ids: set[int] = set()
        cursor = None
        while True:
            page = p.get_page(cursor=cursor, direction="next")
            all_ids.update(o.id for o in page.results)
            if not page.has_next:
                break
            cursor = page.next_cursor
        expected = set(Order.objects.values_list("id", flat=True))
        assert all_ids == expected

    def test_no_records_skipped(self, orders_100):
        p = CursorPaginator(Order.objects.all(), page_size=20)
        all_ids: list[int] = []
        cursor = None
        while True:
            page = p.get_page(cursor=cursor, direction="next")
            all_ids.extend(o.id for o in page.results)
            if not page.has_next:
                break
            cursor = page.next_cursor
        assert len(all_ids) == 100

    def test_last_page_has_no_next_cursor(self, orders_100):
        p = CursorPaginator(Order.objects.all(), page_size=20)
        cursor = None
        page = None
        while True:
            page = p.get_page(cursor=cursor, direction="next")
            if not page.has_next:
                break
            cursor = page.next_cursor
        assert page.next_cursor is None

    def test_consecutive_pages_are_disjoint(self, orders_100):
        p = CursorPaginator(Order.objects.all(), page_size=20)
        page1 = p.get_page()
        page2 = p.get_page(cursor=page1.next_cursor)
        ids1 = {o.id for o in page1.results}
        ids2 = {o.id for o in page2.results}
        assert ids1.isdisjoint(ids2)

    def test_all_pages_returned_in_ascending_order(self, orders_100):
        p = CursorPaginator(Order.objects.all(), page_size=20)
        all_ids: list[int] = []
        cursor = None
        while True:
            page = p.get_page(cursor=cursor, direction="next")
            all_ids.extend(o.id for o in page.results)
            if not page.has_next:
                break
            cursor = page.next_cursor
        assert all_ids == sorted(all_ids)


@pytest.mark.django_db
class TestCursorPaginatorBackwardNavigation:
    def _navigate_to_last(self, paginator):
        """Navigate all the way forward and return the last page."""
        cursor = None
        page = None
        while True:
            page = paginator.get_page(cursor=cursor, direction="next")
            if not page.has_next:
                return page
            cursor = page.next_cursor

    def test_backward_returns_ascending_order(self, orders_100):
        p = CursorPaginator(Order.objects.all(), page_size=20)
        # Go to page 2
        first = p.get_page()
        second = p.get_page(cursor=first.next_cursor, direction="next")
        # Now go back
        back = p.get_page(cursor=second.previous_cursor, direction="prev")
        ids = [o.id for o in back.results]
        assert ids == sorted(ids)

    def test_backward_does_not_overlap_with_forward(self, orders_100):
        p = CursorPaginator(Order.objects.all(), page_size=20)
        first = p.get_page()
        second = p.get_page(cursor=first.next_cursor, direction="next")
        back = p.get_page(cursor=second.previous_cursor, direction="prev")
        ids_first = {o.id for o in first.results}
        ids_back  = {o.id for o in back.results}
        assert ids_first == ids_back

    def test_roundtrip_next_then_prev_returns_same_page(self, orders_100):
        p = CursorPaginator(Order.objects.all(), page_size=20)
        page1 = p.get_page()
        page2 = p.get_page(cursor=page1.next_cursor, direction="next")
        page1_back = p.get_page(cursor=page2.previous_cursor, direction="prev")
        assert [o.id for o in page1.results] == [o.id for o in page1_back.results]

    def test_roundtrip_prev_then_next_returns_same_page(self, orders_100):
        p = CursorPaginator(Order.objects.all(), page_size=20)
        page1 = p.get_page()
        page2 = p.get_page(cursor=page1.next_cursor, direction="next")
        page1_back = p.get_page(cursor=page2.previous_cursor, direction="prev")
        page2_again = p.get_page(cursor=page1_back.next_cursor, direction="next")
        assert [o.id for o in page2.results] == [o.id for o in page2_again.results]


@pytest.mark.django_db
class TestCursorPaginatorEdgeCases:
    def test_empty_dataset_returns_empty(self, empty_db):
        p = CursorPaginator(Order.objects.all(), page_size=20)
        page = p.get_page()
        assert page.results == []
        assert page.next_cursor is None
        assert page.previous_cursor is None
        assert page.has_next is False
        assert page.has_previous is False

    def test_exactly_page_size_records_no_next(self, orders_20):
        p = CursorPaginator(Order.objects.all(), page_size=20)
        page = p.get_page()
        assert len(page.results) == 20
        assert page.has_next is False
        assert page.next_cursor is None

    def test_single_record(self, db):
        from decimal import Decimal
        Order.objects.create(customer_name="Only", total_amount=Decimal("1.00"), status="pending")
        p = CursorPaginator(Order.objects.all(), page_size=20)
        page = p.get_page()
        assert len(page.results) == 1
        assert page.has_next is False

    def test_invalid_page_size_raises(self):
        with pytest.raises(ValueError):
            CursorPaginator(Order.objects.all(), page_size=99)

    def test_all_valid_page_sizes_work(self, orders_100):
        for ps in VALID_PAGE_SIZES:
            p = CursorPaginator(Order.objects.all(), page_size=ps)
            page = p.get_page()
            assert len(page.results) == min(ps, 100)


@pytest.mark.django_db
class TestCursorEncoding:
    def test_encode_decode_roundtrip(self, orders_100):
        p = CursorPaginator(Order.objects.all(), page_size=20)
        token = p.encode_cursor(42)
        assert p.decode_cursor(token) == 42

    def test_tampered_cursor_raises_bad_cursor(self, orders_100):
        p = CursorPaginator(Order.objects.all(), page_size=20)
        with pytest.raises(BadCursor):
            p.decode_cursor("this-is-not-a-valid-token")

    def test_truncated_cursor_raises_bad_cursor(self, orders_100):
        p = CursorPaginator(Order.objects.all(), page_size=20)
        token = p.encode_cursor(1)
        truncated = token[:len(token) // 2]
        with pytest.raises(BadCursor):
            p.decode_cursor(truncated)

    def test_expired_cursor_raises_bad_cursor(self, orders_100):
        p = CursorPaginator(Order.objects.all(), page_size=20)
        token = p.encode_cursor(1)
        # Simulate expiry by patching signing.loads to raise SignatureExpired
        with patch("pagination.paginator.signing.loads") as mock_loads:
            mock_loads.side_effect = signing.SignatureExpired("expired")
            with pytest.raises(BadCursor):
                p.decode_cursor(token)

    def test_get_page_with_tampered_cursor_raises(self, orders_100):
        p = CursorPaginator(Order.objects.all(), page_size=20)
        with pytest.raises(BadCursor):
            p.get_page(cursor="tampered::cursor::value")

    def test_execution_time_is_positive(self, orders_100):
        p = CursorPaginator(Order.objects.all(), page_size=20)
        page = p.get_page()
        assert page.execution_time_ms > 0
