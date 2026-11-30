# QueryPilot — Implementation Tasks

Each task is independently verifiable. Tasks within a phase may be done in any order unless a dependency is noted.

---

## Phase 1 — Project Bootstrap

### Task 1.1 — Install dev dependencies
**Description:** Add `pytest`, `pytest-django`, and `hypothesis` to `pyproject.toml` as dev dependencies using `uv add --dev`.

**Commands:**
```
uv add --dev pytest pytest-django hypothesis
```

**Deliverables:**
- `pyproject.toml` updated with `[project.optional-dependencies]` dev group or `[dependency-groups]` dev group.
- `uv.lock` updated.

**Acceptance:** `uv run pytest --version` succeeds.

**Dependencies:** None.

---

### Task 1.2 — Configure pytest
**Description:** Add `[tool.pytest.ini_options]` to `pyproject.toml` (or create `pytest.ini`) with `DJANGO_SETTINGS_MODULE` and `python_files`/`python_classes`/`python_functions` patterns.

**Deliverables:**
- `pyproject.toml` or `pytest.ini` with:
  ```toml
  [tool.pytest.ini_options]
  DJANGO_SETTINGS_MODULE = "config.settings"
  python_files = ["tests/*.py", "tests/**/*.py"]
  ```

**Acceptance:** `uv run pytest` discovers and runs (even if 0 tests pass) without import errors.

**Dependencies:** Task 1.1.

---

### Task 1.3 — Wire `pagination` URLs into `config/urls.py`
**Description:** Create `pagination/urls.py` with placeholder patterns and include it in `config/urls.py`.

**Deliverables:**
- `pagination/urls.py` created (may be empty `urlpatterns = []` initially).
- `config/urls.py` updated with `path("", include("pagination.urls"))`.

**Acceptance:** `uv run python manage.py check` exits with no errors.

**Dependencies:** None.

---

### Task 1.4 — Add `DEFAULT_AUTO_FIELD` to settings
**Description:** Add `DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"` to `config/settings.py` to silence the system check warning.

**Acceptance:** `uv run python manage.py check` produces zero warnings.

**Dependencies:** None.

---

## Phase 2 — Data Layer

### Task 2.1 — Management command: `generate_orders`
**Description:** Create `pagination/management/commands/generate_orders.py` implementing `Command` with `--count` (choices: 1000, 10000, 50000) and `--clear` flag. Use `bulk_create` in batches of 1,000. Random data via Python `random`.

**Deliverables:**
- `pagination/management/__init__.py`
- `pagination/management/commands/__init__.py`
- `pagination/management/commands/generate_orders.py`

**Acceptance:**
- `uv run python manage.py generate_orders --count 1000 --clear` runs without error on a fresh DB and results in exactly 1,000 rows.
- Running again without `--clear` results in 2,000 rows.
- Running with an unsupported `--count` value exits with an error.

**Dependencies:** Task 1.4 (settings clean), existing `Order` model and migration applied.

---

### Task 2.2 — `pagination/serializers.py`
**Description:** Implement `serialize_order(order)`, which returns a plain dict with `id`, `customer_name`, `total_amount` (as `str`), `status`, `created_at` (ISO 8601 string).

**Acceptance:**
- `serialize_order(Order(...))` returns a dict with all five fields.
- `total_amount` is a string, not a `Decimal`.
- `created_at` is an ISO 8601 string.

**Dependencies:** Existing `Order` model.

---

## Phase 3 — Pagination Engine

### Task 3.1 — `OffsetPaginator`
**Description:** Implement `OffsetPaginator` in `pagination/paginator.py` as described in `design.md §3.1`.

**Deliverables:**
- `pagination/paginator.py` with `OffsetPaginator` class and `OffsetPage` dataclass/namedtuple.

**Acceptance:**
- `OffsetPaginator(Order.objects.all(), page_size=20).get_page(1)` on a 1,000-row dataset returns `total_count=1000`, `total_pages=50`, `has_previous=False`, `has_next=True`, and `len(results)==20`.
- `get_page(50)` returns the last 20 rows, `has_next=False`.
- `get_page(51)` returns `len(results)==0`, `has_next=False`.
- `execution_time_ms` is a positive float.
- `sql` is a non-empty string.

**Dependencies:** Task 2.2.

---

### Task 3.2 — `CursorPaginator`
**Description:** Implement `CursorPaginator` in `pagination/paginator.py` as described in `design.md §3.1`.

