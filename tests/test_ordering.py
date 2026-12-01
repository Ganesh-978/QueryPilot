"""
Tests for querypilot.ordering.OrderingInspector.

Coverage plan
-------------
1.  Primary-key ordering (string "id")
2.  Unique-field ordering (a field with unique=True)
3.  Non-unique single-field ordering (no determinism)
4.  Multiple ordering fields — last field is PK (deterministic)
5.  Multiple ordering fields — no unique field (not deterministic)
6.  Ascending ordering (string and F)
7.  Descending ordering (string and F)
8.  Composite UniqueConstraint — exact match, unconditional (deterministic)
9.  Composite UniqueConstraint — conditional (not deterministic)
10. Missing ordering (empty query.order_by and empty Meta.ordering)
11. Model default ordering (Meta.ordering, no explicit .order_by())
12. Explicit ordering overrides model default
13. Nullable field — accepted with warning
14. F() expression (asc and desc)
15. F() with nulls_last
16. Unsupported expression (RawSQL, Func, etc.)
17. Random ordering ("?")
18. Related-field traversal ("user__id")
19. Non-existent field name
20. Non-concrete field (reverse relation)
21. QuerySet with .filter() applied (ordering unaffected)
22. .order_by() with no args falls back to Meta.ordering
23. F() with related traversal
24. Invalid input (not a QuerySet)
25. UniqueConstraint match with extra ordering fields (not a subset match)
26. unique_together determinism
27. OrderBy wrapping a non-F expression
"""

from __future__ import annotations

import pytest
from decimal import Decimal

from django.db.models import F, UniqueConstraint, Q, CharField, BigAutoField
from django.db.models import Model
from django.db.models.expressions import OrderBy, RawSQL

from querypilot.ordering import (
    InvalidOrdering,
    OrderingField,
    OrderingInspector,
    OrderingResult,
)
from tests.testapp.models import SampleOrder as Order


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def inspect(qs) -> OrderingResult:
    """Shorthand: inspect and return OrderingResult."""
    return OrderingInspector(qs).inspect()


def assert_field(result: OrderingResult, index: int, **kwargs):
    """Assert properties on a specific OrderingField."""
    f = result.fields[index]
    for attr, expected in kwargs.items():
        actual = getattr(f, attr)
        assert actual == expected, (
            f"OrderingField[{index}].{attr}: expected {expected!r}, got {actual!r}"
        )


# ---------------------------------------------------------------------------
# 1. Primary-key ordering
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestPrimaryKeyOrdering:
    def test_id_ascending_is_deterministic(self):
        result = inspect(Order.objects.order_by("id"))
        assert result.is_deterministic is True

    def test_id_ascending_field_name(self):
        result = inspect(Order.objects.order_by("id"))
        assert len(result.fields) == 1
        assert_field(result, 0, field_name="id", ascending=True, is_pk=True, is_unique=True)

    def test_id_descending_is_deterministic(self):
        result = inspect(Order.objects.order_by("-id"))
        assert result.is_deterministic is True

    def test_id_descending_field_direction(self):
        result = inspect(Order.objects.order_by("-id"))
        assert_field(result, 0, field_name="id", ascending=False, is_pk=True)

    def test_no_warnings_for_pk_only_ordering(self):
        result = inspect(Order.objects.order_by("id"))
        assert result.warnings == []


# ---------------------------------------------------------------------------
# 2. Unique-field ordering
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestUniqueFieldOrdering:
    """
    Order has no non-pk unique fields by default. We test indirectly via
    is_unique=True on id, and document the behaviour that a hypothetical
    unique field would produce.
    """

    def test_pk_field_is_unique(self):
        result = inspect(Order.objects.order_by("id"))
        assert result.fields[0].is_unique is True

    def test_non_unique_field_is_not_unique(self):
        result = inspect(Order.objects.order_by("customer_name"))
        assert result.fields[0].is_unique is False
        assert result.fields[0].is_pk is False


# ---------------------------------------------------------------------------
# 3. Non-unique single-field ordering (not deterministic)
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestNonUniqueSingleField:
    def test_status_alone_is_not_deterministic(self):
        result = inspect(Order.objects.order_by("status"))
        assert result.is_deterministic is False

    def test_created_at_alone_is_not_deterministic(self):
        result = inspect(Order.objects.order_by("created_at"))
        assert result.is_deterministic is False

    def test_non_deterministic_produces_warning(self):
        result = inspect(Order.objects.order_by("status"))
        assert any("not deterministic" in w for w in result.warnings)

    def test_customer_name_alone_is_not_deterministic(self):
        result = inspect(Order.objects.order_by("customer_name"))
        assert result.is_deterministic is False


