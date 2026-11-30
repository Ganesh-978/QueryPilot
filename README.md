# ⚡ QueryPilot

An open-source Django toolkit that demonstrates and benchmarks **OFFSET/LIMIT** versus **cursor/keyset** pagination on SQLite — with a live dashboard, real SQL metrics, and a Chart.js comparison chart.

---

## Problem Statement

OFFSET/LIMIT pagination is the most common approach in web applications, but it has a well-known performance problem: to fetch page 500, the database must scan and discard the first 9,980 rows before returning the 20 you actually want. At large dataset sizes and deep page depths this scan grows linearly.

Cursor (keyset) pagination solves this by using a stable indexed column value as a bookmark — `WHERE id > :last_seen_id LIMIT 20` — letting the database seek directly to the right position with no wasted work.

QueryPilot lets you observe this difference with real data, real SQL, and real timing measurements.

---

## Key Features

- **Dataset generation** — create 1,000, 10,000, or 50,000 `Order` records instantly.
- **OFFSET explorer** — navigate pages, see the generated SQL (`SELECT … LIMIT n OFFSET m`) and execution time for each fetch.
- **Cursor explorer** — navigate pages with signed, tamper-resistant cursor tokens. Same navigation feel, fundamentally different SQL.
- **Benchmark engine** — compare both methods at multiple page depths with warm-up runs and median timing over configurable iterations.
- **Live chart** — Chart.js bar chart showing median execution time per method per page depth, built from actual API results.
- **JSON API** — all functionality is exposed as REST endpoints, suitable for automation or integration.

---

## Architecture

```
Browser (vanilla JS + Chart.js)
        │  fetch()
        ▼
Django dev server (config/)
        │
pagination/ app
  ├── views.py          HTTP layer — validates input, delegates to business modules
  ├── paginator.py      OffsetPaginator, CursorPaginator, BadCursor
  ├── benchmark.py      BenchmarkEngine — warm-up + timed iterations + statistics
  ├── serializers.py    Model → JSON-safe dict (no DRF)
  ├── urls.py           URL routing
  ├── models.py         Order model (id, customer_name, total_amount, status, created_at)
  ├── management/       generate_orders management command
  ├── templates/        base.html + dashboard.html
  └── static/           dashboard.css + dashboard.js
        │
SQLite (db.sqlite3)
```

All business logic is separated from views. Views only validate HTTP inputs and delegate. Neither paginator nor benchmark class touches the HTTP request.

---

## Technology Stack

| Layer | Technology |
|---|---|
| Language | Python 3.14 |
| Framework | Django 6.1 |
| Database | SQLite (via Django ORM) |
| Frontend | Django templates + Vanilla JS |
| Charts | Chart.js 4 (CDN) |
| Testing | pytest + pytest-django + hypothesis |
| Dependencies | uv |

No React, no Docker, no PostgreSQL, no npm, no paid services.

---

## Project Structure

```
QueryPilot/
├── config/
│   ├── settings.py          Django settings (DEBUG=True, SQLite)
│   ├── urls.py              Root URL conf (includes pagination.urls)
│   └── wsgi.py / asgi.py
├── pagination/
│   ├── management/
│   │   └── commands/
│   │       └── generate_orders.py   Management command
│   ├── migrations/
│   │   └── 0001_initial.py
│   ├── static/pagination/
│   │   ├── css/dashboard.css
│   │   └── js/dashboard.js
│   ├── templates/pagination/
│   │   ├── base.html
│   │   └── dashboard.html
│   ├── tests/
│   │   ├── conftest.py
│   │   ├── test_offset.py      (24 tests)
│   │   ├── test_cursor.py      (29 tests)
│   │   ├── test_api.py         (53 tests)
│   │   └── test_benchmark.py   (14 tests)
│   ├── admin.py
│   ├── apps.py
│   ├── benchmark.py         BenchmarkEngine
│   ├── models.py            Order model
│   ├── paginator.py         OffsetPaginator, CursorPaginator
│   ├── serializers.py       Serialisation helpers
│   ├── urls.py              App URL patterns
│   └── views.py             All views (dashboard + 5 API endpoints)
├── .kiro/
│   ├── specs/querypilot/    requirements.md, design.md, tasks.md
│   └── steering/            Project conventions and API contract
├── .gitignore
├── LICENSE
├── README.md
├── manage.py
├── pyproject.toml
└── uv.lock
```

