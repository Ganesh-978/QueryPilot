# QueryPilot

QueryPilot is a reusable Django pagination library (**QueryPilot Core**) paired with a Django demonstration and benchmarking application (**QueryPilot Lab**).

- **QueryPilot Core (`querypilot/`)** provides deterministic multi-column **keyset pagination** (`KeysetPaginator`), **count-free offset pagination** (`CountlessPaginator`), queryset **ordering inspection** (`OrderingInspector`), and signed versioned cursors (`KeysetCursor`) for any standard Django `QuerySet`.
- **QueryPilot Lab (`pagination/` + `config/`)** provides a live dashboard, REST endpoints, synthetic dataset generator, and a benchmark engine comparing four pagination strategies (`offset`, `cursor`, `keyset`, and `countless`) on SQLite.

---

## 1. Motivation

Traditional Django `OFFSET/LIMIT` pagination has two costs on growing datasets:

1. **`COUNT(*)` overhead:** Computing `total_count` and `total_pages` requires scanning or counting matching rows on every request.
2. **Deep-offset row scanning:** Fetching `LIMIT 20 OFFSET 9980` forces the database to read and discard 9,980 rows before returning 20.

QueryPilot gives Django projects two production building blocks depending on UX requirements:

- **`KeysetPaginator`** — eliminates both `COUNT(*)` and `OFFSET` scanning using deterministic single- or multi-column keyset predicates (`WHERE ... LIMIT page_size + 1`) and signed opaque cursors.
- **`CountlessPaginator`** — keeps familiar 1-based page numbers while eliminating `COUNT(*)` using the `page_size + 1` lookahead fetch.

---

## 2. Architecture: Core vs. Lab

```text
QueryPilot/
├── querypilot/                 # Distributable Core library (no Lab dependencies)
│   ├── __init__.py             # Public API exports
│   ├── py.typed                # PEP 561 typing marker
│   ├── ordering.py             # OrderingInspector, OrderingResult, OrderingField, InvalidOrdering
│   ├── cursor.py               # KeysetCursor, BadCursorToken, BadCursorValue (v2 + v1 decode)
│   ├── pages.py                # KeysetPage dataclass
│   ├── predicate.py            # build_forward_predicate, build_backward_predicate, UnsupportedOrdering
│   ├── paginator.py            # KeysetPaginator
│   └── countless.py            # CountlessPaginator, CountlessPage
├── tests/                      # Standalone Core test suite (independent of Lab)
│   ├── settings.py             # Isolated SQLite test settings
│   ├── postgres_settings.py    # Optional env-driven PostgreSQL test settings
│   ├── combined_settings.py    # Combined Core + Lab test settings (pytest default)
│   ├── testapp/                # Test-only models (SampleOrder, UUIDRecord)
│   ├── test_ordering.py
│   ├── test_keyset.py
│   ├── test_countless.py
│   └── test_isolation.py
├── pagination/                 # QueryPilot Lab (Django demo app, NOT packaged in wheel)
│   ├── models.py               # Order model
│   ├── paginator.py            # Comparison OffsetPaginator & legacy ID-only CursorPaginator
│   ├── benchmark.py            # BenchmarkEngine (4 strategies)
│   ├── serializers.py          # JSON serialization helpers
│   ├── views.py / urls.py      # Dashboard & API endpoints
│   ├── management/commands/    # generate_orders CLI
│   ├── templates/ & static/    # Vanilla JS + Chart.js 4 dashboard
│   └── tests/                  # Lab API, benchmark, cursor, offset & integration tests
├── config/                     # Lab Django project configuration
├── pyproject.toml              # Build system (Hatchling), metadata, and uv dependency groups
└── uv.lock
```

`querypilot/` does not require adding anything to `INSTALLED_APPS`, defines no models or migrations, and has zero imports from `pagination/` or `config/`.

---

## 3. Installation and Dependencies