**Deliverables:**
- `CursorPaginator` class, `CursorPage` dataclass, and `BadCursor` exception in `pagination/paginator.py`.

**Acceptance:**
- `get_page()` (no cursor) returns first 20 rows, `previous_cursor=None`.
- `get_page(cursor=next_cursor)` returns the next 20 rows with no overlap.
- Navigating all 50 pages forward on a 1,000-row dataset yields exactly 1,000 distinct `id` values.
- `get_page(cursor=<tampered>)` raises `BadCursor`.
- On empty dataset: returns `results=[]`, `next_cursor=None`, `previous_cursor=None`.

**Dependencies:** Task 2.2.

---

## Phase 4 — API Layer

### Task 4.1 — OFFSET API endpoint
**Description:** Implement `OffsetAPIView` in `pagination/views.py` and add its URL to `pagination/urls.py`.

**Acceptance:**
- `GET /api/orders/offset/` returns HTTP 200 with correct JSON structure.
- `GET /api/orders/offset/?page=0` returns HTTP 400.
- `GET /api/orders/offset/?page_size=99` returns HTTP 400.
- `GET /api/orders/offset/?page=999` on a 1,000-row dataset returns HTTP 200 with `results=[]`.

**Dependencies:** Task 3.1.

---

### Task 4.2 — Cursor API endpoint
**Description:** Implement `CursorAPIView` in `pagination/views.py` and add its URL.

**Acceptance:**
- `GET /api/orders/cursor/` returns HTTP 200 with first page.
- `GET /api/orders/cursor/?cursor=<bad>` returns HTTP 400 with `{"error": "invalid_cursor"}`.
- `GET /api/orders/cursor/?page_size=99` returns HTTP 400.

**Dependencies:** Task 3.2.

---

### Task 4.3 — Data generation API endpoints
**Description:** Implement `GenerateAPIView` (POST) and `ClearAPIView` (DELETE) in `pagination/views.py`.

**Acceptance:**
- `POST /api/data/generate/` with `{"count": 1000, "clear": true}` returns HTTP 200 with `{"created": 1000, "total": 1000}`.
- `POST /api/data/generate/` with `{"count": 9999}` returns HTTP 400.
- `DELETE /api/data/clear/` returns HTTP 200 with `{"deleted": N}`.

**Dependencies:** Task 2.1.

---

### Task 4.4 — Benchmark API endpoint
**Description:** Implement `BenchmarkEngine` in `pagination/benchmark.py` and `BenchmarkAPIView` in `pagination/views.py`.

**Acceptance:**
- `POST /api/benchmark/` with valid params returns HTTP 200 with `results` list and `limitations` list.
- All `median_time_ms` values are real floats > 0.
- `POST /api/benchmark/` when `dataset_size` doesn't match current row count returns HTTP 409.
- `POST /api/benchmark/` with `iterations=25` returns HTTP 400.

**Dependencies:** Task 3.1, Task 3.2.

---

## Phase 5 — Dashboard

### Task 5.1 — Base template and CSS
**Description:** Create `pagination/templates/pagination/base.html` with HTML boilerplate, Chart.js CDN script tag, static file links, and a content block. Create `pagination/static/pagination/css/dashboard.css` with clean, minimal styling.

**Acceptance:**
- `uv run python manage.py runserver` serves `/` without a 500 error.
- Page has a visible heading and no broken CSS links.

**Dependencies:** Task 1.3.

---

### Task 5.2 — Dashboard template
**Description:** Create `pagination/templates/pagination/dashboard.html` extending `base.html` with: dataset controls, pagination method toggle, order table skeleton, metric display area, and benchmark section with a Chart.js canvas.

**Acceptance:**
- All sections render without JavaScript errors in the browser console.
- Loading spinner element is present but hidden by default.

**Dependencies:** Task 5.1.

---

### Task 5.3 — `DashboardView`
**Description:** Implement `DashboardView` in `pagination/views.py` as a simple `TemplateView` rendering `dashboard.html` with the current row count injected into context.

**Acceptance:**
- `GET /` returns HTTP 200.
- Context contains `order_count` (integer).

**Dependencies:** Task 5.2.

---

### Task 5.4 — `dashboard.js`
**Description:** Implement `pagination/static/pagination/js/dashboard.js` with:
- `fetchPage(method, params)` — calls OFFSET or cursor API, renders table and metrics.
- `generateData(count)` — calls `POST /api/data/generate/`, refreshes page.
- `clearData()` — calls `DELETE /api/data/clear/`, refreshes page.
- `runBenchmark(params)` — calls `POST /api/benchmark/`, renders Chart.js bar chart.
- Loading/error state management.

