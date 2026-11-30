---
inclusion: manual
name: pagination-concepts
description: Explains OFFSET and cursor pagination mechanics, trade-offs, and implementation details specific to QueryPilot. Activate when working on paginator.py, benchmark.py, or any pagination-related feature.
---

# Pagination Concepts Reference

## OFFSET/LIMIT pagination

### How it works
```sql
SELECT * FROM pagination_order ORDER BY id ASC LIMIT 20 OFFSET 80;
```
Page N at page_size P → `OFFSET = (N-1) * P`.

### Why it degrades at depth
SQLite (and most SQL engines) must scan and discard all rows up to the offset before returning results. At `OFFSET 40000`, the engine reads 40,000 rows it doesn't return. This makes deep pages progressively slower.

### Advantages
- Supports random access (jump to page 47 directly).
- Simple to implement.
- `total_count` is easy to compute with a COUNT query.

### Disadvantages
- O(offset) work per query.
- Inconsistent results if rows are inserted/deleted between pages (the classic "phantom row" and "skipped row" problems).

---

## Cursor/keyset pagination

### How it works
Instead of skipping rows, use the last-seen primary key as a bookmark:
```sql
-- Forward, after id=80:
SELECT * FROM pagination_order WHERE id > 80 ORDER BY id ASC LIMIT 20;

-- Backward, before id=21:
SELECT * FROM pagination_order WHERE id < 21 ORDER BY id DESC LIMIT 20;
-- (then reverse the result list)
```

### Why it's faster at depth
The `id > N` predicate, combined with SQLite's B-tree index on `id`, allows the engine to seek directly to the right position. No rows before the cursor are scanned.

### Cursor encoding in QueryPilot
Cursors are signed tokens produced by `django.core.signing`:
```python
# Encode
token = signing.dumps({"id": last_id}, salt="querypilot.cursor")

# Decode
payload = signing.loads(token, salt="querypilot.cursor", max_age=3600)
last_id = payload["id"]
```
- Tampered tokens raise `signing.BadSignature` → mapped to `BadCursor`.
- Tokens older than 3,600 seconds raise `signing.SignatureExpired` → mapped to `BadCursor`.
- Never expose raw `id` values as cursors — always use signed tokens.

### `has_next` / `has_previous` detection without COUNT
Fetch `page_size + 1` rows. If more than `page_size` rows are returned, `has_next = True`; trim the extra row before returning results. For backward pages, `has_previous` is detected the same way.

### Known limitations (must be documented in API responses)
1. **Inserts during pagination:** A new record inserted between two page fetches may appear twice (once at the end of page N and once at the start of page N+1 if its id falls in the gap).
2. **Deletes during pagination:** A deleted record that was the cursor boundary disappears; the next page starts from the next available id, so records may be skipped.
3. **No random access:** You cannot jump to page 47 without first navigating to page 46.
4. **No total count:** Cursor pagination does not provide a total row count without an additional COUNT query.

---

## Benchmark methodology

### Warm-up
The first iteration is always discarded. SQLite's page cache is cold on the first read and warm on subsequent reads. Without a warm-up, the first measurement is an outlier.

### Median over multiple runs
Use `statistics.median(times)` over `N` iterations (default 5, max 20). The median is more robust than the mean for timing data with occasional OS scheduling noise.

### Pre-flight navigation (cursor benchmark)
To benchmark page depth D, the cursor for page D must be obtained first. This is done by navigating D-1 pages forward before the timed loop starts. This navigation is not counted in the benchmark time.

### Limitations to report to users
- SQLite page cache: results improve after warm-up; they do not reflect cold-start production latency.
- Single-process, same-machine measurement: no network overhead, no connection pooling.
- Dataset resides on a local SSD or HDD; storage speed affects absolute numbers.
- Python interpreter overhead is included in every timing measurement.
- Results are for relative comparison only, not absolute performance guarantees.
