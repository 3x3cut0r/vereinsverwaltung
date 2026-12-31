"""Explicit, isolated application environments. Never default to production."""

import os
import re
import secrets
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured


def deployment_prefix(name: str) -> str:
    value = os.environ.get(name, "club")
    if value == "pg" or not re.fullmatch(r"[a-z][a-z0-9]{0,30}", value):
        raise ImproperlyConfigured(f"Invalid {name}.")
    return value


def deployment_host(name: str) -> str:
    host = os.environ.get(name, "")
    labels = host.split(".")
    if (
        len(host) > 253
        or len(labels) < 2
        or labels[-1] == "localhost"
        or not labels[-1].isalpha()
        or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part) for part in labels)
    ):
        raise ImproperlyConfigured(f"Invalid {name}.")
    return host


ENVIRONMENT = os.environ.get("CLUB_ENVIRONMENT", "")
REMOTE = ENVIRONMENT in {"dev", "prod"}
PROJECT_PREFIX = deployment_prefix("CLUB_PROJECT_PREFIX") if REMOTE else "club"
DB_PREFIX = deployment_prefix("CLUB_DB_PREFIX") if REMOTE else "club"
PROJECTS = {
    "local": r"club-local|club-smoke-[0-9]+-[0-9]+",
    "ci": r"club-ci-[0-9]+-[0-9]+",
    "dev": f"{PROJECT_PREFIX}-dev",
    "prod": f"{PROJECT_PREFIX}-prod",
}
PROJECT = os.environ.get("CLUB_PROJECT", "club-local" if ENVIRONMENT == "local" else "")
if ENVIRONMENT not in PROJECTS or not re.fullmatch(
    rf"{PROJECTS[ENVIRONMENT]}|club-check-{ENVIRONMENT}-[0-9]+", PROJECT
):
    raise ImproperlyConfigured("Environment and Compose project do not match.")

DEV_REVISION = os.environ.get("DEV_REVISION", "") if ENVIRONMENT == "dev" else ""
DEV_REVISION_PATTERN = r"[0-9a-f]{40}(?:[0-9a-f]{24})?"
if ENVIRONMENT == "dev" and not re.fullmatch(DEV_REVISION_PATTERN, DEV_REVISION):
    raise ImproperlyConfigured("DEV_REVISION must be a full lowercase Git commit ID.")

# Compose merges environment maps, so a second override leaves both markers behind.
if any(f"CLUB_{name.upper()}_STACK" in os.environ for name in PROJECTS if name != ENVIRONMENT):
    raise ImproperlyConfigured("Use exactly one environment override.")

if any(
    os.environ.get(name)
    for name in ("PGHOSTADDR", "PGSERVICE", "DATABASE_URL", "EMAIL_HOST", "EMAIL_BACKEND")
) or os.environ.get("DEBUG", "0").lower() not in {"0", "false"}:
    raise ImproperlyConfigured("Unsafe database, mail or debug override.")

SOCKET_DIR = os.environ.get("CLUB_DB_SOCKET", "/var/run/postgresql")
if ENVIRONMENT != "local" and "CLUB_DB_SOCKET" in os.environ:
    raise ImproperlyConfigured("Socket overrides are local only.")
if not Path(SOCKET_DIR).is_absolute() or "," in SOCKET_DIR:
    raise ImproperlyConfigured("The local database requires a Unix socket directory.")


def read_secret(name: str, minimum: int) -> str:
    try:
        value = Path(f"/run/secrets/{ENVIRONMENT}_{name}").read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise ImproperlyConfigured(f"Missing or unreadable {name}.") from error
    if len(value) < minimum or not value.isprintable() or " " in value:
        raise ImproperlyConfigured(f"Invalid {name}.")
    return value


SECRET_KEY = read_secret("django_key", 50) if REMOTE else secrets.token_urlsafe(64)
DB_PASSWORD = read_secret("db_password", 32) if REMOTE else ""
if SECRET_KEY == DB_PASSWORD:
    raise ImproperlyConfigured("Signing and database secrets must differ.")

DEBUG = False
HOST = "localhost"
if REMOTE:
    dev_host = deployment_host("CLUB_DEV_HOST")
    prod_host = deployment_host("CLUB_PROD_HOST")
    if dev_host == prod_host:
        raise ImproperlyConfigured("DEV and production hosts must differ.")
    HOST = dev_host if ENVIRONMENT == "dev" else prod_host
ALLOWED_HOSTS = [HOST] if REMOTE else ["localhost", "127.0.0.1", "[::1]"]
CSRF_TRUSTED_ORIGINS = [f"https://{HOST}"] if REMOTE else []
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE = SECURE_SSL_REDIRECT = REMOTE
CSRF_COOKIE_NAME = f"club_{ENVIRONMENT}_csrf"
SESSION_COOKIE_NAME = f"club_{ENVIRONMENT}_session"
MEDIA_ROOT = f"/app/files/{ENVIRONMENT}"
ROOT_URLCONF = "config.urls"
INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.sessions",
    "config.club",
]
if ENVIRONMENT != "prod":
    INSTALLED_APPS.append("sandbox")
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "config.club.import_limits.ImportRequestLimitMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.auth.middleware.LoginRequiredMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
LOGIN_URL = "login"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": f"django.contrib.auth.password_validation.{validator}"}
    for validator in (
        "UserAttributeSimilarityValidator",
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
    )
]
LOGIN_REDIRECT_URL = "overview"
LOGOUT_REDIRECT_URL = "login"
CSRF_FAILURE_VIEW = "config.views.csrf_failure"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [Path(__file__).parent / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": ["config.views.environment"]},
    }
]
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": f"{DB_PREFIX}_{ENVIRONMENT}",
        "USER": f"{DB_PREFIX}_{ENVIRONMENT}",
        "PASSWORD": DB_PASSWORD,
        "HOST": SOCKET_DIR,
        "PORT": "5432",
    }
}
TIME_ZONE = "Europe/Berlin"
LANGUAGE_CODE = "de-de"
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