**Acceptance:**
- Clicking "Generate 1,000" calls the API and updates the table.
- Clicking "Next" on the last page disables the Next button.
- Clicking "Run Benchmark" renders a bar chart without a full-page reload.
- A network error shows a human-readable error message, not a blank state.

**Dependencies:** Task 5.3, Task 4.1, Task 4.2, Task 4.3, Task 4.4.

---

## Phase 6 — Tests

### Task 6.1 — OFFSET pagination tests (`tests/test_offset.py`)
**Tests to include:**
- Normal page navigation (page 1, 2, last page).
- Empty dataset returns empty results.
- Page beyond total returns empty results (not 404).
- Invalid page number (0, -1) raises/returns error.
- Unsupported page size raises/returns error.
- `total_count` and `total_pages` are correct.
- `has_next` / `has_previous` flags are correct on first, middle, and last pages.

**Dependencies:** Task 3.1.

---

### Task 6.2 — Cursor pagination tests (`tests/test_cursor.py`)
**Tests to include:**
- First page (no cursor): `previous_cursor` is None.
- Full forward traversal yields no duplicates or skips.
- Full backward traversal from last page yields no duplicates or skips.
- Tampered cursor raises `BadCursor`.
- Expired cursor raises `BadCursor` (use `freeze_time` or mock `signing.loads`).
- Empty dataset returns empty results with null cursors.
- Boundary: last page `next_cursor` is None.
- Results are always returned in ascending `id` order regardless of direction.

**Dependencies:** Task 3.2.

---

### Task 6.3 — API tests (`tests/test_api.py`)
**Tests to include:**
- OFFSET endpoint: 200 on valid request, 400 on invalid page, 400 on invalid page_size.
- Cursor endpoint: 200 on first page, 400 on bad cursor, 400 on invalid page_size.
- Generate endpoint: 200 on valid count, 400 on invalid count.
- Clear endpoint: 200 with correct deleted count.
- Benchmark endpoint: 200 with valid params, 400 with invalid iterations, 409 on dataset mismatch.
- All 200 responses include required fields.
- Wrong HTTP method returns 405.

**Dependencies:** Task 4.1, Task 4.2, Task 4.3, Task 4.4.

---

### Task 6.4 — Benchmark tests (`tests/test_benchmark.py`)
**Tests to include:**
- Benchmark result contains one entry per (method × page_depth) combination.
- `median_time_ms` > 0 for all entries.
- `result_count` matches expected page size (or less on the last page).
- `limitations` list is non-empty.
- Benchmark with dataset mismatch raises expected error.

**Dependencies:** Task 4.4.

---

### Task 6.5 — Hypothesis property tests (optional, within `tests/test_cursor.py`)
**Tests to include:**
- Given any page_size in [10, 20, 50, 100] and any dataset size in [100, 500], full forward traversal yields exactly `dataset_size` distinct records.

**Dependencies:** Task 3.2, Hypothesis installed (Task 1.1).

---

## Phase 7 — Polish

### Task 7.1 — README
**Description:** Create `README.md` with setup instructions, feature overview, and example screenshots section.

### Task 7.2 — `.gitignore`
**Description:** Create `.gitignore` covering `.venv/`, `db.sqlite3`, `__pycache__`, `*.pyc`, `.pytest_cache`, `staticfiles/`.

### Task 7.3 — Final check
**Description:** Run `uv run python manage.py check`, `uv run pytest`, and manual smoke test of the dashboard. Fix any remaining issues.

---

## Dependency Summary

```
1.1 → 1.2
1.1 → 1.3 → 5.1 → 5.2 → 5.3 → 5.4
2.1 → 4.3 → 6.3
2.2 → 3.1 → 4.1 → 6.1
                 → 4.4 → 6.4
     3.2 → 4.2 → 6.2
           4.4
```

## Estimated Effort (5-day hackathon)

| Day | Phases                              |
|-----|-------------------------------------|
| 1   | Phase 1 + Phase 2                   |
| 2   | Phase 3 (paginator logic)           |
| 3   | Phase 4 (API layer)                 |
| 4   | Phase 5 (dashboard + JS)            |
| 5   | Phase 6 (tests) + Phase 7 (polish)  |
