---
inclusion: manual
name: api-contract
description: Full JSON API contract for QueryPilot endpoints. Activate when implementing or modifying views.py, urls.py, or dashboard.js.
---

# QueryPilot API Contract

Base URL: `http://localhost:8000`

All request bodies are JSON. All responses are JSON unless noted.

---

## GET `/api/orders/offset/`

Fetch a page of orders using OFFSET pagination.

### Query parameters

| Param       | Type    | Default | Constraints              |
|-------------|---------|---------|--------------------------|
| `page`      | integer | 1       | ≥ 1                      |
| `page_size` | integer | 20      | one of: 10, 20, 50, 100  |

### Success response — 200

```json
{
  "results": [
    {
      "id": 1,
      "customer_name": "Alice Smith",
      "total_amount": "142.50",
      "status": "completed",
      "created_at": "2026-11-28T05:44:00Z"
    }
  ],
  "page": 1,
  "page_size": 20,
  "total_count": 1000,
  "total_pages": 50,
  "has_next": true,
  "has_previous": false,
  "sql": "SELECT ... LIMIT 20 OFFSET 0",
  "execution_time_ms": 1.23
}
```

### Error responses

| Condition              | Status | Body                             |
|------------------------|--------|----------------------------------|
| `page` ≤ 0             | 400    | `{"error": "invalid_page"}`      |
| unsupported `page_size`| 400    | `{"error": "invalid_page_size"}` |

---

## GET `/api/orders/cursor/`

Fetch a page of orders using cursor pagination.

### Query parameters

| Param       | Type   | Default  | Constraints              |
|-------------|--------|----------|--------------------------|
| `cursor`    | string | (absent) | signed token or absent   |
| `direction` | string | `"next"` | `"next"` or `"prev"`     |
| `page_size` | integer| 20       | one of: 10, 20, 50, 100  |

### Success response — 200

```json
{
  "results": [...],
  "next_cursor": "signed:token:here",
  "previous_cursor": null,
  "page_size": 20,
  "has_next": true,
  "has_previous": false,
  "sql": "SELECT ... WHERE id > 20 LIMIT 21",
  "execution_time_ms": 0.87
}
```

`next_cursor` is `null` on the last page. `previous_cursor` is `null` on the first page.

### Error responses

| Condition                   | Status | Body                              |
|-----------------------------|--------|-----------------------------------|
| Tampered / expired cursor   | 400    | `{"error": "invalid_cursor"}`     |
| unsupported `page_size`     | 400    | `{"error": "invalid_page_size"}`  |

---

## POST `/api/data/generate/`

Generate sample Order records.

### Request body

```json
{"count": 1000, "clear": true}
```

| Field   | Type    | Required | Constraints          |
|---------|---------|----------|----------------------|
| `count` | integer | yes      | one of: 1000, 10000, 50000 |
| `clear` | boolean | no       | default: false       |

### Success response — 200

```json
{"created": 1000, "total": 1000}
```

### Error response

| Condition       | Status | Body                           |
|-----------------|--------|--------------------------------|
| invalid `count` | 400    | `{"error": "invalid_count"}`   |

---

## DELETE `/api/data/clear/`

Delete all Order records.

### Success response — 200

```json
{"deleted": 1000}
```

---

## POST `/api/benchmark/`

Run a timing benchmark comparing OFFSET and cursor pagination.

### Request body

```json
{
  "dataset_size": 10000,
  "page_size": 20,
  "page_depths": [1, 10, 100, 500],
  "iterations": 5
}
```

| Field          | Type         | Required | Constraints               |
|----------------|--------------|----------|---------------------------|
| `dataset_size` | integer      | yes      | one of: 1000, 10000, 50000|
| `page_size`    | integer      | no       | one of: 10, 20, 50, 100 (default 20) |
| `page_depths`  | list[integer]| no       | each ≥ 1 (default [1,10,50,100]) |
| `iterations`   | integer      | no       | 2–20 (default 5)          |

### Success response — 200

```json
{
  "results": [
    {
      "method": "offset",
      "page_depth": 1,
      "median_time_ms": 0.45,
      "min_time_ms": 0.41,
      "max_time_ms": 0.52,
      "query_count": 2,
      "result_count": 20
    },
    {
      "method": "cursor",
      "page_depth": 1,
      "median_time_ms": 0.38,
      "min_time_ms": 0.35,
      "max_time_ms": 0.44,
      "query_count": 1,
      "result_count": 20
    }
  ],
  "limitations": [
    "SQLite page cache warms up after the first query; results reflect warm-cache performance.",
    "Measurements include Python interpreter overhead.",
    "Results are for relative comparison only, not absolute latency guarantees.",
    "No network or connection overhead is modelled (single-process, local file database)."
  ]
}
```

### Error responses

| Condition                         | Status | Body                                                           |
|-----------------------------------|--------|----------------------------------------------------------------|
| invalid `iterations`              | 400    | `{"error": "invalid_iterations"}`                             |
| invalid `dataset_size`            | 400    | `{"error": "invalid_dataset_size"}`                           |
| row count ≠ `dataset_size`        | 409    | `{"error": "dataset_mismatch", "current_count": N, "requested": M}` |
