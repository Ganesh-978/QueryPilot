"""
Tests for BenchmarkEngine.
"""

import pytest

from pagination.benchmark import BenchmarkEngine, DatasetMismatch
from pagination.models import Order
from pagination.tests.conftest import make_orders


@pytest.mark.django_db
class TestBenchmarkEngine:
    def _make_1000(self):
        make_orders(1000)

    def test_raises_dataset_mismatch_when_count_differs(self, orders_100):
        with pytest.raises(DatasetMismatch) as exc_info:
            BenchmarkEngine(dataset_size=1000, page_size=20, page_depths=[1], iterations=2)
        assert exc_info.value.current_count == 100
        assert exc_info.value.requested == 1000

    def test_runs_without_error(self, db):
        self._make_1000()
        engine = BenchmarkEngine(dataset_size=1000, page_size=20, page_depths=[1], iterations=2)
        result = engine.run()
        assert result is not None

    def test_result_has_one_entry_per_method_and_depth(self, db):
        self._make_1000()
        depths = [1, 5]
        engine = BenchmarkEngine(dataset_size=1000, page_size=20, page_depths=depths, iterations=2)
        result = engine.run()
        # 2 depths × 2 methods = 4 entries
        assert len(result.results) == 4

    def test_all_methods_present(self, db):
        self._make_1000()
        engine = BenchmarkEngine(dataset_size=1000, page_size=20, page_depths=[1], iterations=2)
        result = engine.run()
        methods = {r.method for r in result.results}
        assert methods == {"offset", "cursor"}

    def test_median_time_is_positive(self, db):
        self._make_1000()
        engine = BenchmarkEngine(dataset_size=1000, page_size=20, page_depths=[1], iterations=2)
        result = engine.run()
        for r in result.results:
            assert r.median_time_ms > 0, f"Non-positive median for {r.method} @ depth {r.page_depth}"

    def test_min_lte_median_lte_max(self, db):
        self._make_1000()
        engine = BenchmarkEngine(dataset_size=1000, page_size=20, page_depths=[1], iterations=3)
        result = engine.run()
        for r in result.results:
            assert r.min_time_ms <= r.median_time_ms <= r.max_time_ms

    def test_result_count_matches_page_size(self, db):
        self._make_1000()
        engine = BenchmarkEngine(dataset_size=1000, page_size=20, page_depths=[1], iterations=2)
        result = engine.run()
        for r in result.results:
            assert r.result_count == 20

    def test_limitations_list_is_non_empty(self, db):
        self._make_1000()
        engine = BenchmarkEngine(dataset_size=1000, page_size=20, page_depths=[1], iterations=2)
        result = engine.run()
        assert len(result.limitations) > 0

    def test_all_limitations_are_strings(self, db):
        self._make_1000()
        engine = BenchmarkEngine(dataset_size=1000, page_size=20, page_depths=[1], iterations=2)
        result = engine.run()
        for lim in result.limitations:
            assert isinstance(lim, str)

    def test_deep_page_depth_works(self, db):
        self._make_1000()
        # Page 40 with page_size 20 = offset 780 — well within 1000 rows
        engine = BenchmarkEngine(dataset_size=1000, page_size=20, page_depths=[40], iterations=2)
        result = engine.run()
        assert len(result.results) == 2  # offset + cursor

    def test_page_depth_at_boundary(self, db):
        self._make_1000()
        # Page 50 with page_size 20 = last full page
        engine = BenchmarkEngine(dataset_size=1000, page_size=20, page_depths=[50], iterations=2)
        result = engine.run()
        for r in result.results:
            assert r.result_count >= 1

    def test_dataset_mismatch_attributes(self, orders_100):
        with pytest.raises(DatasetMismatch) as exc_info:
            BenchmarkEngine(dataset_size=10000, page_size=20,
                            page_depths=[1], iterations=2)
        # Only check that the exception carries correct info
        exc = exc_info.value
        assert exc.current_count == 100

    def test_multiple_depths_all_have_entries(self, db):
        self._make_1000()
        depths = [1, 2, 3, 4, 5]
        engine = BenchmarkEngine(dataset_size=1000, page_size=20, page_depths=depths, iterations=2)
        result = engine.run()
        for depth in depths:
            offset_r = next((r for r in result.results if r.method == "offset" and r.page_depth == depth), None)
            cursor_r = next((r for r in result.results if r.method == "cursor" and r.page_depth == depth), None)
            assert offset_r is not None, f"No offset result for depth {depth}"
            assert cursor_r is not None, f"No cursor result for depth {depth}"

    def test_invalid_engine_inputs_rejected(self, db):
        self._make_1000()
        with pytest.raises(ValueError, match="page_size"):
            BenchmarkEngine(dataset_size=1000, page_size=99, page_depths=[1], iterations=2)
        with pytest.raises(ValueError, match="page_depths"):
            BenchmarkEngine(dataset_size=1000, page_size=20, page_depths=[], iterations=2)
        with pytest.raises(ValueError, match="page_depths"):
            BenchmarkEngine(dataset_size=1000, page_size=20, page_depths=[0], iterations=2)
        with pytest.raises(ValueError, match="iterations"):
            BenchmarkEngine(dataset_size=1000, page_size=20, page_depths=[1], iterations=1)
        with pytest.raises(ValueError, match="methods"):
            BenchmarkEngine(dataset_size=1000, page_size=20, page_depths=[1], iterations=2, methods=[])
        with pytest.raises(ValueError, match="Invalid benchmark method"):
            BenchmarkEngine(dataset_size=1000, page_size=20, page_depths=[1], iterations=2, methods=["bogus"])

    def test_limitations_disclose_sqlite_and_keyset_notes(self, db):
        self._make_1000()
        engine = BenchmarkEngine(
            dataset_size=1000,
            page_size=20,
            page_depths=[1],
            iterations=2,
            methods=["offset", "cursor", "keyset", "countless"],
        )
        result = engine.run()
        combined = " ".join(result.limitations).lower()
        assert "sqlite" in combined
        assert "postgresql" in combined
        assert "created_at" in combined
