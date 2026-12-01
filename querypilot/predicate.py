"""
querypilot.predicate — Build Django ORM Q-object keyset predicates.

Given an ``OrderingResult`` (from ``OrderingInspector``) and a dict of
boundary values extracted from a cursor, this module produces the ``Q``
expression that selects the correct "next" or "previous" page.

Algorithm — lexicographic inequality
--------------------------------------
For ordering ``[f0 ASC, f1 ASC, f2 ASC]`` with boundary values
``{f0: a, f1: b, f2: c}``, the forward predicate is:

    (f0 > a)
    OR (f0 = a AND f1 > b)
    OR (f0 = a AND f1 = b AND f2 > c)

This is the standard "row value" expansion that most SQL databases do not
support natively via the ORM, so we expand it manually with ``Q`` objects.

For descending fields the strict-inequality operator flips:

    ASC  field → ``__gt`` (forward)  / ``__lt`` (backward)
    DESC field → ``__lt`` (forward)  / ``__gt`` (backward)

Mixed directions are handled per-field independently.

Backward predicate
------------------
The backward predicate mirrors the forward predicate with all comparisons
inverted.  Results fetched using the backward predicate are returned in
database-ordered form (which is the reverse of the desired presentation order),
so the caller is responsible for reversing the list before returning to the
client.

Nullable fields
---------------
This module does **not** support nullable ordering fields.  Callers must
ensure ``ordering_result.has_nullable_fields`` is ``False`` before calling
these functions.  If a nullable field is present, ``UnsupportedOrdering`` is
raised.

Usage
-----
::

    from querypilot.predicate import build_forward_predicate, build_backward_predicate

    q = build_forward_predicate(ordering_result, cursor_values)
    next_rows = queryset.filter(q)[:page_size + 1]
"""

from __future__ import annotations

from django.db.models import Q

from querypilot.ordering import OrderingResult


class UnsupportedOrdering(Exception):
    """
    Raised when the ordering configuration is not supported by the predicate
    builder.  Currently raised for nullable ordering fields.
    """


def _strict_gt_lookup(field_name: str, ascending: bool, backward: bool) -> str:
    """
    Return the Django ORM lookup suffix for a strict-greater-than comparison.

    Parameters
    ----------
    field_name:
        Not used directly; kept for clarity in callers.
    ascending:
        ``True`` if the field sorts ascending.
    backward:
        ``True`` if we are building a backward (prev-page) predicate.

    For forward navigation:
      ASC  → ``__gt``
      DESC → ``__lt``
    For backward navigation, everything flips:
      ASC  → ``__lt``
      DESC → ``__gt``
    """
    if not backward:
        return "__gt" if ascending else "__lt"
    else:
        return "__lt" if ascending else "__gt"


def _build_predicate(
    ordering_result: OrderingResult,
    cursor_values: dict,
    backward: bool,
) -> Q:
    """
    Build the lexicographic keyset predicate.

    This is the shared implementation for both forward and backward predicates.
    The ``backward`` flag flips all comparison operators.
    """
    if ordering_result.has_nullable_fields:
        nullable_names = [
            f.field_name for f in ordering_result.fields if f.nullable
        ]
        raise UnsupportedOrdering(
            f"Keyset pagination does not support nullable ordering fields: "
            f"{nullable_names!r}. NULL comparison semantics vary between "
            "databases. Remove nullable fields from the ordering or use a "
            "non-nullable tiebreaker."
        )

    fields = ordering_result.fields

    # Validate that all ordering fields are present in cursor_values.
    missing = [f.field_name for f in fields if f.field_name not in cursor_values]
    if missing:
        raise ValueError(
            f"Cursor values are missing for ordering fields: {missing!r}. "
            "Cursor values must cover every field in the ordering."
        )

    # Build the OR of prefix-equality-then-strict-inequality clauses.
    #
    # For fields [f0, f1, f2] the predicate is:
    #   (f0 > v0)
    #   OR (f0 = v0 AND f1 > v1)
    #   OR (f0 = v0 AND f1 = v1 AND f2 > v2)
    #
    # We accumulate the prefix-equality part as we iterate.

    combined = Q()  # starts as an empty Q (matches nothing with OR)

    for i, of in enumerate(fields):
        # Prefix: f0 = v0 AND f1 = v1 AND ... AND f_{i-1} = v_{i-1}
        prefix = Q()
        for j in range(i):
            pf = fields[j]
            prefix &= Q(**{pf.field_name: cursor_values[pf.field_name]})

        # Strict inequality on field i
        lookup = _strict_gt_lookup(of.field_name, of.ascending, backward)
        strict = Q(**{of.field_name + lookup: cursor_values[of.field_name]})

        clause = prefix & strict
        combined |= clause

    return combined


def build_forward_predicate(
    ordering_result: OrderingResult,
    cursor_values: dict,
) -> Q:
    """
    Build the ORM filter predicate that selects records **after** the cursor.

    Parameters
    ----------
    ordering_result:
        The resolved ordering from ``OrderingInspector.inspect()``.
    cursor_values:
        Dict mapping each ordering field name to its boundary value.  Must
        contain an entry for every field in ``ordering_result.fields``.

    Returns
    -------
    Q
        A Django ``Q`` object to pass to ``queryset.filter()``.

    Raises
    ------
    UnsupportedOrdering
        If any ordering field is nullable.
    ValueError
        If ``cursor_values`` is missing entries for ordering fields.
    """
    return _build_predicate(ordering_result, cursor_values, backward=False)


def build_backward_predicate(
    ordering_result: OrderingResult,
    cursor_values: dict,
) -> Q:
    """
    Build the ORM filter predicate that selects records **before** the cursor.

    The result list must be reversed by the caller to restore the original
    ordering direction for the client.

    Parameters
    ----------
    ordering_result:
        The resolved ordering from ``OrderingInspector.inspect()``.
    cursor_values:
        Dict mapping each ordering field name to its boundary value.

    Returns
    -------
    Q
        A Django ``Q`` object for use with ``queryset.filter()``.

    Raises
    ------
    UnsupportedOrdering
        If any ordering field is nullable.
    ValueError
        If ``cursor_values`` is missing entries for ordering fields.
    """
    return _build_predicate(ordering_result, cursor_values, backward=True)
