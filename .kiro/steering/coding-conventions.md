---
inclusion: always
---

# QueryPilot — Coding Conventions

## Python style

- Follow PEP 8. Max line length: 100 characters.
- Use type hints on all public function signatures.
- Use dataclasses for structured return values (e.g. `OffsetPage`, `CursorPage`, `BenchmarkResult`).
- Use `@dataclass(frozen=True)` for immutable result objects.
- Prefer explicit over clever. Avoid metaclass magic, monkey-patching, or dynamic attribute injection.

## Django conventions

- Views do input validation and delegate logic to `paginator.py` / `benchmark.py`. No business logic in views.
- Use `JsonResponse` for API endpoints. Do not use DRF — there is no DRF dependency.
- Use `TemplateResponse` for the dashboard view.
- Use `django.core.signing` for cursor encoding — never roll custom HMAC.
- Decimal fields (`total_amount`) must be converted to `str` before passing to `JsonResponse`.
- Use `Order.objects.bulk_create(batch, batch_size=1000)` for data generation.
- Check `DEBUG` before relying on `connection.queries`; warn if it is empty.

## Error responses

All API error responses follow this shape:
```json
{"error": "<snake_case_code>", "detail": "<optional human message>"}
```

Standard error codes: `invalid_page`, `invalid_page_size`, `invalid_cursor`, `invalid_count`, `dataset_mismatch`, `internal_error`.

## Tests

- Test files live in `pagination/tests/` as a package.
- Use `pytest` and `pytest-django` — no `unittest.TestCase` subclasses unless unavoidable.
- Use `@pytest.mark.django_db` for any test that touches the database.
- Use `baker` or plain `Order.objects.create()` for fixtures — no Faker in tests.
- Do not test Django internals (ORM, admin, signing) — test our own code's behaviour.
- Each test file covers one module: `test_offset.py`, `test_cursor.py`, `test_benchmark.py`, `test_api.py`.

## JavaScript

- Vanilla JS only. No jQuery, Lodash, or npm packages.
- Use `async/await` with `fetch()`.
- Separate concerns: data fetching functions, render functions, event handlers.
- Never embed SQL or sensitive data in the frontend.
- Always handle the loading and error states explicitly.

## Git

- Commit messages: imperative mood, ≤72 chars subject line.
- Do not commit `db.sqlite3`, `.venv/`, `__pycache__/`, or `*.pyc`.
- Never force-push to `main`.
