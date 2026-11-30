# QueryPilot — Design

## 1. Architecture Overview

QueryPilot is a standard Django application. There is no service layer, message broker, or external process. Everything runs in a single Django process against a local SQLite file.

```
┌─────────────────────────────────────────────────────────┐
│                        Browser                          │
│  Dashboard (HTML + vanilla JS + Chart.js)               │
└───────────────────┬─────────────────────────────────────┘
                    │  HTTP (fetch)
┌───────────────────▼─────────────────────────────────────┐
│                    Django (config/)                     │
│                                                         │
│  ┌──────────────────────────────────────────────────┐  │
│  │               pagination app                     │  │
│  │                                                  │  │
│  │  views.py          urls.py          models.py    │  │
│  │  ├─ DashboardView  ├─ /            ├─ Order      │  │
│  │  ├─ OffsetView     ├─ /api/orders/ │             │  │
│  │  ├─ CursorView     │   offset/     │             │  │
│  │  ├─ BenchmarkView  │   cursor/     │             │  │
│  │  └─ DataView       ├─ /api/        │             │  │
│  │                    │   benchmark/  │             │  │
│  │  paginator.py      ├─ /api/data/   │             │  │
│  │  ├─ OffsetPaginator│   generate/   │             │  │
│  │  └─ CursorPaginator│   clear/      │             │  │
│  │                    └─ /            │             │  │
│  │  benchmark.py                      │             │  │
│  │  └─ BenchmarkEngine                │             │  │
│  │                                    │             │  │
│  │  serializers.py (plain dicts)      │             │  │
│  │  management/commands/              │             │  │
│  │  └─ generate_orders.py             │             │  │
│  └──────────────────────────────────────────────────┘  │
│                                                         │
│  SQLite (db.sqlite3)                                    │
└─────────────────────────────────────────────────────────┘
```

---

## 2. Data Model

The `Order` model already exists in `pagination/models.py`. No changes to the model are needed.

```python
class Order(models.Model):
    id            # BigAutoField PK — the cursor key
    customer_name # CharField(100)
    total_amount  # DecimalField(10,2)
    status        # CharField choices: pending/processing/completed/cancelled
    created_at    # DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
```

The existing initial migration (`0001_initial.py`) covers the full schema. No new migrations are required unless the model changes.

**Index note:** SQLite automatically creates a B-tree index on the primary key (`id`). No additional indexes are required for this implementation. If `created_at` ordering were added in a future iteration, a composite index on `(created_at, id)` would be appropriate.

---

## 3. Module Design

### 3.1 `pagination/paginator.py`

Houses the two pagination logic classes. Views delegate to these; they never touch `request` objects.

#### `OffsetPaginator`

```
OffsetPaginator(queryset, page_size)
    .get_page(page_number) -> OffsetPage
        .results          list[dict]
        .page             int
        .page_size        int
        .total_count      int
        .total_pages      int
        .has_next         bool
        .has_previous     bool
        .sql              str
        .execution_time_ms float
```

Implementation notes:
- Uses Django's `QuerySet[offset:offset+page_size]` slicing.
- Captures SQL via `queryset.query.__str__()` or `connection.queries` (requires `DEBUG=True`).
- Times the `.execute()` step using `time.perf_counter()`.
- `total_count` uses a separate `.count()` query.

#### `CursorPaginator`

```
CursorPaginator(queryset, page_size)
    .get_page(cursor=None, direction="next") -> CursorPage
        .results          list[dict]
        .next_cursor      str | None
        .previous_cursor  str | None
        .page_size        int
        .has_next         bool
        .has_previous     bool
        .sql              str
        .execution_time_ms float
    .encode_cursor(id) -> str
    .decode_cursor(token) -> int   raises BadCursor
```

Cursor encoding:
- `encode_cursor(id)` calls `django.core.signing.dumps({"id": id}, salt="querypilot.cursor")`.
- `decode_cursor(token)` calls `django.core.signing.loads(token, salt="querypilot.cursor", max_age=3600)`.
- Any `signing.BadSignature` or `signing.SignatureExpired` raises a local `BadCursor` exception.