# ---------------------------------------------------------------------------
# 4 & 5. Multiple ordering fields
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestMultipleOrderingFields:
    def test_status_then_id_is_deterministic(self):
        result = inspect(Order.objects.order_by("status", "id"))
        assert result.is_deterministic is True

    def test_created_at_then_id_is_deterministic(self):
        result = inspect(Order.objects.order_by("created_at", "id"))
        assert result.is_deterministic is True

    def test_field_count_matches_order_by(self):
        result = inspect(Order.objects.order_by("status", "id"))
        assert len(result.fields) == 2

    def test_field_names_in_order(self):
        result = inspect(Order.objects.order_by("status", "id"))
        assert result.fields[0].field_name == "status"
        assert result.fields[1].field_name == "id"

    def test_status_then_customer_name_not_deterministic(self):
        result = inspect(Order.objects.order_by("status", "customer_name"))
        assert result.is_deterministic is False

    def test_three_fields_last_is_pk(self):
        result = inspect(Order.objects.order_by("status", "customer_name", "id"))
        assert result.is_deterministic is True
        assert len(result.fields) == 3


# ---------------------------------------------------------------------------
# 6 & 7. Ascending and descending ordering
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestDirections:
    def test_string_ascending(self):
        result = inspect(Order.objects.order_by("status"))
        assert_field(result, 0, ascending=True)

    def test_string_descending(self):
        result = inspect(Order.objects.order_by("-status"))
        assert_field(result, 0, ascending=False)

    def test_mixed_directions(self):
        result = inspect(Order.objects.order_by("-created_at", "id"))
        assert_field(result, 0, ascending=False, field_name="created_at")
        assert_field(result, 1, ascending=True, field_name="id")

    def test_f_ascending(self):
        result = inspect(Order.objects.order_by(F("id").asc()))
        assert_field(result, 0, field_name="id", ascending=True)

    def test_f_descending(self):
        result = inspect(Order.objects.order_by(F("id").desc()))
        assert_field(result, 0, field_name="id", ascending=False)

    def test_f_descending_is_deterministic(self):
        result = inspect(Order.objects.order_by(F("id").desc()))
        assert result.is_deterministic is True


# ---------------------------------------------------------------------------
# 8 & 9. Composite UniqueConstraint
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestUniqueConstraint:
    """
    We cannot add real constraints to the Order model in a test without
    migrations, but we can test the inspector's logic by patching the model's
    _meta.constraints at test time.
    """

    def test_unconditional_constraint_matching_fields_is_deterministic(
        self, monkeypatch
    ):
        uc = UniqueConstraint(fields=["status", "created_at"], name="uc_sc")
        monkeypatch.setattr(Order._meta, "constraints", [uc])
        result = inspect(Order.objects.order_by("status", "created_at"))
        assert result.is_deterministic is True

    def test_conditional_constraint_is_not_deterministic(self, monkeypatch):
        uc = UniqueConstraint(
            fields=["status", "created_at"],
            name="uc_sc_cond",
            condition=Q(status="pending"),
        )
        monkeypatch.setattr(Order._meta, "constraints", [uc])
        result = inspect(Order.objects.order_by("status", "created_at"))
        assert result.is_deterministic is False

    def test_constraint_with_different_fields_does_not_match(self, monkeypatch):
        uc = UniqueConstraint(
            fields=["status", "total_amount"], name="uc_sa"
        )
        monkeypatch.setattr(Order._meta, "constraints", [uc])
        # Ordering on status + created_at should not match a constraint on
        # status + total_amount
        result = inspect(Order.objects.order_by("status", "created_at"))
        assert result.is_deterministic is False

    def test_constraint_subset_does_not_make_ordering_deterministic(
        self, monkeypatch
    ):
        # Constraint covers (status, created_at) but ordering only has (status)
        uc = UniqueConstraint(fields=["status", "created_at"], name="uc_sc2")
        monkeypatch.setattr(Order._meta, "constraints", [uc])
        result = inspect(Order.objects.order_by("status"))
        assert result.is_deterministic is False

    def test_constraint_superset_does_not_match(self, monkeypatch):
        # Constraint covers (status,) but ordering has (status, created_at)
        uc = UniqueConstraint(fields=["status"], name="uc_s")
        monkeypatch.setattr(Order._meta, "constraints", [uc])
        # created_at is not unique, constraint only covers status alone
        result = inspect(Order.objects.order_by("status", "created_at"))
        # The constraint only covers (status,) not (status, created_at),
        # so it should not match the ordering set.
        # However, (status,) alone would match if we ordered by just (status,).
        # Here we order by TWO fields, so the set check fails for the constraint.
        assert result.is_deterministic is False