---

## Prerequisites

- **Python 3.14+**
- **[uv](https://docs.astral.sh/uv/)** — Python dependency manager

Install `uv` if you don't have it:
```bash
pip install uv
# or on macOS/Linux:
curl -LsSf https://astral.sh/uv/install.sh | sh
```

---

## Setup

```bash
# 1. Clone the repository
git clone https://github.com/your-username/querypilot.git
cd querypilot

# 2. Install all dependencies (creates .venv automatically)
uv sync --all-groups

# 3. Apply database migrations
uv run python manage.py migrate
```

---

## Generate Sample Data

```bash
# 1,000 orders (clears existing data first)
uv run python manage.py generate_orders --count 1000 --clear

# 10,000 orders
uv run python manage.py generate_orders --count 10000 --clear

# 50,000 orders
uv run python manage.py generate_orders --count 50000 --clear
```

Valid `--count` values: `1000`, `10000`, `50000`.  
Omit `--clear` to append to existing data.

---

## Run the Application

```bash
uv run python manage.py runserver
```

Open **http://localhost:8000** in your browser.

---

## Run Tests

```bash
uv run pytest
```

Expected output: **117 passed**.

---

## API Reference

All requests use `Content-Type: application/json` where a body is required.

### GET `/api/orders/offset/`

Fetch a page of orders using OFFSET/LIMIT.

| Parameter | Type | Default | Valid values |
|---|---|---|---|
| `page` | integer | 1 | ≥ 1 |
| `page_size` | integer | 20 | 10, 20, 50, 100 |

**Example:**
```bash
curl "http://localhost:8000/api/orders/offset/?page=5&page_size=20"
```

**Response:**
```json
{
  "results": [{"id": 81, "customer_name": "...", "total_amount": "142.50", "status": "completed", "created_at": "2026-11-28T05:44:00+00:00"}],
  "page": 5,
  "page_size": 20,
  "total_count": 1000,
  "total_pages": 50,
  "has_next": true,
  "has_previous": true,
  "sql": "SELECT ... LIMIT 20 OFFSET 80",
  "execution_time_ms": 1.234
}
```

---

### GET `/api/orders/cursor/`

Fetch a page of orders using cursor/keyset pagination.

| Parameter | Type | Default | Valid values |
|---|---|---|---|
| `cursor` | string | (absent = first page) | signed token from previous response |
| `direction` | string | `next` | `next`, `prev` |
| `page_size` | integer | 20 | 10, 20, 50, 100 |

**Example — first page:**
```bash
curl "http://localhost:8000/api/orders/cursor/"
```

**Example — next page:**
```bash
curl "http://localhost:8000/api/orders/cursor/?cursor=<next_cursor_token>&direction=next"
```

**Response:**
```json
{
  "results": [...],
  "next_cursor": "signed:token",
  "previous_cursor": null,
  "page_size": 20,
  "has_next": true,
  "has_previous": false,
  "sql": "SELECT ... WHERE id > 20 LIMIT 21",
  "execution_time_ms": 0.876
}
```

---

### POST `/api/data/generate/`

Generate sample Order records.

```bash
curl -X POST http://localhost:8000/api/data/generate/ \
  -H "Content-Type: application/json" \
  -d '{"count": 10000, "clear": true}'
```

**Response:** `{"created": 10000, "total": 10000}`

---

### DELETE `/api/data/clear/`

Delete all Order records.

```bash
curl -X DELETE http://localhost:8000/api/data/clear/
```

**Response:** `{"deleted": 10000}`

---

### POST `/api/benchmark/`

Run a timing benchmark comparing OFFSET and cursor pagination.

```bash
curl -X POST http://localhost:8000/api/benchmark/ \
  -H "Content-Type: application/json" \
  -d '{
    "dataset_size": 10000,
    "page_size": 20,
    "page_depths": [1, 10, 100, 500],
    "iterations": 5
  }'
```

| Parameter | Type | Default | Valid values |
|---|---|---|---|
| `dataset_size` | integer | — | 1000, 10000, 50000 |
| `page_size` | integer | 20 | 10, 20, 50, 100 |
| `page_depths` | list[int] | [1,10,50,100] | each ≥ 1 |
| `iterations` | integer | 5 | 2–20 |

**Response:**
```json
{
  "results": [
    {"method": "offset", "page_depth": 1, "median_time_ms": 0.45, "min_time_ms": 0.41, "max_time_ms": 0.52, "query_count": 2, "result_count": 20},
    {"method": "cursor", "page_depth": 1, "median_time_ms": 0.38, "min_time_ms": 0.35, "max_time_ms": 0.44, "query_count": 1, "result_count": 20}
  ],
  "limitations": ["SQLite page cache warms up after the first query...", "..."]
}
```

---

## Benchmark Methodology

1. **Pre-flight navigation** — cursor method navigates to the target page depth without timing (to obtain the starting cursor).
2. **Warm-up** — one iteration is run and discarded to warm the SQLite page cache.
3. **Measured iterations** — `N` timed iterations using `time.perf_counter()`.
4. **Reported statistic** — `statistics.median(times)` is reported as the representative time. Min and max are also included.

Every benchmark response includes a `limitations` array disclosing factors that affect result interpretation (page cache, single-process, Python overhead, etc.).

**Important:** Results are for relative comparison between methods on the same machine — not absolute performance guarantees.

---

## How Cursor Pagination Works

**OFFSET query (page 500, page_size 20):**
```sql
SELECT * FROM pagination_order ORDER BY id LIMIT 20 OFFSET 9980;
```
The database scans 9,980 rows and discards them before returning 20.

**Cursor query (equivalent depth):**
```sql
SELECT * FROM pagination_order WHERE id > 9980 ORDER BY id LIMIT 21;
```
The database seeks directly to `id = 9980` via the primary key B-tree index — no rows are scanned and discarded.

Cursors are signed with `django.core.signing` (HMAC-SHA256) so they cannot be tampered with or forged. Any manipulation returns HTTP 400.

**Known limitations of cursor pagination:**
- No random access — you cannot jump to page 500 without navigating pages 1–499 first.
- No total row count without an extra COUNT query.
- Inserting records between fetches may cause a record to appear on two consecutive pages.
- Deleting the cursor-boundary record may cause a gap; forward navigation skips to the next available id.

---

## Security Notes

- `DEBUG = True` is set for development — required for SQL capture via `connection.queries`. Never deploy with `DEBUG = True`.
- `SECRET_KEY` in `settings.py` is the insecure default from `django-admin startproject`. Replace it with a strong random key before any public deployment.
- Cursors use `django.core.signing` with a project-specific salt and expire after 1 hour.
- All API views use Django's ORM — no raw SQL, no injection risk.
- POST/DELETE API views are `@csrf_exempt` for JSON API access — appropriate for a local dev tool. Add CSRF or token auth before any production exposure.

---

## Limitations and Future Improvements

| Limitation | Notes |
|---|---|
| SQLite only | Adding PostgreSQL would require a composite index on `(created_at, id)` for time-ordered cursor pagination |
| Single-field cursor | A multi-field cursor `(created_at, id)` would support stable ordering with tied timestamps |
| No auth | Add `django-allauth` or token auth if exposing over a network |
| No async views | Django async views would allow parallel benchmark runs |
| Benchmark page cache | Results reflect warm-cache performance; cold-start numbers would be higher for both methods |

---

## Licence

[MIT](LICENSE)
