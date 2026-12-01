"""Verification that QueryPilot Core public APIs work without Lab dependencies."""

from django.conf import settings

import querypilot
from querypilot import (
    BadCursorToken,
    BadCursorValue,
    CountlessPage,
    CountlessPaginator,
    InvalidOrdering,
    KeysetCursor,
    KeysetPage,
    KeysetPaginator,
    OrderingField,
    OrderingInspector,
    OrderingResult,
    UnsupportedOrdering,
    build_backward_predicate,
    build_forward_predicate,
)


def test_public_exports_match_all():
    for name in querypilot.__all__:
        assert hasattr(querypilot, name)
    assert BadCursorToken is not None
    assert BadCursorValue is not None
    assert CountlessPage is not None
    assert CountlessPaginator is not None
    assert InvalidOrdering is not None
    assert KeysetCursor is not None
    assert KeysetPage is not None
    assert KeysetPaginator is not None
    assert OrderingField is not None
    assert OrderingInspector is not None
    assert OrderingResult is not None
    assert UnsupportedOrdering is not None
    assert build_backward_predicate is not None
    assert build_forward_predicate is not None


def test_isolated_settings_has_no_lab_apps():
    if settings.SETTINGS_MODULE in ("tests.settings", "tests.postgres_settings"):
        assert "pagination" not in settings.INSTALLED_APPS
        assert "config" not in settings.INSTALLED_APPS