**Tested runtime:** Python `>=3.14` (`3.14.6`), Django `>=6.1.3` (`6.1.3`).
**Dependency manager:** [`uv`](https://docs.astral.sh/uv/).

### Installing QueryPilot Core in another Django project

Build the wheel from this repository and install it directly into another project:

```bash
uv build
# Installs only the querypilot package (runtime dependency: django>=6.1.3)
uv pip install dist/querypilot-0.1.0-py3-none-any.whl
```

### Installing locally for development (Core + Lab)

```bash
git clone <your-repo-url>
cd QueryPilot

# Installs runtime + dev dependencies (pytest, pytest-django, hypothesis)
uv sync
```

*(Optional PostgreSQL test driver `psycopg[binary]` is kept in the separate `postgres` dependency group and is not installed by default `uv sync`.)*

---

## 4. Quick-Start Examples

### Keyset pagination in a Django project

```python
from querypilot import KeysetPaginator, BadCursorToken, BadCursorValue

qs = Order.objects.filter(status="completed").order_by("-created_at", "id")
paginator = KeysetPaginator(qs, page_size=25)

# First page
page1 = paginator.get_page()
for obj in page1.results:
    print(obj.id, obj.created_at)

# Next page
if page1.has_next:
    page2 = paginator.get_page(cursor=page1.next_cursor, direction="next")

# Previous page (returns results in original queryset order)
if page2.has_previous:
    back_to_page1 = paginator.get_page(cursor=page2.previous_cursor, direction="prev")
```

### Countless pagination in a Django project

```python
from querypilot import CountlessPaginator

qs = Order.objects.order_by("id")
paginator = CountlessPaginator(qs, page_size=20)

page = paginator.get_page(2)
# page.results      -> up to 20 Order instances
# page.has_next     -> True/False (determined via LIMIT 21 fetch, zero COUNT(*))
# page.has_previous -> True when page > 1
# page.total_count  -> None
# page.total_pages  -> None
```

---

## 5. Keyset Pagination Usage

`KeysetPaginator(queryset, page_size=20, cursor_salt=None, cursor_max_age=None)`:

- Accepts any positive integer `page_size >= 1`.
- Inspects `queryset` ordering via `OrderingInspector` during initialization.
- Fetches `page_size + 1` rows per page to determine `has_next` (or `has_previous` when navigating backward) without executing `COUNT(*)`.
- Supports ascending, descending, and mixed-direction multi-column orderings (e.g., `order_by("-created_at", "id")`), `UUIDField` primary keys, `DecimalField`, `DateTimeField`, `DateField`, `int`, `float`, `bool`, and `str`.

`KeysetPage` fields:
- `results`: `list` of ORM model instances in the queryset's requested presentation order.
- `next_cursor`: `str | None` — signed token to pass with `direction="next"`.
- `previous_cursor`: `str | None` — signed token to pass with `direction="prev"`.
- `page_size`: `int`
- `has_next`: `bool`
- `has_previous`: `bool`

---

## 6. Countless Pagination Usage

`CountlessPaginator(queryset, page_size=20)`:

- Accepts any positive integer `page_size >= 1`.
- `get_page(page_number: int) -> CountlessPage` accepts any positive integer `page_number >= 1`.
- Executes a single `OFFSET/LIMIT` query requesting `page_size + 1` rows.
- Returns `CountlessPage` with `total_count=None` and `total_pages=None`.
- Use when the UI needs page-number arithmetic without `COUNT(*)`, while noting that deep page offsets still scan and discard prior rows.

---

## 7. Ordering Requirements and Validation

`OrderingInspector(queryset).inspect() -> OrderingResult` validates queryset orderings before building predicates:

- **Supported tokens:** Plain strings (`"id"`, `"-created_at"`) and `OrderBy(F("field"), ...)` expressions.
- **Rejected tokens (`InvalidOrdering`):**
  - Unordered querysets or explicitly cleared ordering (`.order_by()`).
  - Non-existent or non-concrete fields.
  - Related-field traversals (`"user__id"`).
  - Random ordering (`"?"`).
  - Arbitrary SQL expressions (`RawSQL`, `Lower`, `Coalesce`, etc.).
- **Determinism check (`is_deterministic`):** `KeysetPaginator` requires deterministic ordering—at least one non-nullable primary key or `unique=True` field, or full coverage by an unconditional `UniqueConstraint` or `Meta.unique_together`. Non-deterministic orderings (e.g. `.order_by("status")` alone) raise `InvalidOrdering`.
- **Nullable ordering fields (`UnsupportedOrdering`):** Ordering fields with `null=True` are flagged by `OrderingInspector` (`has_nullable_fields=True`, with advisory warnings) and rejected by `KeysetPaginator` and predicate builders (`UnsupportedOrdering`), avoiding cross-database `NULLS FIRST` / `NULLS LAST` inconsistencies.

---

## 8. Cursor Behavior and Security

`KeysetCursor(salt="querypilot.keyset", max_age=3600)` signs cursor payloads with `django.core.signing` (HMAC-SHA256) and enforces expiry (`max_age` seconds).

- **Version 2 format (default on encode):**
  ```json
  {"ver": 2, "v": {"created_at": ["dt", "2026-06-01T12:00:00+00:00"], "id": 42}, "d": "next"}
  ```
  Typed values (`datetime.datetime`, `datetime.date`, `decimal.Decimal`, `uuid.UUID`) are encoded as 2-element JSON arrays (`["dt", ...]`, `["d", ...]`, `["dec", ...]`, `["uuid", ...]`), while `str` values are native JSON strings. Ordinary strings starting with `"dt:"`, `"d:"`, `"dec:"`, or `"uuid:"` never collide with typed values.
- **Backward compatibility:** Version 1 tokens (without `"ver"`) remain decodable on `decode()` until they expire.
- **Error handling:**
  - Tampered, expired, malformed JSON, wrong-version, or field-mismatched tokens raise `BadCursorToken`.
  - Unsupported encode types or malformed typed payloads raise `BadCursorValue`.
  - In the Lab API, both map cleanly to HTTP `400 {"error": "invalid_cursor"}`.

---

## 9. Forward and Backward Navigation

- **First page:** `paginator.get_page()` (`cursor=None`). `previous_cursor` is `None`, `has_previous` is `False`.
- **Forward (`direction="next"`):** Uses `build_forward_predicate(...)` (`(f0 > v0) OR (f0 = v0 AND f1 > v1) ...`, inverted per descending field) and encodes `results[-1]` into `next_cursor` (when `has_next=True`) and `results[0]` into `previous_cursor`.
- **Backward (`direction="prev"`):** Uses `build_backward_predicate(...)` on `queryset.reverse()`, fetches `page_size + 1` rows, reverses the slice in Python to restore original presentation order, encodes `results[0]` into `previous_cursor` (when `has_previous=True`), and encodes `results[-1]` into `next_cursor` so subsequent forward navigation resumes seamlessly without skipping boundary rows.
- **Empty & single-record querysets:** Return `has_next=False`, `has_previous=False`, `next_cursor=None`, `previous_cursor=None`.

---

## 10. Running the Lab Dashboard & API

```bash
# Apply SQLite migrations for the Lab demo app
uv run python manage.py migrate

# Generate sample Order records (1000, 10000, or 50000)
uv run python manage.py generate_orders --count 1000 --clear

# Start the development server at http://127.0.0.1:8000/
uv run python manage.py runserver
```

**Lab HTTP Routes (`pagination/urls.py`):**
- `GET /` — Interactive dashboard (Dataset generator, 4-strategy Pagination Explorer, Chart.js + table Benchmark)
- `GET /api/orders/offset/?page=1&page_size=20`
- `GET /api/orders/cursor/?cursor=<token>&direction=next&page_size=20`
- `GET /api/orders/keyset/?cursor=<token>&direction=next&page_size=20&ordering=id`
- `GET /api/orders/countless/?page=1&page_size=20`
- `POST /api/benchmark/` — Accepts `dataset_size`, `page_size`, `page_depths`, `iterations`, and optional `methods` (defaults to `["offset", "cursor"]` for backward compatibility; accepts any non-empty subset of `["offset", "cursor", "keyset", "countless"]`)
- `POST /api/data/generate/` — Body `{"count": 1000|10000|50000, "clear": true|false}`
- `DELETE /api/data/clear/`

---

## 11. SQLite and PostgreSQL Testing

SQLite is the default local development and test backend.

```bash
# Full test suite (Core + Lab, SQLite via tests.combined_settings)
uv run pytest

# Isolated Core library suite (SQLite via tests.settings, without Lab apps)
uv run pytest tests --ds=tests.settings
```

### Optional PostgreSQL Testing (Core Library)

PostgreSQL testing uses `psycopg` 3 (`psycopg[binary]`) via the optional `postgres` dependency group. Credentials are read strictly from environment variables—never hardcoded.

**Environment variables:**
- Option A: `DATABASE_URL` (e.g. `postgresql://<user>:<password>@<host>:5432/<dbname>?sslmode=require`)
- Option B: `PGDATABASE` (or `POSTGRES_DB`) and `PGUSER` (or `POSTGRES_USER`) required; optional `PGPASSWORD` / `POSTGRES_PASSWORD`, `PGHOST` / `POSTGRES_HOST` (default `localhost`), `PGPORT` / `POSTGRES_PORT` (default `5432`), `PGSSLMODE`, and `PG_TEST_DATABASE`.

```bash
uv run --group postgres pytest tests --ds=tests.postgres_settings
```

*(Prefer a direct/unpooled endpoint if using a hosted provider with PgBouncer so Django test database creation and teardown are not blocked by pooled sessions.)*

### Verified PostgreSQL Scope & Observed Query Plans

The isolated Core suite (**199 passed**) has been verified against **PostgreSQL 17.12** (`Python 3.14.6`, `Django 6.1.3`), covering single/multi-column ordering, mixed ASC/DESC directions, forward/backward/roundtrip navigation, duplicate tiebreakers, microsecond `TIMESTAMPTZ`, `NUMERIC` (`DecimalField`), native `UUIDField` PKs, v2/v1 cursors, `CountlessPaginator`, and `OrderingInspector`.

`EXPLAIN ANALYZE` inspection on PostgreSQL 17.12 (2,000 rows) showed:
- Single-column PK keyset predicates (`WHERE id > ... ORDER BY id LIMIT 21`) use an `Index Scan` with `Index Cond: (id > ...)`.
- Multi-column OR-expanded predicates (`(created_at > ...) OR (created_at = ... AND id > ...)`) execute cleanly, but even with a composite `(created_at, id)` index PostgreSQL applies the OR predicate as an `Index Scan` row `Filter` rather than a B-tree `Index Cond` seek.

---

## 12. Benchmark Methodology and Interpretation

`BenchmarkEngine` (`pagination/benchmark.py`) compares `offset`, `cursor`, `keyset`, and `countless` across configurable `dataset_size`, `page_size`, `page_depths`, and `iterations`:

1. **Pre-flight navigation (untimed):** Arithmetically computes offset for `offset`/`countless`, and navigates `depth - 1` pages forward for `cursor`/`keyset`.
2. **Warm-up:** Runs 1 discarded call to warm the SQLite page cache.
3. **Timed iterations:** Runs `iterations` calls with `time.perf_counter()` (with **no** query-capture hooks active during timing) and computes `median_time_ms`, `min_time_ms`, and `max_time_ms`.
4. **Separate query-count pass:** Runs 1 un-timed call inside Django's `CaptureQueriesContext` (accurate regardless of `DEBUG`), recording `query_count` (`2` for `offset`, `1` for `cursor`/`keyset`/`countless`).
5. **Explicit count semantics:** Sets `uses_count` from strategy semantics (`True` for `offset`, `False` for `cursor`/`keyset`/`countless`), independent of query-log heuristics.

**Interpreting results fairly:**
- Benchmark results reflect single-process, warm-cache SQLite execution and are valid only for relative comparison on that local setup—not universal or PostgreSQL latency guarantees.
- In the Lab `Order` schema, `offset`, `cursor`, and `countless` order by primary key `id`, whereas `keyset` benchmarks compound `("created_at", "id")` ordering without a composite index on `(created_at, id)`.

---

## 13. Known Limitations and Unsupported Cases

- **Nullable ordering fields:** `KeysetPaginator` and predicate builders raise `UnsupportedOrdering` for fields with `null=True`.
- **Non-deterministic orderings:** Orderings without a non-nullable unique/PK field or unconditional `UniqueConstraint`/`unique_together` are rejected (`InvalidOrdering`).
- **Related-field / expression orderings:** `OrderingInspector` rejects `__` traversals, `"?"`, `RawSQL`, `Lower`, `Coalesce`, etc.
- **No total counts in Keyset/Countless:** `total_count` and `total_pages` are omitted (`KeysetPage`) or `None` (`CountlessPage`) by design.
- **Concurrent writes:** Standard keyset pagination semantics apply—rows inserted or deleted near a page boundary during traversal can shift adjacent pages.
- **Lab database scope:** `pagination/` API, benchmark, and dashboard have only been verified on SQLite.
- **Supported versions:** Tested only on Python `3.14.6` (`>=3.14`), Django `6.1.3` (`>=6.1.3`), SQLite, and PostgreSQL `17.12` (Core only).

---

## 14. Development Setup and Contribution Guidelines

Before opening a pull request or cutting a build, verify all checks pass locally:

```bash
uv run pytest
uv run pytest tests --ds=tests.settings
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
uv lock --check
git diff --check
uv build
```

Contributions should keep `querypilot/` independent of `pagination/` and `config/`, add tests under `tests/` for Core behavior (or `pagination/tests/` for Lab behavior), and avoid adding unnecessary runtime dependencies.

---

## License

See [LICENSE](LICENSE) (MIT License).