Forward page (direction="next", cursor present):
```sql
SELECT * FROM pagination_order WHERE id > <cursor_id> ORDER BY id ASC LIMIT <page_size+1>
```
Fetching `page_size + 1` rows allows detection of `has_next` without a COUNT query.

First page (cursor absent):
```sql
SELECT * FROM pagination_order ORDER BY id ASC LIMIT <page_size+1>
```

Backward page (direction="prev", cursor present):
```sql
SELECT * FROM pagination_order WHERE id < <cursor_id> ORDER BY id DESC LIMIT <page_size+1>
```
Result list is reversed before returning to restore ascending order.

**Documented limitation:** If records are inserted between two page fetches, the new records may appear on the same boundary page, causing records to be seen twice. If records are deleted between fetches, the boundary record may disappear, causing a gap. These are inherent properties of keyset pagination and not bugs in this implementation.

---

### 3.2 `pagination/benchmark.py`

```
BenchmarkEngine
    .run(dataset_size, page_size, page_depths, iterations) -> BenchmarkResult
        .results    list[MethodResult]
        .limitations list[str]

MethodResult
    .method           "offset" | "cursor"
    .page_depth       int
    .median_time_ms   float
    .min_time_ms      float
    .max_time_ms      float
    .query_count      int
    .result_count     int
```

Algorithm per (method, page_depth) pair:
1. Compute the cursor/offset value needed to reach `page_depth` without measuring it (pre-flight navigation, not counted).
2. Run one warm-up iteration (discarded).
3. Run `iterations` measured iterations using `time.perf_counter()`.
4. Report `statistics.median(times)`, `min(times)`, `max(times)`.

Pre-flight for cursor: navigate forward page-by-page from the start to reach the target depth, collecting the cursor. This navigation is not timed.

Pre-flight for offset: computed arithmetically as `offset = (page_depth - 1) * page_size`.

`query_count` is measured by reading `len(connection.queries)` before and after one representative timed iteration (requires `DEBUG=True`).

---

### 3.3 `pagination/views.py`

All API views return `JsonResponse`. The dashboard view returns `TemplateResponse`.

| View class        | Method | URL                     | Returns             |
|-------------------|--------|-------------------------|---------------------|
| `DashboardView`   | GET    | `/`                     | HTML template       |
| `OffsetAPIView`   | GET    | `/api/orders/offset/`   | JSON                |
| `CursorAPIView`   | GET    | `/api/orders/cursor/`   | JSON                |
| `BenchmarkAPIView`| POST   | `/api/benchmark/`       | JSON                |
| `GenerateAPIView` | POST   | `/api/data/generate/`   | JSON                |
| `ClearAPIView`    | DELETE | `/api/data/clear/`      | JSON                |

Views validate inputs and return structured error responses. They do not contain pagination or benchmark logic.

---

### 3.4 `pagination/serializers.py`

Plain functions that convert model instances to dicts. No DRF dependency.

```python
def serialize_order(order: Order) -> dict: ...
def serialize_offset_page(page: OffsetPage) -> dict: ...
def serialize_cursor_page(page: CursorPage) -> dict: ...
def serialize_benchmark_result(result: BenchmarkResult) -> dict: ...
```

`Decimal` fields are converted to `str` to avoid JSON serialisation errors.

---

### 3.5 Management Command — `generate_orders`

Located at `pagination/management/commands/generate_orders.py`.

```
python manage.py generate_orders --count 1000 [--clear]
```

Uses `Order.objects.bulk_create()` in batches of 1,000 for performance. Generates random data with Python's `random` module (no external Faker dependency required initially; Faker can be added as an optional dev dependency).

---

### 3.6 Templates and Static Files

```
pagination/
  templates/
    pagination/
      dashboard.html   ← extends base.html
  static/
    pagination/
      css/
        dashboard.css
      js/
        dashboard.js
```

