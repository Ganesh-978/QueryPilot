"""Combined Django settings for running both Lab and Core test suites."""

from config.settings import *  # noqa: F401, F403

INSTALLED_APPS = [*INSTALLED_APPS, "tests.testapp"]  # noqa: F405
