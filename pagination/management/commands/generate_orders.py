"""
Management command to generate sample Order records for QueryPilot demos.

Usage:
    python manage.py generate_orders --count 1000
    python manage.py generate_orders --count 10000 --clear
"""

import random
import string
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError

from pagination.models import Order

VALID_COUNTS = [1000, 10000, 50000]

FIRST_NAMES = [
    "Alice", "Bob", "Carol", "David", "Eve", "Frank", "Grace", "Heidi",
    "Ivan", "Judy", "Karl", "Lisa", "Mallory", "Nancy", "Oscar", "Peggy",
    "Quinn", "Rob", "Susan", "Trent", "Uma", "Victor", "Wendy", "Xavier",
    "Yvonne", "Zara",
]

LAST_NAMES = [
    "Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller",
    "Davis", "Martinez", "Wilson", "Anderson", "Taylor", "Thomas", "Jackson",
    "White", "Harris", "Martin", "Thompson", "Young", "King", "Scott",
    "Green", "Baker", "Adams", "Nelson", "Carter", "Mitchell", "Perez",
]

BATCH_SIZE = 1000


def _random_name() -> str:
    return f"{random.choice(FIRST_NAMES)} {random.choice(LAST_NAMES)}"


def _random_amount() -> Decimal:
    return Decimal(f"{random.uniform(1.0, 9999.99):.2f}")


def _random_status() -> str:
    return random.choice([s[0] for s in Order.Status.choices])


class Command(BaseCommand):
    help = "Generate sample Order records for QueryPilot demos."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--count",
            type=int,
            choices=VALID_COUNTS,
            required=True,
            help=f"Number of orders to generate. Valid values: {VALID_COUNTS}.",
        )
        parser.add_argument(
            "--clear",
            action="store_true",
            default=False,
            help="Delete all existing Order records before generating new ones.",
        )

    def handle(self, *args, **options) -> None:
        count: int = options["count"]
        clear: bool = options["clear"]

        if clear:
            deleted, _ = Order.objects.all().delete()
            self.stdout.write(f"Cleared {deleted} existing order(s).")

        self.stdout.write(f"Generating {count:,} orders in batches of {BATCH_SIZE}...")

        created_total = 0
        batch: list[Order] = []

        for i in range(count):
            batch.append(
                Order(
                    customer_name=_random_name(),
                    total_amount=_random_amount(),
                    status=_random_status(),
                )
            )
            if len(batch) >= BATCH_SIZE:
                Order.objects.bulk_create(batch)
                created_total += len(batch)
                batch = []
                self.stdout.write(f"  ... {created_total:,} created", ending="\r")

        if batch:
            Order.objects.bulk_create(batch)
            created_total += len(batch)

        total_in_db = Order.objects.count()
        self.stdout.write("")
        self.stdout.write(
            self.style.SUCCESS(
                f"Done. Created {created_total:,} orders. Total in database: {total_in_db:,}."
            )
        )
