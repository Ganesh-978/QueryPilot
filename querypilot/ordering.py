"""
querypilot.ordering — QuerySet ordering analysis for keyset pagination.

The core responsibility of this module is to answer one question reliably:
"Is this QuerySet ordered in a way that makes stable, correct keyset
pagination possible?"

Supported ordering tokens
--------------------------
Only two token shapes are supported:

  1. Plain strings — ``"field_name"`` (ascending) or ``"-field_name"`` (descending).
     These are the tokens produced by ``queryset.order_by("field")`` and by
     ``Meta.ordering``.

  2. ``OrderBy(F("field_name"), ...)`` expressions — produced by
     ``queryset.order_by(F("field").asc())``,
     ``queryset.order_by(F("field").desc(nulls_last=True))``, etc.
     The inner expression must be a plain ``F`` referencing a concrete model field.

Unsupported token shapes (rejected with ``InvalidOrdering``)
-------------------------------------------------------------
- Arbitrary SQL expressions: ``RawSQL``, ``Func``, ``Coalesce``, ``Case``,
  ``ExpressionWrapper``, ``Concat``, or any annotation that is not a plain
  field reference.
- Traversal lookups: ``"related_model__field"`` style strings are rejected
  because the referenced field belongs to a different model and its uniqueness
  cannot be determined from the base queryset's model alone.
- Random ordering: ``"?"`` is rejected.
- ``OrderBy`` wrapping any expression that is not a plain ``F(field)``.

Uniqueness determination (conservative)
-----------------------------------------
A sequence of ordering fields establishes a *deterministic unique ordering* if
and only if at least one of the following holds:

  - One of the ordering fields has ``field.primary_key = True``.
  - One of the ordering fields has ``field.unique = True``.
  - The *set* of ordering field names is exactly covered by an unconditional
    ``UniqueConstraint`` on the model (``condition=None``).  Partial/conditional
    constraints are not considered because they only guarantee uniqueness for a
    subset of rows.
  - The *set* of ordering field names appears in ``Meta.unique_together``
    (deprecated but still supported in Django 6).

The check is conservative: a field that happens to have no duplicate values in
practice but is not declared unique is treated as non-unique.

Nullable fields
---------------
Nullable fields in the ordering are permitted but flagged.  NULL ordering
semantics differ between databases (SQLite: NULLs low on ASC, high on DESC).
When ``nulls_first`` or ``nulls_last`` are explicitly set on an ``OrderBy``
node, that is reflected in ``OrderingField.nulls_first`` /
``OrderingField.nulls_last`` and the caller is responsible for constructing
the correct SQL predicate.  The inspector does not refuse nullable fields
because doing so would block valid use cases (e.g. nullable sort columns with
an explicit PK tiebreaker).  Instead, ``OrderingResult.has_nullable_fields``
is set to ``True`` as a signal to callers.

Cleared ordering
-----------------
``queryset.order_by()`` with no arguments **explicitly** clears the queryset's
ordering.  This is distinguishable from a queryset that was never given an
explicit ordering (``Order.objects.all()``) via ``query.default_ordering``:
``True`` means "use ``Meta.ordering``", ``False`` means "explicitly cleared".

When ordering is explicitly cleared, ``InvalidOrdering`` is raised immediately,
regardless of ``Meta.ordering``.  Silently restoring ``Meta.ordering`` after
an explicit ``.order_by()`` call would be unexpected and could produce a
different ordering than the caller intended.

Nullable unique fields
-----------------------
A field with ``null=True`` and ``unique=True`` does **not** establish
deterministic ordering.  Most SQL databases (including SQLite and PostgreSQL)
permit multiple ``NULL`` values in a unique-constrained column.  Since
multiple ``NULL`` rows cannot be uniquely ordered, such a field is not
treated as a unique ordering key for the purpose of ``is_deterministic``.

Multi-table traversal
---------------------
Tokens containing ``"__"`` that look like related field lookups are rejected
unconditionally.  Detecting whether such a traversal ends on a unique field
would require recursive schema introspection across models, which is out of
scope for Phase 1.

Usage
------
::

    from querypilot.ordering import OrderingInspector, InvalidOrdering

    try:
        result = OrderingInspector(queryset).inspect()
    except InvalidOrdering as exc:
        # Handle unsupported / ambiguous ordering
        ...

    # result.fields: list of OrderingField
    # result.is_deterministic: bool — True if unique ordering is established
    # result.has_nullable_fields: bool — True if any field is nullable
    # result.warnings: list[str] — advisory messages (do not affect correctness)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from django.db.models import F, QuerySet
from django.db.models.constraints import UniqueConstraint
from django.db.models.expressions import OrderBy


# ---------------------------------------------------------------------------
# Public exceptions
# ---------------------------------------------------------------------------


class InvalidOrdering(Exception):
    """
    Raised when the QuerySet's ordering cannot be safely used for keyset
    pagination.

    The exception message describes the specific problem.  Callers should
    surface this message to developers (e.g. in an error response or log
    entry) so the ordering can be corrected.
    """


# ---------------------------------------------------------------------------
# Public result types
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class OrderingField:
    """
    A single resolved ordering field.

    Attributes
    ----------
    field_name:
        The concrete model field name (e.g. ``"id"``, ``"created_at"``).
    ascending:
        ``True`` if the field sorts ascending, ``False`` if descending.
    nullable:
        ``True`` if the underlying Django field has ``null=True``.
    nulls_first:
        When the ordering token was an ``OrderBy`` node and ``nulls_first``
        was explicitly set, this reflects that value.  ``None`` means the
        database default applies.
    nulls_last:
        Same as ``nulls_first`` but for ``NULLS LAST``.
    is_pk:
        ``True`` if this field is the model's primary key.
    is_unique:
        ``True`` if the field has ``unique=True`` or is the primary key.
    """

    field_name: str
    ascending: bool
    nullable: bool
    nulls_first: bool | None
    nulls_last: bool | None
    is_pk: bool
    is_unique: bool
    """``True`` if the field is non-nullable and has ``unique=True`` or is the
    primary key.  Nullable unique fields are excluded because most databases
    allow multiple NULLs in a UNIQUE column, making NULL rows unorderable."""


@dataclass(frozen=True)
class OrderingResult:
    """
    The resolved ordering analysis returned by ``OrderingInspector.inspect()``.

    Attributes
    ----------
    fields:
        Ordered list of resolved ``OrderingField`` instances.  This is the
        canonical ordering to use for keyset predicate construction.
    is_deterministic:
        ``True`` if the ordering establishes a unique, deterministic sequence
        over all rows.  Only ``True`` when at least one field is a primary key,
        has ``unique=True``, or the full set of fields is covered by an
        unconditional ``UniqueConstraint`` or ``unique_together``.
    has_nullable_fields:
        ``True`` if one or more ordering fields allow NULL values.  Callers
        must account for NULL handling when building keyset predicates.
    warnings:
        Advisory messages that do not prevent use but should be considered.
        Example: "Ordering contains nullable field 'created_at'. NULL ordering
        semantics differ between databases."
    """

    fields: list[OrderingField]
    is_deterministic: bool
    has_nullable_fields: bool
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Inspector
# ---------------------------------------------------------------------------


class OrderingInspector:
    """
    Analyses the ordering of a Django ``QuerySet`` and produces an
    ``OrderingResult`` suitable for keyset pagination.

    Parameters
    ----------
    queryset:
        Any Django ``QuerySet``.  The queryset is never evaluated; only its
        ``query.order_by`` attribute and the model's ``_meta`` are examined.

    Raises
    ------
    InvalidOrdering
        On construction if ``queryset`` is not a ``QuerySet``.
    """

    def __init__(self, queryset: QuerySet) -> None:
        if not isinstance(queryset, QuerySet):
            raise TypeError(
                f"OrderingInspector expects a QuerySet, got {type(queryset).__name__!r}."
            )
        self._queryset = queryset
        self._meta = queryset.model._meta

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def inspect(self) -> OrderingResult:
        """
        Analyse the queryset ordering and return an ``OrderingResult``.

        Raises
        ------
        InvalidOrdering
            If the ordering is missing, ambiguous, or contains unsupported
            expressions (see module docstring for the full list).
        """
        raw_tokens = self._resolve_tokens()

        if not raw_tokens:
            raise InvalidOrdering(
                "The QuerySet has no ordering. Keyset pagination requires a "
                "deterministic ordering. Add .order_by() with at least one "
                "field, or define Meta.ordering on the model."
            )

        ordering_fields = []
        field_names_seen: list[str] = []

        for token in raw_tokens:
            ordering_field = self._parse_token(token)
            ordering_fields.append(ordering_field)
            field_names_seen.append(ordering_field.field_name)

        is_deterministic = self._check_determinism(ordering_fields)
        nullable_fields = [f for f in ordering_fields if f.nullable]
        has_nullable = len(nullable_fields) > 0

        warnings: list[str] = []
        if has_nullable:
            names = ", ".join(repr(f.field_name) for f in nullable_fields)
            warnings.append(
                f"Ordering contains nullable field(s) {names}. NULL ordering "
                "semantics differ between databases (e.g. NULLs sort low on "
                "ascending in SQLite/PostgreSQL by default). Ensure the "
                "keyset predicate accounts for NULL values."
            )

        if not is_deterministic:
            warnings.append(
                "The ordering is not deterministic: no field in the ordering "
                "sequence is unique or a primary key, and no applicable "
                "UniqueConstraint or unique_together covers all ordering fields. "
                "Records with duplicate sort values may be skipped or repeated "
                "at page boundaries. Consider appending the primary key as a "
                "tiebreaker (e.g. .order_by('status', 'id'))."
            )

        return OrderingResult(
            fields=ordering_fields,
            is_deterministic=is_deterministic,
            has_nullable_fields=has_nullable,
            warnings=warnings,
        )

    # ------------------------------------------------------------------
    # Token resolution
    # ------------------------------------------------------------------

    def _resolve_tokens(self) -> tuple:
        """
        Return the effective ordering token tuple.

        Resolution rules:

        1. If ``query.order_by`` is non-empty, it is the caller's explicit
           ordering and is used as-is.
        2. If ``query.order_by`` is empty AND ``query.default_ordering`` is
           ``True`` (i.e. ordering was never explicitly set, not cleared),
           fall back to ``Meta.ordering``.
        3. If ``query.order_by`` is empty AND ``query.default_ordering`` is
           ``False`` (i.e. ``.order_by()`` was called with no arguments to
           deliberately clear ordering), raise ``InvalidOrdering`` immediately.
           Silently restoring ``Meta.ordering`` after an explicit clear would
           violate the caller's intent.
        4. If the resolved token list is still empty (e.g. ``Meta.ordering``
           is also ``[]``), raise ``InvalidOrdering``.
        """
        explicit = self._queryset.query.order_by
        if explicit:
            return explicit

        # Distinguish "never set" from "explicitly cleared"
        if not self._queryset.query.default_ordering:
            raise InvalidOrdering(
                "The QuerySet ordering was explicitly cleared with .order_by(). "
                "Keyset pagination requires a stable ordering. If you intended "
                "to use the model's default ordering, omit the .order_by() call. "
                "If you intended a specific ordering, pass it to .order_by() "
                "explicitly."
            )

        # Fall back to model's default ordering
        meta_ordering = self._meta.ordering
        if meta_ordering:
            return tuple(meta_ordering)
        return ()

    # ------------------------------------------------------------------
    # Token parsing
    # ------------------------------------------------------------------

    def _parse_token(self, token: Any) -> OrderingField:
        """
        Parse a single ordering token into an ``OrderingField``.

        Raises
        ------
        InvalidOrdering
            On any unsupported token shape.
        """
        if isinstance(token, str):
            return self._parse_string_token(token)
        if isinstance(token, OrderBy):
            return self._parse_orderby_token(token)
        raise InvalidOrdering(
            f"Unsupported ordering token {token!r} of type "
            f"{type(token).__name__!r}. Only plain field name strings "
            "(e.g. 'field', '-field') and OrderBy(F('field'), ...) "
            "expressions are supported."
        )

    def _parse_string_token(self, token: str) -> OrderingField:
        """Parse a plain string ordering token such as 'id' or '-created_at'."""
        if token == "?":
            raise InvalidOrdering(
                "Random ordering ('?') is not supported for keyset pagination."
            )

        if token.startswith("-"):
            ascending = False
            field_name = token[1:]
        else:
            ascending = True
            field_name = token

        # Reject related-field traversal (e.g. "user__created_at")
        if "__" in field_name:
            raise InvalidOrdering(
                f"Ordering by related field {token!r} is not supported. "
                "Keyset pagination requires ordering on concrete fields of "
                "the base model only."
            )

        return self._build_ordering_field(
            field_name=field_name,
            ascending=ascending,
            nulls_first=None,
            nulls_last=None,
        )

    def _parse_orderby_token(self, token: OrderBy) -> OrderingField:
        """
        Parse an ``OrderBy(F('field'), ...)`` token.

        Only ``OrderBy`` nodes whose inner expression is a plain ``F``
        referencing a concrete model field are supported.
        """
        inner = token.expression
        if not isinstance(inner, F):
            raise InvalidOrdering(
                f"Unsupported ordering expression {token!r}. Only "
                "OrderBy(F('field_name'), ...) expressions are supported — "
                "the inner expression must be a plain field reference (F), "
                "not an arbitrary SQL expression."
            )

        field_name = inner.name

        # F expressions can also encode related traversal via __
        if "__" in field_name:
            raise InvalidOrdering(
                f"Ordering by related field {field_name!r} via F() is not "
                "supported. Keyset pagination requires ordering on concrete "
                "fields of the base model only."
            )

        return self._build_ordering_field(
            field_name=field_name,
            ascending=not token.descending,
            nulls_first=token.nulls_first,
            nulls_last=token.nulls_last,
        )

    # ------------------------------------------------------------------
    # Field resolution
    # ------------------------------------------------------------------

    def _build_ordering_field(
        self,
        field_name: str,
        ascending: bool,
        nulls_first: bool | None,
        nulls_last: bool | None,
    ) -> OrderingField:
        """
        Look up ``field_name`` on the model and build an ``OrderingField``.

        Raises
        ------
        InvalidOrdering
            If ``field_name`` does not correspond to a concrete model field.
        """
        try:
            model_field = self._meta.get_field(field_name)
        except Exception:
            raise InvalidOrdering(
                f"Field {field_name!r} does not exist on model "
                f"{self._meta.label!r}. Check the field name in the "
                "ordering specification."
            )

        # Reject non-concrete fields (reverse relations, M2M, etc.)
        if not model_field.concrete:
            raise InvalidOrdering(
                f"Field {field_name!r} on model {self._meta.label!r} is not "
                "a concrete database column and cannot be used in keyset "
                "ordering."
            )

        is_pk = bool(model_field.primary_key)
        # A nullable unique field does NOT establish deterministic ordering:
        # most databases (including SQLite and PostgreSQL) allow multiple NULL
        # values in a UNIQUE column, so NULL rows are not uniquely orderable.
        # Only treat unique=True as sufficient when the field is NOT nullable.
        field_is_unique = bool(model_field.unique) or is_pk
        nullable = bool(model_field.null)
        is_unique = field_is_unique and not nullable

        return OrderingField(
            field_name=field_name,
            ascending=ascending,
            nullable=nullable,
            nulls_first=nulls_first,
            nulls_last=nulls_last,
            is_pk=is_pk,
            is_unique=is_unique,
        )

    # ------------------------------------------------------------------
    # Determinism check
    # ------------------------------------------------------------------

    def _check_determinism(self, fields: list[OrderingField]) -> bool:
        """
        Return ``True`` if the ordering is deterministically unique.

        Rules (any one is sufficient):

        1. Any field in the ordering is a primary key.
        2. Any field in the ordering has ``unique=True``.
        3. The set of field names exactly matches the fields of an
           unconditional ``UniqueConstraint`` on the model.
        4. The set of field names appears in ``Meta.unique_together``.
        """
        # Rules 1 & 2: individual unique / pk fields
        for f in fields:
            if f.is_pk or f.is_unique:
                return True

        field_names = frozenset(f.field_name for f in fields)

        # Rule 3: UniqueConstraint (unconditional only)
        for constraint in self._meta.constraints:
            if not isinstance(constraint, UniqueConstraint):
                continue
            if constraint.condition is not None:
                # Partial / conditional constraint — only guarantees uniqueness
                # for a subset of rows; cannot be used to establish global
                # ordering determinism.
                continue
            if frozenset(constraint.fields) == field_names:
                return True

        # Rule 4: unique_together (deprecated but still common)
        for together in self._meta.unique_together:
            if frozenset(together) == field_names:
                return True

        return False