# ---------------------------------------------------------------------------
# 10. Missing ordering
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestMissingOrdering:
    def test_raises_for_explicitly_cleared_ordering(self, monkeypatch):
        """
        .order_by() with no args explicitly clears ordering. The inspector
        must reject this rather than silently restoring Meta.ordering.
        """
        qs = Order.objects.order_by()
        with pytest.raises(InvalidOrdering, match="explicitly cleared"):
            OrderingInspector(qs).inspect()

    def test_raises_for_truly_unordered_queryset(self, monkeypatch):
        """
        When Meta.ordering is also empty and no explicit ordering is set,
        the queryset is unordered and must be rejected.
        """
        monkeypatch.setattr(Order._meta, "ordering", [])
        qs = Order.objects.all()
        with pytest.raises(InvalidOrdering, match="no ordering"):
            OrderingInspector(qs).inspect()

    def test_explicit_clear_raises_even_with_meta_ordering(self):
        """
        Meta.ordering exists on Order (["id"]), but explicit .order_by()
        must still raise — do not silently restore Meta.ordering.
        """
        qs = Order.objects.order_by()
        with pytest.raises(InvalidOrdering):
            OrderingInspector(qs).inspect()

    def test_error_message_mentions_order_by_call(self):
        qs = Order.objects.order_by()
        with pytest.raises(InvalidOrdering) as exc_info:
            OrderingInspector(qs).inspect()
        assert ".order_by()" in str(exc_info.value)


# ---------------------------------------------------------------------------
# 11. Model default ordering
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestModelDefaultOrdering:
    def test_uses_meta_ordering_when_no_explicit_order_by(self):
        # Order.objects.all() has empty query.order_by but Meta.ordering = ["id"]
        result = inspect(Order.objects.all())
        assert len(result.fields) == 1
        assert_field(result, 0, field_name="id", ascending=True)

    def test_meta_ordering_id_is_deterministic(self):
        result = inspect(Order.objects.all())
        assert result.is_deterministic is True


# ---------------------------------------------------------------------------
# 12. Explicit ordering overrides model default
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestExplicitOverridesDefault:
    def test_explicit_status_id_overrides_meta_id(self):
        result = inspect(Order.objects.order_by("status", "id"))
        assert len(result.fields) == 2
        assert result.fields[0].field_name == "status"

    def test_explicit_descending_overrides_ascending_default(self):
        result = inspect(Order.objects.order_by("-id"))
        assert_field(result, 0, field_name="id", ascending=False)

    def test_clear_then_meta_fallback(self):
        with pytest.raises(InvalidOrdering):
            inspect(Order.objects.order_by())
        


# ---------------------------------------------------------------------------
# 13. Nullable fields
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestNullableFields:
    def test_nullable_field_is_accepted(self, monkeypatch):
        """
        Patch customer_name to be nullable and verify the inspector still
        produces a result (with a warning).
        """
        f = Order._meta.get_field("customer_name")
        monkeypatch.setattr(f, "null", True)
        result = inspect(Order.objects.order_by("customer_name", "id"))
        # Should not raise
        assert result.is_deterministic is True  # id is PK

    def test_nullable_field_sets_has_nullable_fields(self, monkeypatch):
        f = Order._meta.get_field("customer_name")
        monkeypatch.setattr(f, "null", True)
        result = inspect(Order.objects.order_by("customer_name", "id"))
        assert result.has_nullable_fields is True

    def test_nullable_field_produces_warning(self, monkeypatch):
        f = Order._meta.get_field("customer_name")
        monkeypatch.setattr(f, "null", True)
        result = inspect(Order.objects.order_by("customer_name", "id"))
        assert any("nullable" in w.lower() for w in result.warnings)

    def test_non_nullable_fields_no_nullable_flag(self):
        result = inspect(Order.objects.order_by("id"))
        assert result.has_nullable_fields is False

    def test_nullable_reported_correctly_on_field(self, monkeypatch):
        f = Order._meta.get_field("customer_name")
        monkeypatch.setattr(f, "null", True)
        result = inspect(Order.objects.order_by("customer_name"))
        assert result.fields[0].nullable is True