`dashboard.html` renders an empty shell with dataset controls. All data is loaded via `fetch()` calls after page load.

Chart.js is loaded from CDN (`https://cdn.jsdelivr.net/npm/chart.js`). No npm build step.

---

## 4. URL Layout

```
config/urls.py
  ""         → pagination.urls

pagination/urls.py
  ""                     → DashboardView
  "api/orders/offset/"   → OffsetAPIView
  "api/orders/cursor/"   → CursorAPIView
  "api/benchmark/"       → BenchmarkAPIView
  "api/data/generate/"   → GenerateAPIView
  "api/data/clear/"      → ClearAPIView
```

---

## 5. Data Flow Diagrams

### 5.1 OFFSET page fetch

```
Browser                    View                  OffsetPaginator          SQLite
  │                          │                          │                     │
  │ GET /api/orders/offset/  │                          │                     │
  │ ?page=5&page_size=20     │                          │                     │
  ├─────────────────────────►│                          │                     │
  │                          │ validate params          │                     │
  │                          ├─────────────────────────►│                     │
  │                          │                          │ COUNT query         │
  │                          │                          ├────────────────────►│
  │                          │                          │◄────────────────────┤
  │                          │                          │ SELECT … LIMIT 20   │
  │                          │                          │ OFFSET 80           │
  │                          │                          ├────────────────────►│
  │                          │                          │◄────────────────────┤
  │                          │◄─────────────────────────┤                     │
  │◄─────────────────────────┤ JsonResponse             │                     │
```

### 5.2 Cursor page fetch (forward)

```
Browser                    View                  CursorPaginator          SQLite
  │                          │                          │                     │
  │ GET /api/orders/cursor/  │                          │                     │
  │ ?cursor=<token>          │                          │                     │
  ├─────────────────────────►│                          │                     │
  │                          │ validate cursor          │                     │
  │                          ├─────────────────────────►│                     │
  │                          │                          │ decode → id=80      │
  │                          │                          │ SELECT … WHERE      │
  │                          │                          │ id > 80 LIMIT 21    │
  │                          │                          ├────────────────────►│
  │                          │                          │◄────────────────────┤
  │                          │                          │ encode next cursor  │
  │                          │◄─────────────────────────┤                     │
  │◄─────────────────────────┤ JsonResponse             │                     │
```

### 5.3 Benchmark flow

```
Browser          View              BenchmarkEngine           SQLite
  │               │                      │                      │
  │ POST /api/    │                      │                      │
  │ benchmark/    │                      │                      │
  ├──────────────►│                      │                      │
  │               │ validate params      │                      │
  │               ├─────────────────────►│                      │
  │               │                      │ pre-flight (unpaged) │
  │               │                      ├─────────────────────►│
  │               │                      │ warm-up (discarded)  │
  │               │                      ├─────────────────────►│
  │               │                      │ N timed iterations   │
  │               │                      ├─────────────────────►│
  │               │                      │ compute median/stats │
  │               │◄─────────────────────┤                      │
  │◄──────────────┤ JsonResponse         │                      │
```

---

## 6. Error Handling Strategy

| Situation                        | HTTP Status | Response body                                    |
|----------------------------------|-------------|--------------------------------------------------|
| Invalid page number (≤0)         | 400         | `{"error": "invalid_page"}`                      |
| Unsupported page_size            | 400         | `{"error": "invalid_page_size"}`                 |
| Malformed/tampered/expired cursor| 400         | `{"error": "invalid_cursor"}`                    |
| Wrong HTTP method                | 405         | Django default                                   |
| Dataset size mismatch (benchmark)| 409         | `{"error": "dataset_mismatch", ...}`             |
| Unexpected server error          | 500         | `{"error": "internal_error"}` + logged traceback |

---

## 7. Settings Changes Required

The following changes to `config/settings.py` are needed during implementation:

