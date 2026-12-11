"""Fast local test configuration; production and development continue using PostgreSQL."""

from .settings import *  # noqa: F403

SECRET_KEY = "cohlytics-test-secret-key-not-for-production"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
