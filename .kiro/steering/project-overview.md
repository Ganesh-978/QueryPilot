---
inclusion: always
---

# QueryPilot — Project Overview

QueryPilot is a Django application that demonstrates and benchmarks OFFSET/LIMIT versus cursor/keyset pagination on SQLite. It is not a general-purpose web app — every feature exists to illustrate a pagination concept.

## Key facts

- **Language / framework:** Python 3.14, Django 6.1.3
- **Database:** SQLite (file: `db.sqlite3`)
- **Dependency manager:** `uv` — always use `uv add` and `uv run`; never use pip directly
- **Frontend:** Django templates + vanilla JavaScript + Chart.js (CDN); no npm, no React
- **Testing:** pytest + pytest-django + hypothesis

## Running the project

```bash
# Apply migrations
uv run python manage.py migrate

# Generate sample data
uv run python manage.py generate_orders --count 1000 --clear

# Start dev server
uv run python manage.py runserver

# Run tests
uv run pytest
```

## Application structure

| Path                              | Purpose                                      |
|-----------------------------------|----------------------------------------------|
| `config/`                         | Django project settings and root URLs        |
| `pagination/`                     | The only Django app — all feature code lives here |
| `pagination/models.py`            | `Order` model (do not change without a migration) |
| `pagination/paginator.py`         | `OffsetPaginator` and `CursorPaginator`      |
| `pagination/benchmark.py`         | `BenchmarkEngine`                            |
| `pagination/serializers.py`       | Model → dict conversion                      |
| `pagination/views.py`             | All views (dashboard + JSON API)             |
| `pagination/urls.py`              | App URL patterns                             |
| `pagination/management/commands/` | `generate_orders` management command         |
| `pagination/templates/`           | HTML templates                               |
| `pagination/static/`              | CSS and JS                                   |
| `pagination/tests/`               | All tests                                    |

## Order model

```python
class Order(models.Model):
    id            # BigAutoField PK — also the cursor key
    customer_name # CharField(100)
    total_amount  # DecimalField(10,2) — serialised as str in JSON
    status        # "pending" | "processing" | "completed" | "cancelled"
    created_at    # DateTimeField(auto_now_add=True)
    # Meta: ordering = ["id"]
```

## What NOT to do

- Do not add PostgreSQL, Redis, Celery, or any cloud service.
- Do not add React, Vue, or any JavaScript build step.
- Do not add Docker.
- Do not modify the `Order` model schema without creating a new migration.
- Do not use `pip install` — use `uv add`.
- Do not commit `.venv/` or `db.sqlite3`.
