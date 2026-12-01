"""
querypilot — reusable Django keyset pagination library.

Public API
----------
Phase 1:
    OrderingInspector, OrderingField, OrderingResult, InvalidOrdering

Phase 2:
    KeysetPaginator, KeysetPage
    KeysetCursor, BadCursorToken, BadCursorValue
    build_forward_predicate, build_backward_predicate, UnsupportedOrdering

Phase 3:
    CountlessPaginator, CountlessPage
"""

from querypilot.ordering import (
    InvalidOrdering,
    OrderingField,
    OrderingInspector,
    OrderingResult,
)
from querypilot.cursor import BadCursorToken, BadCursorValue, KeysetCursor
from querypilot.pages import KeysetPage
from querypilot.predicate import UnsupportedOrdering, build_backward_predicate, build_forward_predicate
from querypilot.paginator import KeysetPaginator
from querypilot.countless import CountlessPage, CountlessPaginator

__all__ = [
    # Phase 1
    "InvalidOrdering",
    "OrderingField",
    "OrderingInspector",
    "OrderingResult",
    # Phase 2
    "BadCursorToken",
    "BadCursorValue",
    "KeysetCursor",
    "KeysetPage",
    "KeysetPaginator",
    "UnsupportedOrdering",
    "build_backward_predicate",
    "build_forward_predicate",
    # Phase 3
    "CountlessPage",
    "CountlessPaginator",
]
