from django.urls import path
from . import views

urlpatterns = [
    # Dashboard
    path("", views.DashboardView.as_view(), name="dashboard"),
    # OFFSET pagination API
    path("api/orders/offset/", views.OffsetAPIView.as_view(), name="api-offset"),
    # Cursor pagination API (original ID-only)
    path("api/orders/cursor/", views.CursorAPIView.as_view(), name="api-cursor"),
    # Keyset pagination API (querypilot multi-column)
    path("api/orders/keyset/", views.KeysetAPIView.as_view(), name="api-keyset"),
    # Count-free offset pagination API
    path("api/orders/countless/", views.CountlessAPIView.as_view(), name="api-countless"),
    # Benchmark API
    path("api/benchmark/", views.BenchmarkAPIView.as_view(), name="api-benchmark"),
    # Data generation API
    path("api/data/generate/", views.GenerateAPIView.as_view(), name="api-generate"),
    path("api/data/clear/", views.ClearAPIView.as_view(), name="api-clear"),
]