1. Add `TEMPLATES[0]["DIRS"]` entry for project-level templates (optional; app-level templates suffice with `APP_DIRS=True`).
2. Ensure `DEBUG = True` is set in development so `connection.queries` is populated.
3. Add `STATIC_ROOT` and `STATICFILES_DIRS` if `collectstatic` is ever run, but this is not required for development.

No new `INSTALLED_APPS` entries are required beyond the existing `"pagination"`.

---

## 8. Dependency Plan

| Package        | Purpose                       | Add via              |
|----------------|-------------------------------|----------------------|
| pytest         | Test runner                   | `uv add --dev pytest`|
| pytest-django  | Django test integration       | `uv add --dev pytest-django` |
| hypothesis     | Property-based testing        | `uv add --dev hypothesis` |

A `pytest.ini` or `[tool.pytest.ini_options]` section in `pyproject.toml` will be added to configure `DJANGO_SETTINGS_MODULE`.

No runtime dependencies beyond Django are required.

---

## 9. File Structure After Implementation

```
QueryPilot/
├── config/
│   ├── settings.py          (minor additions: STATIC_ROOT)
│   ├── urls.py              (include pagination.urls)
│   └── ...
├── pagination/
│   ├── management/
│   │   └── commands/
│   │       └── generate_orders.py   (NEW)
│   ├── migrations/
│   │   └── 0001_initial.py  (unchanged)
│   ├── static/
│   │   └── pagination/
│   │       ├── css/
│   │       │   └── dashboard.css    (NEW)
│   │       └── js/
│   │           └── dashboard.js     (NEW)
│   ├── templates/
│   │   └── pagination/
│   │       ├── base.html            (NEW)
│   │       └── dashboard.html       (NEW)
│   ├── admin.py             (unchanged)
│   ├── apps.py              (unchanged)
│   ├── benchmark.py         (NEW)
│   ├── models.py            (unchanged)
│   ├── paginator.py         (NEW)
│   ├── serializers.py       (NEW)
│   ├── tests/
│   │   ├── __init__.py              (NEW)
│   │   ├── test_offset.py           (NEW)
│   │   ├── test_cursor.py           (NEW)
│   │   ├── test_benchmark.py        (NEW)
│   │   └── test_api.py              (NEW)
│   ├── urls.py              (NEW)
│   └── views.py             (replaced)
├── pyproject.toml           (dev deps added)
├── pytest.ini               (NEW)
└── manage.py                (unchanged)
```

---

## 10. Known Risks and Decisions

### R-01: Python 3.14 / Django 6.1 compatibility
Both are very recent (Python 3.14 released October 2025; Django 6.1 released ~2026). Third-party packages (`pytest-django`, `hypothesis`) may not yet have wheels for Python 3.14. If `uv add` fails, the fallback is to install from source or pin to the latest compatible minor. **Decision needed from owner before implementation.**

### R-02: `connection.queries` requires `DEBUG=True`
SQL capture and query counting depend on `django.db.connection.queries`, which is only populated when `DEBUG=True`. In tests, `DEBUG` will be set to `True` via `pytest.ini` override or a test settings module. The benchmark engine should warn if `connection.queries` is empty.

### R-03: SQLite page cache effects on benchmarks
SQLite caches pages in memory after the first read. Benchmark results will improve dramatically after warm-up. This is acknowledged in the `limitations` field of benchmark responses and in the dashboard UI.

### R-04: `Decimal` JSON serialisation
Django's `JsonResponse` does not serialise `Decimal` by default. `serialize_order` will convert `total_amount` to `str`. Alternatively, a custom `DjangoJSONEncoder` subclass can be used. Either approach is acceptable.

### R-05: Cursor direction field
The current design passes `direction` as a query parameter alongside `cursor`. An alternative is to encode direction into the cursor itself. The explicit query parameter approach is simpler and chosen here.

### R-06: `DEFAULT_AUTO_FIELD` warning
Django 6.1 may emit a warning if `DEFAULT_AUTO_FIELD` is not set in `settings.py`. The existing migration already specifies `BigAutoField` explicitly, so this is cosmetic. Setting `DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"` in `settings.py` silences the warning.
