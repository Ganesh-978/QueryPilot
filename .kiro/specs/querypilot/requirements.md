# QueryPilot — Requirements

## 1. Project Context

QueryPilot is an open-source Django toolkit that demonstrates the performance trade-offs between OFFSET/LIMIT and cursor/keyset pagination on SQLite using real, measurable data. It is intended both as a hackathon deliverable and as a reference implementation for Django engineers.

---

## 2. Functional Requirements

### FR-01 — Sample Data Generation

**FR-01.1** The system MUST provide a Django management command `generate_orders` that accepts a `--count` argument (valid values: 1000, 10000, 50000) and inserts that many `Order` records into the database.

**FR-01.2** The command MUST accept a `--clear` flag that deletes all existing `Order` records before generating new ones.

**FR-01.3** Each generated `Order` MUST have a unique sequential `id` (auto-assigned), a randomised `customer_name`, a randomised `total_amount` between 1.00 and 9999.99, a randomly selected `status`, and an auto-assigned `created_at` timestamp.

**FR-01.4** The command MUST report progress and final count on completion.

**FR-01.5** The JSON API MUST expose a POST endpoint (`/api/data/generate/`) that triggers generation with `{"count": N, "clear": bool}` and returns `{"created": N, "total": N}`.

**FR-01.6** The JSON API MUST expose a DELETE endpoint (`/api/data/clear/`) that deletes all `Order` records and returns `{"deleted": N}`.

**Acceptance criteria:** Running the command with `--count 1000 --clear` on an empty database results in exactly 1,000 `Order` rows. Running it again without `--clear` appends, not overwrites. The API endpoints return correct counts and 200/204 status codes.

---

### FR-02 — OFFSET Pagination

**FR-02.1** The system MUST implement OFFSET-based pagination over the `Order` model ordered by `id` ascending.

**FR-02.2** A page size of 20 MUST be the default; accepted values are 10, 20, 50, 100.

**FR-02.3** The JSON API MUST expose a GET endpoint (`/api/orders/offset/`) with query parameters `page` (1-based integer, default 1) and `page_size` (default 20).

**FR-02.4** The response MUST include: `results` (list of orders), `page`, `page_size`, `total_count`, `total_pages`, `has_next`, `has_previous`, `sql`, `execution_time_ms`.

**FR-02.5** Requesting a page number greater than `total_pages` on a non-empty dataset MUST return an empty `results` list with correct metadata, not a 404.

**FR-02.6** Requesting page 0 or a negative page number MUST return HTTP 400 with an `error` field.

**FR-02.7** Requesting an unsupported `page_size` MUST return HTTP 400 with an `error` field.

**Acceptance criteria:** GET `/api/orders/offset/?page=1&page_size=20` on a 1,000-row dataset returns 20 results, `total_count=1000`, `total_pages=50`, `has_previous=false`, `has_next=true`, and a non-empty `sql` string.

---

### FR-03 — Cursor/Keyset Pagination

**FR-03.1** The system MUST implement cursor-based pagination over `Order` ordered by `id` ascending, using `id` as the sole cursor key.

**FR-03.2** Cursors MUST be signed using `django.core.signing` with a salt of `"querypilot.cursor"` and a maximum age of 3,600 seconds.

**FR-03.3** The JSON API MUST expose a GET endpoint (`/api/orders/cursor/`) accepting optional query parameters `cursor` (opaque string, absent on first page) and `page_size` (valid values same as FR-02.2).

**FR-03.4** The response MUST include: `results`, `next_cursor` (null on last page), `previous_cursor` (null on first page), `page_size`, `has_next`, `has_previous`, `sql`, `execution_time_ms`.

**FR-03.5** A missing `cursor` parameter MUST be treated as a request for the first page.

**FR-03.6** A malformed, tampered, or expired cursor MUST return HTTP 400 with `{"error": "invalid_cursor"}`.

**FR-03.7** On an empty dataset, the response MUST return an empty `results` list with `next_cursor=null` and `previous_cursor=null`.

**FR-03.8** Forward navigation MUST use `id > last_seen_id` and return the next `page_size` records.

**FR-03.9** Backward navigation MUST use `id < first_seen_id`, ordered descending, then reverse the result list before returning, so the client always receives records in ascending `id` order.

**FR-03.10** On an unchanged dataset, repeated forward navigation MUST NOT produce duplicate or skipped records.