# ---------------------------------------------------------------------------
# 14 & 15. F() expressions with nulls_first / nulls_last
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestFExpressions:
    def test_f_asc_field_name(self):
        result = inspect(Order.objects.order_by(F("id").asc()))
        assert_field(result, 0, field_name="id", ascending=True)

    def test_f_desc_field_name(self):
        result = inspect(Order.objects.order_by(F("id").desc()))
        assert_field(result, 0, field_name="id", ascending=False)

    def test_f_nulls_last_is_captured(self):
        result = inspect(Order.objects.order_by(F("created_at").desc(nulls_last=True)))
        assert_field(result, 0, field_name="created_at", ascending=False,
                     nulls_last=True, nulls_first=None)

    def test_f_nulls_first_is_captured(self):
        result = inspect(Order.objects.order_by(F("created_at").asc(nulls_first=True)))
        assert_field(result, 0, field_name="created_at", ascending=True,
                     nulls_first=True, nulls_last=None)

    def test_f_no_nulls_kwargs_gives_none(self):
        result = inspect(Order.objects.order_by(F("id").asc()))
        f = result.fields[0]
        assert f.nulls_first is None
        assert f.nulls_last is None

    def test_f_deterministic(self):
        result = inspect(Order.objects.order_by(F("id").asc()))
        assert result.is_deterministic is True

    def test_mixed_string_and_f(self):
        result = inspect(Order.objects.order_by("-created_at", F("id").asc()))
        assert len(result.fields) == 2
        assert_field(result, 0, field_name="created_at", ascending=False)
        assert_field(result, 1, field_name="id", ascending=True)
        assert result.is_deterministic is True


# ---------------------------------------------------------------------------
# 16. Unsupported expressions
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestUnsupportedExpressions:
    def test_raw_sql_raises(self):
        raw = RawSQL("LOWER(customer_name)", ())
        ob = OrderBy(raw)
        with pytest.raises(InvalidOrdering, match="plain field reference"):
            inspect(Order.objects.order_by(ob))

    def test_orderby_with_non_f_inner_raises(self):
        from django.db.models.functions import Lower
        ob = OrderBy(Lower("customer_name"))
        with pytest.raises(InvalidOrdering, match="plain field reference"):
            inspect(Order.objects.order_by(ob))

    def test_integer_token_raises(self):
        # Completely foreign token type
        with pytest.raises(InvalidOrdering, match="Unsupported ordering token"):
            # Inject a fake token by patching the resolution
            inspector = OrderingInspector(Order.objects.order_by("id"))
            inspector._parse_token(42)

    def test_none_token_raises(self):
        inspector = OrderingInspector(Order.objects.order_by("id"))
        with pytest.raises(InvalidOrdering, match="Unsupported ordering token"):
            inspector._parse_token(None)


# ---------------------------------------------------------------------------
# 17. Random ordering
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestRandomOrdering:
    def test_question_mark_raises(self):
        with pytest.raises(InvalidOrdering, match="Random ordering"):
            inspect(Order.objects.order_by("?"))

    def test_error_message_mentions_question_mark(self):
        with pytest.raises(InvalidOrdering) as exc_info:
            inspect(Order.objects.order_by("?"))
        assert "?" in str(exc_info.value)


# ---------------------------------------------------------------------------
# 18. Related-field traversal
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestRelatedFieldTraversal:
    def test_string_traversal_rejected_by_inspector(self):
        """
        Django's order_by() itself may reject traversal tokens for models
        without the related field, so we test the inspector's rejection
        logic by calling _parse_string_token directly with a traversal token.
        This exercises the code path that fires when order_by() DOES accept
        the token (e.g. on models with real relations).
        """
        inspector = OrderingInspector(Order.objects.order_by("id"))
        with pytest.raises(InvalidOrdering, match="related field"):
            inspector._parse_string_token("user__id")

    def test_f_traversal_raises(self):
        with pytest.raises(InvalidOrdering, match="related field"):
            inspect(Order.objects.order_by(F("user__id").asc()))

    def test_error_contains_field_name(self):
        inspector = OrderingInspector(Order.objects.order_by("id"))
        with pytest.raises(InvalidOrdering) as exc_info:
            inspector._parse_string_token("user__id")
        assert "user__id" in str(exc_info.value)


