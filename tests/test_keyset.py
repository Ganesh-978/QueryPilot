"""
Tests for querypilot Phase 2: KeysetPaginator, KeysetCursor, and predicate builders.

Coverage plan
-------------
Cursor encoding / decoding:
  1.  Single-field cursor encode/decode roundtrip
  2.  Multi-field cursor roundtrip
  3.  Decimal, datetime, date values survive roundtrip
  4.  Tampered token raises BadCursorToken
  5.  Expired token raises BadCursorToken
  6.  Missing keys raise BadCursorToken
  7.  Unsupported value type raises BadCursorValue
  8.  Invalid direction raises ValueError

Predicate builder:
  9.  Single ASC field — forward predicate selects correct rows
  10. Single DESC field — forward predicate selects correct rows
  11. Two-field ASC/ASC compound predicate
  12. Two-field DESC/ASC mixed compound predicate
  13. Two-field ASC/DESC mixed compound predicate
  14. Backward predicate mirrors forward
  15. Nullable field raises UnsupportedOrdering

KeysetPaginator construction:
  16. Valid page size accepted
  17. Invalid page size rejected
  18. Non-deterministic ordering rejected (no unique field)
  19. Nullable ordering field rejected
  20. Explicitly cleared ordering rejected
  21. Valid single-field ordering accepted

Single-column pagination (id only):
  22. First page contains correct records
  23. First page has no previous_cursor
  24. First page next_cursor is non-None when more records exist
  25. Last page has no next_cursor
  26. All pages of forward traversal cover every record exactly once
  27. All pages in ascending order
  28. No duplicates in forward traversal
  29. Single-record dataset — only one page
  30. Empty dataset — empty first page, no cursors

Multi-column pagination (created_at, id):
  31. Forward traversal covers all records exactly once
  32. Duplicate created_at values across page boundary — no skip/duplicate
  33. Backward navigation after forward returns same records as original page
  34. Full roundtrip: traverse forward to last, then traverse backward to first

Descending and mixed ordering:
  35. Single DESC column (-id) forward traversal
  36. (-created_at, -id) forward traversal
  37. (-created_at, id) mixed forward traversal
  38. (created_at, -id) mixed forward traversal

Page size 1:
  39. page_size=1 on 3-row dataset — 3 pages, correct records

Filtered queryset:
  40. Paginator on filtered queryset only returns matching records
  41. Cursor from filtered queryset used on same filter — correct next page

Invalid cursors at pagination level:
  42. Tampered cursor at get_page raises BadCursorToken
  43. Expired cursor at get_page raises BadCursorToken
  44. Cursor with missing field values raises BadCursorToken
"""

from __future__ import annotations

import datetime
import decimal
import uuid
from decimal import Decimal
from unittest.mock import patch

import pytest

from django.db.models import F
from django.utils import timezone

