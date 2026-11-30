"""
Shared pytest fixtures for QueryPilot tests.
"""

import pytest
from decimal import Decimal

from pagination.models import Order


def make_orders(count: int, start_id_hint: int = 1) -> list[Order]:
    """
    Create ``count`` Order objects with deterministic data.
    Returns the created instances (with ids assigned).
    """
    orders = [
        Order(
            customer_name=f"Customer {i}",
            total_amount=Decimal(f"{(i % 100) + 1}.00"),
            status=["pending", "processing", "completed", "cancelled"][i % 4],
        )
        for i in range(count)
    ]
    return Order.objects.bulk_create(orders)


@pytest.fixture
def orders_1000(db):
    """1,000 Order records in the database."""
    return make_orders(1000)


@pytest.fixture
def orders_100(db):
    """100 Order records in the database."""
    return make_orders(100)


@pytest.fixture
def orders_20(db):
    """Exactly 20 Order records."""
    return make_orders(20)


@pytest.fixture
def empty_db(db):
    """Ensure the database is empty."""
    Order.objects.all().delete()
