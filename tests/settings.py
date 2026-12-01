"""Minimal standalone Django settings for testing the querypilot library in isolation."""

SECRET_KEY = "querypilot-core-test-secret-key"

DEBUG = False

INSTALLED_APPS = [
    "tests.testapp",
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}

USE_TZ = True
TIME_ZONE = "UTC"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