from tests.testapp.models import SampleOrder as Order, UUIDRecord
from querypilot.cursor import BadCursorToken, BadCursorValue, KeysetCursor
from querypilot.ordering import InvalidOrdering, OrderingInspector
from querypilot.paginator import KeysetPaginator
from querypilot.pages import KeysetPage
from querypilot.predicate import (
    UnsupportedOrdering,
    build_backward_predicate,
    build_forward_predicate,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_orders(n: int) -> list[Order]:
    """Create n deterministic orders and return them (with ids assigned)."""
    orders = [
        Order(
            customer_name=f"Customer {i}",
            total_amount=Decimal(f"{(i % 100) + 1}.00"),
            status=["pending", "processing", "completed", "cancelled"][i % 4],
        )
        for i in range(n)
    ]
    return Order.objects.bulk_create(orders)


def all_ids_via_forward_traversal(paginator: KeysetPaginator) -> list[int]:
    """Navigate all pages forward and collect every id."""
    ids = []
    cursor = None
    while True:
        page = paginator.get_page(cursor=cursor, direction="next")
        ids.extend(o.id for o in page.results)
        if not page.has_next:
            break
        cursor = page.next_cursor
    return ids


def inspect_qs(qs):
    return OrderingInspector(qs).inspect()


# ---------------------------------------------------------------------------
# 1-8. Cursor encoding / decoding
# ---------------------------------------------------------------------------

class TestKeysetCursorEncoding:
    def test_single_field_roundtrip(self):
        c = KeysetCursor()
        values = {"id": 42}
        token = c.encode(values, "next")
        decoded, direction = c.decode(token)
        assert decoded == {"id": 42}
        assert direction == "next"

    def test_multi_field_roundtrip(self):
        c = KeysetCursor()
        values = {"created_at": "2026-01-15T10:00:00+00:00", "id": 7}
        token = c.encode(values, "prev")
        decoded, direction = c.decode(token)
        assert decoded["id"] == 7
        assert direction == "prev"

    def test_decimal_roundtrip(self):
        c = KeysetCursor()
        d = decimal.Decimal("99.99")
        token = c.encode({"total_amount": d}, "next")
        decoded, _ = c.decode(token)
        assert decoded["total_amount"] == d
        assert isinstance(decoded["total_amount"], decimal.Decimal)

    def test_datetime_roundtrip(self):
        c = KeysetCursor()
        dt = datetime.datetime(2026, 6, 1, 12, 0, 0, tzinfo=datetime.timezone.utc)
        token = c.encode({"created_at": dt}, "next")
        decoded, _ = c.decode(token)
        assert decoded["created_at"] == dt

    def test_date_roundtrip(self):
        c = KeysetCursor()
        d = datetime.date(2026, 6, 1)
        token = c.encode({"some_date": d}, "next")
        decoded, _ = c.decode(token)
        assert decoded["some_date"] == d

    def test_uuid_roundtrip(self):
        c = KeysetCursor()
        uid = uuid.uuid4()
        token = c.encode({"id": uid}, "next")
        decoded, direction = c.decode(token)
        assert decoded["id"] == uid
        assert isinstance(decoded["id"], uuid.UUID)
        assert direction == "next"

    def test_all_supported_types_preserve_exact_type(self):
        c = KeysetCursor()
        uid = uuid.uuid4()
        dt = datetime.datetime(2026, 6, 1, 12, 0, 0, 123456, tzinfo=datetime.timezone.utc)
        d = datetime.date(2026, 6, 1)
        dec = decimal.Decimal("123.45")
        values = {
            "i": 42,
            "f": 3.5,
            "b": True,
            "s": "plain",
            "n": None,
            "dt": dt,
            "d": d,
            "dec": dec,
            "u": uid,
        }
        token = c.encode(values, "next")
        decoded, _ = c.decode(token)
        assert decoded == values
        assert type(decoded["i"]) is int
        assert type(decoded["f"]) is float
        assert type(decoded["b"]) is bool
        assert type(decoded["s"]) is str
        assert decoded["n"] is None
        assert type(decoded["dt"]) is datetime.datetime
        assert type(decoded["d"]) is datetime.date
        assert type(decoded["dec"]) is decimal.Decimal
        assert type(decoded["u"]) is uuid.UUID

    @pytest.mark.parametrize(
        "prefix_str",
        [
            "dt:2026-06-01T12:00:00+00:00",
            "dt:not-a-date",
            "d:2026-06-01",
            "d:hello",
            "dec:99.99",
            "dec:invalid",
            "uuid:550e8400-e29b-41d4-a716-446655440000",
            "uuid:not-a-uuid",
        ],
    )
    def test_strings_with_legacy_sentinel_prefixes_roundtrip_as_str(self, prefix_str):
        c = KeysetCursor()
        token = c.encode({"label": prefix_str, "id": 1}, "next")
        decoded, direction = c.decode(token)
        assert decoded["label"] == prefix_str
        assert type(decoded["label"]) is str
        assert decoded["id"] == 1
        assert direction == "next"

    def test_v2_malformed_tagged_values_raise_bad_cursor_value(self):
        from django.core import signing
        c = KeysetCursor()
        bad_payloads = [
            {"ver": 2, "v": {"x": ["unknown", "123"]}, "d": "next"},
            {"ver": 2, "v": {"x": ["dt", "not-a-date"]}, "d": "next"},
            {"ver": 2, "v": {"x": ["d", "not-a-date"]}, "d": "next"},
            {"ver": 2, "v": {"x": ["dec", "not-a-dec"]}, "d": "next"},
            {"ver": 2, "v": {"x": ["uuid", "not-a-uuid"]}, "d": "next"},
            {"ver": 2, "v": {"x": ["dt", 123]}, "d": "next"},
            {"ver": 2, "v": {"x": ["dt"]}, "d": "next"},
            {"ver": 2, "v": {"x": {"nested": "dict"}}, "d": "next"},
        ]
        for payload in bad_payloads:
            token = signing.dumps(payload, salt=c.salt)
            with pytest.raises(BadCursorValue):
                c.decode(token)

    def test_unsupported_cursor_version_raises_bad_cursor_token(self):
        from django.core import signing
        c = KeysetCursor()
        for bad_ver in (1, 99, "2", True):
            token = signing.dumps({"ver": bad_ver, "v": {"id": 1}, "d": "next"}, salt=c.salt)
            with pytest.raises(BadCursorToken, match="version"):
                c.decode(token)

    def test_legacy_v1_tokens_remain_decodable_for_backward_compatibility(self):
        from django.core import signing
        c = KeysetCursor()
        uid = uuid.uuid4()
        dt = datetime.datetime(2026, 6, 1, 12, 0, 0, tzinfo=datetime.timezone.utc)
        d = datetime.date(2026, 6, 1)
        dec = decimal.Decimal("45.67")
        v1_token = signing.dumps(
            {
                "v": {
                    "id": 9,
                    "dt": f"dt:{dt.isoformat()}",
                    "d": f"d:{d.isoformat()}",
                    "dec": f"dec:{dec}",
                    "u": f"uuid:{uid}",
                    "s": "normal-string",
                },
                "d": "prev",
            },
            salt=c.salt,
        )
        decoded, direction = c.decode(v1_token)
        assert direction == "prev"
        assert decoded["id"] == 9
        assert decoded["dt"] == dt
        assert decoded["d"] == d
        assert decoded["dec"] == dec
        assert decoded["u"] == uid
        assert decoded["s"] == "normal-string"

    def test_malformed_uuid_value_in_payload_raises(self):
        from django.core import signing
        c = KeysetCursor()
        bad_token = signing.dumps({"v": {"id": "uuid:not-a-uuid"}, "d": "next"}, salt=c.salt)
        with pytest.raises(BadCursorValue, match="UUID"):
            c.decode(bad_token)

    def test_malformed_datetime_and_decimal_values_raise(self):
        from django.core import signing
        c = KeysetCursor()
        bad_dt = signing.dumps({"v": {"created_at": "dt:invalid"}, "d": "next"}, salt=c.salt)
        bad_dec = signing.dumps({"v": {"total_amount": "dec:not-a-dec"}, "d": "next"}, salt=c.salt)
        with pytest.raises(BadCursorValue, match="datetime"):
            c.decode(bad_dt)
        with pytest.raises(BadCursorValue, match="Decimal"):
            c.decode(bad_dec)

    def test_none_value_roundtrip(self):
        c = KeysetCursor()
        token = c.encode({"x": None}, "next")
        decoded, _ = c.decode(token)
        assert decoded["x"] is None

    def test_tampered_token_raises(self):
        c = KeysetCursor()
        token = c.encode({"id": 1}, "next")
        tampered = token[:-4] + "XXXX"
        with pytest.raises(BadCursorToken):
            c.decode(tampered)

    def test_garbage_string_raises(self):
        c = KeysetCursor()
        with pytest.raises(BadCursorToken):
            c.decode("not-a-valid-token-at-all")

    def test_expired_token_raises(self):
        c = KeysetCursor()
        token = c.encode({"id": 1}, "next")
        from django.core import signing
        with patch.object(signing, "loads", side_effect=signing.SignatureExpired("expired")):
            with pytest.raises(BadCursorToken, match="expired"):
                c.decode(token)

    def test_missing_keys_in_payload_raises(self):
        """
        A token that decodes but is missing the 'v' or 'd' key must be rejected.
        """
        from django.core import signing
        c = KeysetCursor()
        # Build a token with wrong structure
        bad_payload = signing.dumps({"wrong": "structure"}, salt=c.salt)
        with pytest.raises(BadCursorToken, match="malformed"):
            c.decode(bad_payload)

    def test_unsupported_value_type_raises(self):
        c = KeysetCursor()
        with pytest.raises(BadCursorValue):
            c.encode({"x": object()}, "next")

    def test_invalid_direction_raises(self):
        c = KeysetCursor()
        with pytest.raises(ValueError, match="direction"):
            c.encode({"id": 1}, "sideways")


# ---------------------------------------------------------------------------
# 9-15. Predicate builder
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestPredicateBuilder:
    def _make_rows(self, n=10):
        return make_orders(n)

    def test_single_asc_forward_selects_correct_rows(self, db):
        self._make_rows(10)
        qs = Order.objects.order_by("id")
        result = inspect_qs(qs)
        all_ids = list(Order.objects.values_list("id", flat=True).order_by("id"))
        boundary_id = all_ids[4]  # after the 5th row

        q = build_forward_predicate(result, {"id": boundary_id})
        fetched = list(qs.filter(q).values_list("id", flat=True))
        assert fetched == all_ids[5:]

    def test_single_desc_forward_selects_correct_rows(self, db):
        self._make_rows(10)
        qs = Order.objects.order_by("-id")
        result = inspect_qs(qs)
        all_ids = list(Order.objects.values_list("id", flat=True).order_by("-id"))
        boundary_id = all_ids[4]  # 5th row in descending order

        q = build_forward_predicate(result, {"id": boundary_id})
        fetched = list(qs.filter(q).values_list("id", flat=True))
        assert fetched == all_ids[5:]

    def test_two_field_asc_asc_predicate(self, db):
        self._make_rows(10)
        qs = Order.objects.order_by("status", "id")
        result = inspect_qs(qs)
        rows = list(qs.values_list("status", "id"))
        # Use the 3rd row as the boundary
        boundary_status, boundary_id = rows[2]

        q = build_forward_predicate(result, {"status": boundary_status, "id": boundary_id})
        fetched = list(qs.filter(q).values_list("status", "id"))
        assert fetched == rows[3:]

    def test_two_field_desc_asc_predicate(self, db):
        self._make_rows(10)
        qs = Order.objects.order_by("-status", "id")
        result = inspect_qs(qs)
        rows = list(qs.values_list("status", "id"))
        boundary_status, boundary_id = rows[2]

        q = build_forward_predicate(result, {"status": boundary_status, "id": boundary_id})
        fetched = list(qs.filter(q).values_list("status", "id"))
        assert fetched == rows[3:]

    def test_two_field_asc_desc_predicate(self, db):
        self._make_rows(10)
        qs = Order.objects.order_by("status", "-id")
        result = inspect_qs(qs)
        rows = list(qs.values_list("status", "id"))
        boundary_status, boundary_id = rows[2]

        q = build_forward_predicate(result, {"status": boundary_status, "id": boundary_id})
        fetched = list(qs.filter(q).values_list("status", "id"))
        assert fetched == rows[3:]

    def test_backward_predicate_mirrors_forward(self, db):
        self._make_rows(10)
        qs = Order.objects.order_by("id")
        result = inspect_qs(qs)
        all_ids = list(Order.objects.values_list("id", flat=True).order_by("id"))
        boundary_id = all_ids[5]

        # Forward: everything after index 5
        qf = build_forward_predicate(result, {"id": boundary_id})
        forward_ids = list(qs.filter(qf).values_list("id", flat=True))
        assert forward_ids == all_ids[6:]

        # Backward: everything before index 5 (not including boundary)
        qb = build_backward_predicate(result, {"id": boundary_id})
        backward_ids = list(qs.reverse().filter(qb).values_list("id", flat=True))
        # reverse() gives descending, so we re-reverse for ascending comparison
        assert list(reversed(backward_ids)) == all_ids[:5]

    def test_nullable_field_raises(self, db, monkeypatch):
        self._make_rows(5)
        f = Order._meta.get_field("customer_name")
        monkeypatch.setattr(f, "null", True)
        qs = Order.objects.order_by("customer_name", "id")
        result = inspect_qs(qs)
        # The result will have has_nullable_fields=True
        with pytest.raises(UnsupportedOrdering):
            build_forward_predicate(result, {"customer_name": "X", "id": 1})


# ---------------------------------------------------------------------------
# 16-21. KeysetPaginator construction
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestKeysetPaginatorConstruction:
    def test_valid_page_size_accepted(self, db):
        make_orders(5)
        for ps in (1, 3, 10, 20, 25, 50, 99, 100):
            p = KeysetPaginator(Order.objects.order_by("id"), page_size=ps)
            assert p.page_size == ps

    @pytest.mark.parametrize("bad_size", [0, -1, -20, False, True, "20", 1.5])
    def test_invalid_page_size_rejected(self, db, bad_size):
        with pytest.raises(ValueError, match="page_size"):
            KeysetPaginator(Order.objects.order_by("id"), page_size=bad_size)

    def test_non_deterministic_ordering_rejected(self, db):
        make_orders(5)
        with pytest.raises(InvalidOrdering, match="deterministic"):
            KeysetPaginator(Order.objects.order_by("status"))

    def test_nullable_ordering_field_rejected(self, db, monkeypatch):
        make_orders(5)
        f = Order._meta.get_field("customer_name")
        monkeypatch.setattr(f, "null", True)
        with pytest.raises(UnsupportedOrdering, match="nullable"):
            KeysetPaginator(Order.objects.order_by("customer_name", "id"))

    def test_explicitly_cleared_ordering_rejected(self, db):
        make_orders(5)
        with pytest.raises(InvalidOrdering):
            KeysetPaginator(Order.objects.order_by())

    def test_valid_single_field_ordering_accepted(self, db):
        make_orders(5)
        p = KeysetPaginator(Order.objects.order_by("id"), page_size=20)
        assert p.ordering.is_deterministic is True


# ---------------------------------------------------------------------------
# 22-30. Single-column pagination (id only)
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestSingleColumnPagination:
    def test_first_page_contains_correct_records(self, db):
        make_orders(50)
        p = KeysetPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page()
        assert len(page.results) == 20
        ids = [o.id for o in page.results]
        expected = list(Order.objects.order_by("id").values_list("id", flat=True)[:20])
        assert ids == expected

    def test_first_page_has_no_previous_cursor(self, db):
        make_orders(50)
        p = KeysetPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page()
        assert page.previous_cursor is None

    def test_first_page_has_next_cursor_when_more_records_exist(self, db):
        make_orders(50)
        p = KeysetPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page()
        assert page.next_cursor is not None
        assert page.has_next is True

    def test_last_page_has_no_next_cursor(self, db):
        make_orders(50)
        p = KeysetPaginator(Order.objects.order_by("id"), page_size=20)
        ids = all_ids_via_forward_traversal(p)
        # Navigate to get the last page
        cursor = None
        last_page = None
        while True:
            last_page = p.get_page(cursor=cursor)
            if not last_page.has_next:
                break
            cursor = last_page.next_cursor
        assert last_page.next_cursor is None
        assert last_page.has_next is False

    def test_forward_traversal_covers_all_records(self, db):
        make_orders(100)
        p = KeysetPaginator(Order.objects.order_by("id"), page_size=20)
        ids = all_ids_via_forward_traversal(p)
        expected = list(Order.objects.order_by("id").values_list("id", flat=True))
        assert ids == expected

    def test_all_pages_in_ascending_order(self, db):
        make_orders(100)
        p = KeysetPaginator(Order.objects.order_by("id"), page_size=20)
        ids = all_ids_via_forward_traversal(p)
        assert ids == sorted(ids)

    def test_no_duplicates_in_forward_traversal(self, db):
        make_orders(100)
        p = KeysetPaginator(Order.objects.order_by("id"), page_size=20)
        ids = all_ids_via_forward_traversal(p)
        assert len(ids) == len(set(ids))

    def test_single_record_dataset(self, db):
        make_orders(1)
        p = KeysetPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page()
        assert len(page.results) == 1
        assert page.has_next is False
        assert page.next_cursor is None
        assert page.previous_cursor is None

    def test_empty_dataset(self, db):
        p = KeysetPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page()
        assert page.results == []
        assert page.has_next is False
        assert page.has_previous is False
        assert page.next_cursor is None
        assert page.previous_cursor is None

    def test_exactly_page_size_records(self, db):
        make_orders(20)
        p = KeysetPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page()
        assert len(page.results) == 20
        assert page.has_next is False
        assert page.next_cursor is None


# ---------------------------------------------------------------------------
# 31-34. Multi-column pagination (created_at, id)
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestMultiColumnPagination:
    def test_forward_traversal_covers_all_records(self, db):
        make_orders(100)
        p = KeysetPaginator(Order.objects.order_by("created_at", "id"), page_size=20)
        ids = all_ids_via_forward_traversal(p)
        expected = list(
            Order.objects.order_by("created_at", "id").values_list("id", flat=True)
        )
        assert ids == expected

    def test_no_duplicates_or_skips_with_duplicate_created_at(self, db):
        """
        When many rows share the exact same created_at timestamp, the id
        tiebreaker must prevent skips and duplicates at page boundaries.
        """
        make_orders(50)
        fixed_dt = datetime.datetime(2026, 6, 1, 12, 0, 0, tzinfo=datetime.timezone.utc)
        Order.objects.all().update(created_at=fixed_dt)

        p = KeysetPaginator(Order.objects.order_by("created_at", "id"), page_size=10)
        ids = all_ids_via_forward_traversal(p)
        expected = list(
            Order.objects.order_by("created_at", "id").values_list("id", flat=True)
        )
        assert ids == expected
        assert len(ids) == len(set(ids))

    def test_microsecond_precision_datetime_ordering_roundtrip(self, db):
        """
        Rows separated by 1 microsecond must paginate accurately forward and
        backward without cursor rounding or timestamp truncation.
        """
        orders = make_orders(15)
        base_dt = datetime.datetime(2026, 6, 1, 12, 0, 0, 123456, tzinfo=datetime.timezone.utc)
        for idx, order in enumerate(orders):
            Order.objects.filter(pk=order.pk).update(
                created_at=base_dt + datetime.timedelta(microseconds=idx)
            )

        p = KeysetPaginator(Order.objects.order_by("-created_at", "id"), page_size=4)
        ids = all_ids_via_forward_traversal(p)
        expected = list(
            Order.objects.order_by("-created_at", "id").values_list("id", flat=True)
        )
        assert ids == expected

        page1 = p.get_page()
        page2 = p.get_page(cursor=page1.next_cursor, direction="next")
        page1_back = p.get_page(cursor=page2.previous_cursor, direction="prev")
        assert [o.id for o in page1_back.results] == [o.id for o in page1.results]
        page2_again = p.get_page(cursor=page1_back.next_cursor, direction="next")
        assert [o.id for o in page2_again.results] == [o.id for o in page2.results]

    def test_pagination_with_prefix_like_string_field_values(self, db):
        """
        Ordering by a CharField whose values start with legacy sentinel
        prefixes ('dt:', 'd:', 'dec:', 'uuid:') must paginate without error
        or type confusion.
        """
        names = [
            "d:2026-01-01",
            "d:alpha",
            "dec:12.34",
            "dec:not-a-number",
            "dt:2026-06-01T12:00:00+00:00",
            "dt:invalid",
            "uuid:550e8400-e29b-41d4-a716-446655440000",
            "uuid:not-a-uuid",
        ]
        Order.objects.bulk_create(
            [
                Order(customer_name=name, total_amount=Decimal("10.00"), status="pending")
                for name in names
            ]
        )
        p = KeysetPaginator(Order.objects.order_by("customer_name", "id"), page_size=3)
        ids = all_ids_via_forward_traversal(p)
        expected = list(
            Order.objects.order_by("customer_name", "id").values_list("id", flat=True)
        )
        assert ids == expected

    def test_decimal_field_ordering_forward_and_backward(self, db):
        """
        Ordering by DecimalField (NUMERIC in PostgreSQL) with duplicate amounts
        and id tiebreaker must paginate accurately forward and backward.
        """
        make_orders(30)
        for ordering in [("total_amount", "id"), ("-total_amount", "id")]:
            p = KeysetPaginator(Order.objects.order_by(*ordering), page_size=7)
            ids = all_ids_via_forward_traversal(p)
            expected = list(Order.objects.order_by(*ordering).values_list("id", flat=True))
            assert ids == expected

            page1 = p.get_page()
            page2 = p.get_page(cursor=page1.next_cursor, direction="next")
            page1_back = p.get_page(cursor=page2.previous_cursor, direction="prev")
            assert [o.id for o in page1_back.results] == [o.id for o in page1.results]
            page2_again = p.get_page(cursor=page1_back.next_cursor, direction="next")
            assert [o.id for o in page2_again.results] == [o.id for o in page2.results]

    def test_keyset_issues_one_query_without_count(self, db):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        make_orders(30)
        p = KeysetPaginator(Order.objects.order_by("-created_at", "id"), page_size=10)
        with CaptureQueriesContext(connection) as ctx1:
            p1 = p.get_page()
        with CaptureQueriesContext(connection) as ctx2:
            p2 = p.get_page(cursor=p1.next_cursor, direction="next")
        with CaptureQueriesContext(connection) as ctx3:
            p.get_page(cursor=p2.previous_cursor, direction="prev")

        for ctx in (ctx1, ctx2, ctx3):
            assert len(ctx) == 1
            sql = ctx[0]["sql"].upper()
            assert "COUNT" not in sql
            assert "LIMIT 11" in sql

    def test_backward_returns_same_as_original_first_page(self, db):
        make_orders(60)
        p = KeysetPaginator(Order.objects.order_by("created_at", "id"), page_size=20)
        page1 = p.get_page()
        page2 = p.get_page(cursor=page1.next_cursor, direction="next")
        # Go back from page 2 to page 1
        page1_back = p.get_page(cursor=page2.previous_cursor, direction="prev")
        assert [o.id for o in page1.results] == [o.id for o in page1_back.results]

    def test_full_roundtrip_forward_then_backward(self, db):
        """
        Navigate all the way forward, then all the way backward.
        The backward sequence should be the reverse of the forward sequence.
        """
        make_orders(60)
        p = KeysetPaginator(Order.objects.order_by("created_at", "id"), page_size=20)

        # Forward pass: collect all pages
        forward_pages: list[list[int]] = []
        cursor = None
        last_prev_cursor = None
        while True:
            page = p.get_page(cursor=cursor)
            forward_pages.append([o.id for o in page.results])
            if not page.has_next:
                last_prev_cursor = page.previous_cursor
                break
            cursor = page.next_cursor

        # Backward pass from the last page's previous_cursor
        backward_pages: list[list[int]] = []
        cursor = last_prev_cursor
        while cursor is not None:
            page = p.get_page(cursor=cursor, direction="prev")
            backward_pages.append([o.id for o in page.results])
            cursor = page.previous_cursor if page.has_previous else None

        # forward_pages[0] should equal backward_pages[-1], etc.
        # (The last backward page is page 1; backward_pages was built from page N-1 backwards)
        assert forward_pages[0] == backward_pages[-1]
        assert forward_pages[-2] == backward_pages[0]  # page N-1 going back

    def test_backward_then_forward_no_skips_or_duplicates(self, db):
        """
        Navigating page 1 -> page 2 -> prev (page 1) -> next (page 2) must
        return the exact same page 2 records without skipping boundary items.
        """
        make_orders(60)
        for ordering in [("id",), ("created_at", "id"), ("-created_at", "id"), ("status", "-id")]:
            p = KeysetPaginator(Order.objects.order_by(*ordering), page_size=20)
            page1 = p.get_page()
            page2 = p.get_page(cursor=page1.next_cursor, direction="next")
            page3 = p.get_page(cursor=page2.next_cursor, direction="next")

            page2_back = p.get_page(cursor=page3.previous_cursor, direction="prev")
            assert [o.id for o in page2_back.results] == [o.id for o in page2.results]

            page3_again = p.get_page(cursor=page2_back.next_cursor, direction="next")
            assert [o.id for o in page3_again.results] == [o.id for o in page3.results]

            page1_back = p.get_page(cursor=page2_back.previous_cursor, direction="prev")
            assert [o.id for o in page1_back.results] == [o.id for o in page1.results]

            page2_again = p.get_page(cursor=page1_back.next_cursor, direction="next")
            assert [o.id for o in page2_again.results] == [o.id for o in page2.results]


# ---------------------------------------------------------------------------
# 35-38. Descending and mixed ordering
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestDescendingAndMixedOrdering:
    def test_single_desc_column(self, db):
        make_orders(50)
        p = KeysetPaginator(Order.objects.order_by("-id"), page_size=20)
        ids = all_ids_via_forward_traversal(p)
        expected = list(Order.objects.order_by("-id").values_list("id", flat=True))
        assert ids == expected
        assert len(ids) == len(set(ids))

    def test_desc_desc_compound(self, db):
        make_orders(50)
        p = KeysetPaginator(Order.objects.order_by("-created_at", "-id"), page_size=20)
        ids = all_ids_via_forward_traversal(p)
        expected = list(
            Order.objects.order_by("-created_at", "-id").values_list("id", flat=True)
        )
        assert ids == expected
        assert len(ids) == len(set(ids))

    def test_desc_asc_mixed(self, db):
        make_orders(50)
        p = KeysetPaginator(Order.objects.order_by("-created_at", "id"), page_size=20)
        ids = all_ids_via_forward_traversal(p)
        expected = list(
            Order.objects.order_by("-created_at", "id").values_list("id", flat=True)
        )
        assert ids == expected
        assert len(ids) == len(set(ids))

    def test_asc_desc_mixed(self, db):
        make_orders(50)
        p = KeysetPaginator(Order.objects.order_by("created_at", "-id"), page_size=20)
        ids = all_ids_via_forward_traversal(p)
        expected = list(
            Order.objects.order_by("created_at", "-id").values_list("id", flat=True)
        )
        assert ids == expected
        assert len(ids) == len(set(ids))

    def test_status_then_id_asc(self, db):
        make_orders(50)
        p = KeysetPaginator(Order.objects.order_by("status", "id"), page_size=10)
        ids = all_ids_via_forward_traversal(p)
        expected = list(
            Order.objects.order_by("status", "id").values_list("id", flat=True)
        )
        assert ids == expected
        assert len(ids) == len(set(ids))

    def test_status_desc_id_asc(self, db):
        make_orders(50)
        p = KeysetPaginator(Order.objects.order_by("-status", "id"), page_size=10)
        ids = all_ids_via_forward_traversal(p)
        expected = list(
            Order.objects.order_by("-status", "id").values_list("id", flat=True)
        )
        assert ids == expected
        assert len(ids) == len(set(ids))


# ---------------------------------------------------------------------------
# 39. Page size 1
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestPageSizeOne:
    def test_page_size_1_covers_all_records(self, db):
        make_orders(3)
        p = KeysetPaginator(Order.objects.order_by("id"), page_size=1)
        ids = all_ids_via_forward_traversal(p)
        expected = list(Order.objects.order_by("id").values_list("id", flat=True))
        assert ids == expected

    def test_page_size_10_on_11_rows_gives_correct_pages(self, db):
        make_orders(11)
        p = KeysetPaginator(Order.objects.order_by("id"), page_size=10)
        page1 = p.get_page()
        assert len(page1.results) == 10
        assert page1.has_next is True
        page2 = p.get_page(cursor=page1.next_cursor)
        assert len(page2.results) == 1
        assert page2.has_next is False


@pytest.mark.django_db
class TestUUIDPrimaryKeyPagination:
    def _make_uuid_records(self, n: int) -> list[UUIDRecord]:
        records = [UUIDRecord(label=f"Item {i}") for i in range(n)]
        return UUIDRecord.objects.bulk_create(records)

    def test_uuid_pk_forward_and_backward_roundtrip(self, db):
        self._make_uuid_records(15)
        qs = UUIDRecord.objects.order_by("id")
        p = KeysetPaginator(qs, page_size=4)

        ids = all_ids_via_forward_traversal(p)
        expected = list(qs.values_list("id", flat=True))
        assert ids == expected
        assert len(ids) == len(set(ids))

        page1 = p.get_page()
        page2 = p.get_page(cursor=page1.next_cursor, direction="next")
        page1_back = p.get_page(cursor=page2.previous_cursor, direction="prev")
        assert [r.id for r in page1_back.results] == [r.id for r in page1.results]
        page2_again = p.get_page(cursor=page1_back.next_cursor, direction="next")
        assert [r.id for r in page2_again.results] == [r.id for r in page2.results]

    def test_uuid_compound_ordering_forward_traversal(self, db):
        self._make_uuid_records(12)
        qs = UUIDRecord.objects.order_by("-created_at", "id")
        p = KeysetPaginator(qs, page_size=5)
        ids = all_ids_via_forward_traversal(p)
        expected = list(qs.values_list("id", flat=True))
        assert ids == expected
        assert len(ids) == len(set(ids))


# ---------------------------------------------------------------------------
# 40-41. Filtered querysets
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestFilteredQuerySet:
    def test_paginator_on_filtered_queryset(self, db):
        make_orders(50)
        # Only pending orders
        qs = Order.objects.filter(status="pending").order_by("id")
        p = KeysetPaginator(qs, page_size=10)
        ids = all_ids_via_forward_traversal(p)
        expected = list(
            Order.objects.filter(status="pending").order_by("id").values_list("id", flat=True)
        )
        assert ids == expected

    def test_cursor_respects_filter(self, db):
        make_orders(50)
        qs = Order.objects.filter(status="pending").order_by("id")
        p = KeysetPaginator(qs, page_size=10)
        page1 = p.get_page()
        page2 = p.get_page(cursor=page1.next_cursor)
        ids1 = {o.id for o in page1.results}
        ids2 = {o.id for o in page2.results}
        # No overlap
        assert ids1.isdisjoint(ids2)
        # All are pending
        for o in page2.results:
            assert o.status == "pending"


# ---------------------------------------------------------------------------
# 42-44. Invalid cursors at pagination level
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestInvalidCursorsAtPaginationLevel:
    def test_tampered_cursor_raises(self, db):
        make_orders(50)
        p = KeysetPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page()
        tampered = page.next_cursor[:-4] + "XXXX"
        with pytest.raises(BadCursorToken):
            p.get_page(cursor=tampered)

    def test_garbage_cursor_raises(self, db):
        make_orders(50)
        p = KeysetPaginator(Order.objects.order_by("id"), page_size=20)
        with pytest.raises(BadCursorToken):
            p.get_page(cursor="complete-garbage")

    def test_expired_cursor_raises(self, db):
        make_orders(50)
        p = KeysetPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page()
        from django.core import signing
        with patch.object(signing, "loads", side_effect=signing.SignatureExpired("expired")):
            with pytest.raises(BadCursorToken):
                p.get_page(cursor=page.next_cursor)

    def test_cursor_with_missing_field_raises(self, db):
        """
        A cursor encoded for a different ordering (missing the 'created_at'
        field) must be rejected when used with a (created_at, id) paginator.
        """
        make_orders(50)
        # Create a cursor that only has 'id'
        c = KeysetCursor()
        bad_cursor = c.encode({"id": 1}, "next")

        p = KeysetPaginator(Order.objects.order_by("created_at", "id"), page_size=20)
        with pytest.raises(BadCursorToken, match="missing"):
            p.get_page(cursor=bad_cursor)

    def test_invalid_direction_raises(self, db):
        make_orders(50)
        p = KeysetPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page()
        with pytest.raises(ValueError, match="direction"):
            p.get_page(cursor=page.next_cursor, direction="sideways")


# ---------------------------------------------------------------------------
# Return-type shape
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestReturnTypes:
    def test_returns_keyset_page(self, db):
        make_orders(5)
        p = KeysetPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page()
        assert isinstance(page, KeysetPage)

    def test_keyset_page_is_immutable(self, db):
        make_orders(5)
        p = KeysetPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page()
        with pytest.raises((AttributeError, TypeError)):
            page.has_next = False  # type: ignore[misc]

    def test_results_are_model_instances(self, db):
        make_orders(5)
        p = KeysetPaginator(Order.objects.order_by("id"), page_size=20)
        page = p.get_page()
        for obj in page.results:
            assert isinstance(obj, Order)