**FR-03.11** The implementation MUST document (in a code comment and in `design.md`) that inserting records between pages may cause skips, and that deleting records between pages may cause duplicates to appear on the boundary page.

**Acceptance criteria:** Navigating all pages forward on a 1,000-row dataset returns exactly 1,000 distinct `id` values. Requesting a page with a tampered cursor returns HTTP 400.

---

### FR-04 — Benchmark Engine

**FR-04.1** The JSON API MUST expose a POST endpoint (`/api/benchmark/`) accepting `{"dataset_size": N, "page_size": P, "page_depths": [d1, d2, ...], "iterations": I}`.

**FR-04.2** Valid `dataset_size` values: 1000, 10000, 50000. Valid `page_size` values: same as FR-02.2. Valid `page_depths`: integers ≥ 1. Valid `iterations`: 2–20 (default 5).

**FR-04.3** The benchmark MUST run one warm-up iteration (discarded) followed by `iterations` measured iterations for each (method, page_depth) combination.

**FR-04.4** For each combination, the benchmark MUST report: `method` ("offset" or "cursor"), `page_depth`, `median_time_ms`, `min_time_ms`, `max_time_ms`, `query_count`, `result_count`.

**FR-04.5** The benchmark MUST NOT fabricate or extrapolate results; every reported time MUST come from an actual database query.

**FR-04.6** The benchmark response MUST include a `limitations` field listing known factors (SQLite page cache, OS file cache, single-process measurement, no connection overhead) that affect result interpretation.

**FR-04.7** If the requested `dataset_size` does not match the current row count in the database, the endpoint MUST return HTTP 409 with `{"error": "dataset_mismatch", "current_count": N, "requested": M}`.

**Acceptance criteria:** A POST to `/api/benchmark/` with valid parameters returns a JSON object containing a `results` list with one entry per (method, page_depth) pair, all `median_time_ms` values are real floats > 0, and the response includes a non-empty `limitations` list.

---

### FR-05 — Dashboard

**FR-05.1** The dashboard MUST be accessible at `/` and render a full HTML page using Django templates.

**FR-05.2** The dashboard MUST provide controls to select dataset size (1,000 / 10,000 / 50,000) and trigger data generation via the API.

**FR-05.3** The dashboard MUST provide a pagination method selector (OFFSET / Cursor).

**FR-05.4** The dashboard MUST display a table of `Order` records for the current page with columns: ID, Customer Name, Total Amount, Status, Created At.

**FR-05.5** The dashboard MUST display Previous and Next navigation buttons that become disabled at the first and last pages respectively.

**FR-05.6** The dashboard MUST display the SQL query and execution time for the current page fetch.

**FR-05.7** The dashboard MUST provide a "Run Benchmark" button that triggers `/api/benchmark/` and displays results in a Chart.js bar chart comparing median execution time across page depths for both methods.

**FR-05.8** The dashboard MUST display a loading indicator while any API call is in progress.

**FR-05.9** The dashboard MUST display a human-readable error message when any API call fails, without crashing the page.

**FR-05.10** All dashboard interactions after initial page load MUST use JavaScript fetch calls to the JSON API; no full-page reloads are required for pagination or benchmarking.

**Acceptance criteria:** Loading `/` on a fresh database shows an empty state with a prompt to generate data. After generating 1,000 orders and switching to cursor mode, clicking Next 10 times yields 10 consecutive non-overlapping pages of 20 records each.

---

## 3. Non-Functional Requirements

**NFR-01** All API endpoints MUST respond within 5 seconds for datasets up to 50,000 rows on a modern development machine (excluding benchmark endpoints).

**NFR-02** The system MUST run correctly with `uv run python manage.py runserver` and `uv run pytest` with no additional setup beyond `uv sync` and `uv run python manage.py migrate`.

**NFR-03** No hard-coded secrets. The Django `SECRET_KEY` used by signing must come from `settings.py` (already present).

**NFR-04** The project MUST use `pyproject.toml` and `uv.lock` for dependency management. `pip install` MUST NOT be required.

**NFR-05** All new Python files MUST follow PEP 8. Line length limit: 100 characters.

---

## 4. Out of Scope

- Authentication and authorisation
- Production deployment configuration
- PostgreSQL, MySQL, or any database other than SQLite
- React, Vue, or any JavaScript build toolchain
- Docker or container orchestration
- AI-generated query suggestions
- Writeback operations (creating/editing/deleting orders via the UI)
