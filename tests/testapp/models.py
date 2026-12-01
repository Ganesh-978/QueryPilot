"""Test-only Django models used by the standalone querypilot core test suite."""

import uuid

from django.db import models


class SampleOrder(models.Model):
    """Generic test model representing ordered records with numeric PKs."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PROCESSING = "processing", "Processing"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    customer_name = models.CharField(max_length=100)
    total_amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return f"SampleOrder #{self.id} - {self.customer_name}"


class UUIDRecord(models.Model):
    """Test model with a UUID primary key for verifying UUID keyset cursors."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    label = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return f"UUIDRecord {self.id} - {self.label}"