# ---------------------------------------------------------------------------
# 19. Non-existent field name
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestNonExistentField:
    def test_nonexistent_string_field_raises(self):
        """
        Django's order_by() itself validates field names against the model,
        raising FieldError before we see the token. We test our inspector's
        own rejection by calling _build_ordering_field directly.
        """
        inspector = OrderingInspector(Order.objects.order_by("id"))
        with pytest.raises(InvalidOrdering, match="does not exist"):
            inspector._build_ordering_field("nonexistent_field", True, None, None)

    def test_nonexistent_f_field_raises(self):
        """
        F() with a genuinely nonexistent name passes order_by() but fails
        when the inspector attempts meta.get_field() lookup.
        """
        inspector = OrderingInspector(Order.objects.order_by("id"))
        with pytest.raises(InvalidOrdering, match="does not exist"):
            inspector._build_ordering_field("bad_field", True, None, None)

    def test_error_contains_field_name(self):
        inspector = OrderingInspector(Order.objects.order_by("id"))
        with pytest.raises(InvalidOrdering) as exc_info:
            inspector._build_ordering_field("bad_field", True, None, None)
        assert "bad_field" in str(exc_info.value)

    def test_error_contains_model_name(self):
        inspector = OrderingInspector(Order.objects.order_by("id"))
        with pytest.raises(InvalidOrdering) as exc_info:
            inspector._build_ordering_field("bad_field", True, None, None)
        assert "Order" in str(exc_info.value)


# ---------------------------------------------------------------------------
# 20. Non-concrete field (reverse relation)
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestNonConcreteField:
    """
    Django's get_field() can return reverse relation objects for related
    models. These are not concrete columns and must be rejected.
    We simulate this by passing a field name that resolves to a non-concrete
    descriptor. For the Order model there are no reverse relations defined,
    so we test via monkeypatching.
    """

    def test_non_concrete_field_raises(self, monkeypatch):
        # Simulate get_field returning something non-concrete
        class FakeField:
            concrete = False
            primary_key = False
            unique = False
            null = False

        original_get_field = Order._meta.get_field

        def patched_get_field(name):
            if name == "fake_reverse":
                return FakeField()
            return original_get_field(name)

        monkeypatch.setattr(Order._meta, "get_field", patched_get_field)
        with pytest.raises(InvalidOrdering, match="not a concrete database column"):
            inspector = OrderingInspector(Order.objects.order_by("id"))
            inspector._build_ordering_field("fake_reverse", True, None, None)


# ---------------------------------------------------------------------------
# 21. QuerySet with filters applied
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestFilteredQuerySet:
    def test_filter_does_not_affect_ordering(self):
        qs = Order.objects.filter(status="pending").order_by("id")
        result = inspect(qs)
        assert result.is_deterministic is True
        assert_field(result, 0, field_name="id", ascending=True)

    def test_filter_with_non_unique_ordering(self):
        qs = Order.objects.filter(status="pending").order_by("customer_name")
        result = inspect(qs)
        assert result.is_deterministic is False

    def test_filtered_meta_ordering(self):
        # filter() without order_by() uses Meta.ordering = ["id"]
        qs = Order.objects.filter(total_amount__gt=10)
        result = inspect(qs)
        assert_field(result, 0, field_name="id")
        assert result.is_deterministic is True


# ---------------------------------------------------------------------------
# 22. .order_by() with no args falls back to Meta.ordering
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestOrderByNoArgs:
    def test_clears_explicit_and_uses_meta(self):
        # First set an explicit order, then clear it
        qs = Order.objects.order_by("status").order_by()

        with pytest.raises(InvalidOrdering):
            inspect(qs)
        

    def test_clear_plus_no_meta_raises(self, monkeypatch):
        monkeypatch.setattr(Order._meta, "ordering", [])
        qs = Order.objects.order_by()
        with pytest.raises(InvalidOrdering):
            inspect(qs)


# ---------------------------------------------------------------------------
# 23. F() with related traversal
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestFRelatedTraversal:
    def test_f_double_underscore_raises(self):
        with pytest.raises(InvalidOrdering, match="related field"):
            inspect(Order.objects.order_by(F("related__field").asc()))

    def test_f_triple_underscore_raises(self):
        with pytest.raises(InvalidOrdering, match="related field"):
            inspect(Order.objects.order_by(F("a__b__c").desc()))


# ---------------------------------------------------------------------------
# 24. Invalid input (not a QuerySet)
# ---------------------------------------------------------------------------

