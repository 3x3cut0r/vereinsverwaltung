"""Local development only. No fallback to a remote database or mail server."""

import os
import secrets
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

ENVIRONMENT = os.environ.get("TSV_ENVIRONMENT")
if ENVIRONMENT != "local":
    raise ImproperlyConfigured("This configuration requires TSV_ENVIRONMENT=local.")

SOCKET_DIR = os.environ.get("TSV_DB_SOCKET", "/var/run/postgresql")
if os.environ.get("PGHOSTADDR") or os.environ.get("PGSERVICE"):
    raise ImproperlyConfigured("Unset PGHOSTADDR and PGSERVICE for the local sandbox.")
if not Path(SOCKET_DIR).is_absolute() or "," in SOCKET_DIR:
    raise ImproperlyConfigured("The local database requires a Unix socket directory.")

SECRET_KEY = secrets.token_urlsafe(64)
DEBUG = False
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]"]
ROOT_URLCONF = "config.urls"
INSTALLED_APPS = ["django.contrib.contenttypes", "sandbox"]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True}]
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": "tsv_local",
        "USER": "tsv_local",
        "HOST": SOCKET_DIR,
        "PORT": "5432",
    }
}
TIME_ZONE = "Europe/Berlin"
LANGUAGE_CODE = "de-de"
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
