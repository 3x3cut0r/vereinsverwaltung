"""Explicit, isolated application environments. Never default to production."""

import os
import re
import secrets
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

ENVIRONMENT = os.environ.get("TSV_ENVIRONMENT", "")
PROJECTS = {
    "local": r"tsv-local|tsv-smoke-[0-9]+-[0-9]+",
    "ci": r"tsv-ci-[0-9]+-[0-9]+",
    "dev": "tsv-dev",
    "prod": "tsv-prod",
}
PROJECT = os.environ.get("TSV_PROJECT", "tsv-local" if ENVIRONMENT == "local" else "")
if ENVIRONMENT not in PROJECTS or not re.fullmatch(
    rf"{PROJECTS[ENVIRONMENT]}|tsv-check-{ENVIRONMENT}-[0-9]+", PROJECT
):
    raise ImproperlyConfigured("Environment and Compose project do not match.")

DEV_REVISION = os.environ.get("DEV_REVISION", "") if ENVIRONMENT == "dev" else ""
if ENVIRONMENT == "dev" and not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", DEV_REVISION):
    raise ImproperlyConfigured("DEV_REVISION must be a full lowercase Git commit ID.")

# Compose merges environment maps, so a second override leaves both markers behind.
if any(f"TSV_{name.upper()}_STACK" in os.environ for name in PROJECTS if name != ENVIRONMENT):
    raise ImproperlyConfigured("Use exactly one environment override.")

if any(
    os.environ.get(name)
    for name in ("PGHOSTADDR", "PGSERVICE", "DATABASE_URL", "EMAIL_HOST", "EMAIL_BACKEND")
) or os.environ.get("DEBUG", "0").lower() not in {"0", "false"}:
    raise ImproperlyConfigured("Unsafe database, mail or debug override.")

SOCKET_DIR = os.environ.get("TSV_DB_SOCKET", "/var/run/postgresql")
if ENVIRONMENT != "local" and "TSV_DB_SOCKET" in os.environ:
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


REMOTE = ENVIRONMENT in {"dev", "prod"}
SECRET_KEY = read_secret("django_key", 50) if REMOTE else secrets.token_urlsafe(64)
DB_PASSWORD = read_secret("db_password", 32) if REMOTE else ""
if SECRET_KEY == DB_PASSWORD:
    raise ImproperlyConfigured("Signing and database secrets must differ.")

DEBUG = False
HOST = (
    "dev.vereinsverwaltung.tsv-aschach.de"
    if ENVIRONMENT == "dev"
    else "vereinsverwaltung.tsv-aschach.de"
)
ALLOWED_HOSTS = [HOST] if REMOTE else ["localhost", "127.0.0.1", "[::1]"]
CSRF_TRUSTED_ORIGINS = [f"https://{HOST}"] if REMOTE else []
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE = SECURE_SSL_REDIRECT = REMOTE
CSRF_COOKIE_NAME = f"tsv_{ENVIRONMENT}_csrf"
SESSION_COOKIE_NAME = f"tsv_{ENVIRONMENT}_session"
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
        "NAME": f"tsv_{ENVIRONMENT}",
        "USER": f"tsv_{ENVIRONMENT}",
        "PASSWORD": DB_PASSWORD,
        "HOST": SOCKET_DIR,
        "PORT": "5432",
    }
}
TIME_ZONE = "Europe/Berlin"
LANGUAGE_CODE = "de-de"
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