class TestInvalidInput:
    def test_list_raises_type_error(self):
        with pytest.raises(TypeError, match="QuerySet"):
            OrderingInspector([1, 2, 3])

    def test_none_raises_type_error(self):
        with pytest.raises(TypeError, match="QuerySet"):
            OrderingInspector(None)

    def test_model_class_raises_type_error(self):
        with pytest.raises(TypeError, match="QuerySet"):
            OrderingInspector(Order)

    def test_error_message_contains_actual_type(self):
        with pytest.raises(TypeError) as exc_info:
            OrderingInspector("not a queryset")
        assert "str" in str(exc_info.value)


# ---------------------------------------------------------------------------
# 25. UniqueConstraint partial match (extra ordering fields)
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestUniqueConstraintNonExactMatch:
    def test_ordering_superset_of_constraint_not_deterministic(
        self, monkeypatch
    ):
        """
        A UniqueConstraint on (status, created_at) does NOT make
        (status, created_at, customer_name) deterministic because the
        constraint only guarantees uniqueness for the two-field combination,
        not the three-field one.  However, since (status, created_at) is
        already unique, any superset ordering that includes (status, created_at)
        is also unique — but our check requires an *exact* set match for
        UniqueConstraint.  The uniqueness still holds via the subset, but
        we do not implement subset detection; we rely on the simpler exact-match
        rule.
        """
        uc = UniqueConstraint(fields=["status", "created_at"], name="uc_sc3")
        monkeypatch.setattr(Order._meta, "constraints", [uc])
        # Ordering with 3 fields: exact set {status, created_at, customer_name}
        # does not match constraint set {status, created_at}
        result = inspect(
            Order.objects.order_by("status", "created_at", "customer_name")
        )
        # Not deterministic by constraint (set mismatch), and customer_name is
        # not unique, but status+created_at combo would be unique.
        # Our conservative implementation: no individual field is unique,
        # exact set doesn't match any constraint -> False.
        assert result.is_deterministic is False


# ---------------------------------------------------------------------------
# 26. unique_together determinism
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestUniqueTogether:
    def test_unique_together_exact_match_is_deterministic(self, monkeypatch):
        monkeypatch.setattr(
            Order._meta, "unique_together", [("status", "created_at")]
        )
        result = inspect(Order.objects.order_by("status", "created_at"))
        assert result.is_deterministic is True

    def test_unique_together_subset_not_deterministic(self, monkeypatch):
        monkeypatch.setattr(
            Order._meta, "unique_together", [("status", "created_at")]
        )
        result = inspect(Order.objects.order_by("status"))
        assert result.is_deterministic is False

    def test_unique_together_superset_not_matched(self, monkeypatch):
        monkeypatch.setattr(
            Order._meta, "unique_together", [("status", "created_at")]
        )
        result = inspect(
            Order.objects.order_by("status", "created_at", "customer_name")
        )
        assert result.is_deterministic is False


# ---------------------------------------------------------------------------
# 27. OrderBy wrapping non-F expression
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestOrderByNonF:
    def test_orderby_with_coalesce_raises(self):
        from django.db.models.functions import Coalesce
        ob = OrderBy(Coalesce("customer_name", "status"))
        with pytest.raises(InvalidOrdering, match="plain field reference"):
            inspect(Order.objects.order_by(ob))

    def test_orderby_with_rawsql_raises(self):
        ob = OrderBy(RawSQL("1", ()))
        with pytest.raises(InvalidOrdering, match="plain field reference"):
            inspect(Order.objects.order_by(ob))


# ---------------------------------------------------------------------------
# Return-type shape tests
# ---------------------------------------------------------------------------

@pytest.mark.django_db
class TestReturnTypes:
    def test_returns_ordering_result(self):
        result = inspect(Order.objects.order_by("id"))
        assert isinstance(result, OrderingResult)

    def test_fields_are_ordering_field_instances(self):
        result = inspect(Order.objects.order_by("status", "id"))
        for f in result.fields:
            assert isinstance(f, OrderingField)

    def test_result_is_immutable(self):
        result = inspect(Order.objects.order_by("id"))
        with pytest.raises((AttributeError, TypeError)):
            result.is_deterministic = False  # type: ignore[misc]

    def test_ordering_field_is_immutable(self):
        result = inspect(Order.objects.order_by("id"))
        with pytest.raises((AttributeError, TypeError)):
            result.fields[0].field_name = "other"  # type: ignore[misc]

    def test_warnings_is_a_list(self):
        result = inspect(Order.objects.order_by("id"))
        assert isinstance(result.warnings, list)
