"""A01 and ENV01: only exercise the isolated Django test database."""

import runpy

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import Client, override_settings

from sandbox.models import Sample


@pytest.mark.django_db(transaction=True)
def test_upgrade_from_previous_schema() -> None:
    # This first release has no earlier sandbox migration. Use Django's prior schema.
    assert connection.settings_dict["NAME"] == "test_tsv_local"
    call_command("migrate", "contenttypes", "0001", interactive=False, verbosity=0)
    try:
        Sample.objects.create(code="upgrade", label="Before migration")
    finally:
        call_command("migrate", interactive=False, verbosity=0)
    assert Sample.objects.get(pk="upgrade").label == "Before migration"


@pytest.mark.django_db
def test_local_start_page(client: Client) -> None:
    call_command("seed_local")
    response = client.get("/")
    assert response.status_code == 200
    assert b"DEV" in response.content
    assert b"TSV Aschach" in response.content
    assert Sample.objects.count() == 3
    for row in Sample.objects.all():
        assert row.label.encode() in response.content
    assert client.post("/").status_code == 405


@pytest.mark.django_db
def test_restart_preserves_changes_and_reset_only_restores_samples() -> None:
    assert connection.vendor == "postgresql"
    call_command("seed_local")
    first = Sample.objects.get(pk="demo-1")
    original = first.label
    first.label = "Local edit"
    first.save()
    Sample.objects.create(code="probe", label="Keep this")
    call_command("seed_local")
    assert Sample.objects.count() == 4
    first.refresh_from_db()
    assert first.label == "Local edit"
    call_command("seed_local", reset=True)
    first.refresh_from_db()
    assert first.label == original
    assert Sample.objects.get(pk="probe").label == "Keep this"


@override_settings(ENVIRONMENT="production")
def test_seed_refuses_non_local_target() -> None:
    with pytest.raises(CommandError, match="local"):
        call_command("seed_local", reset=True)


@pytest.mark.django_db
def test_untrusted_host_is_rejected(client: Client) -> None:
    assert client.get("/", HTTP_HOST="not-local.invalid").status_code == 400


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("TSV_ENVIRONMENT", "production"),
        ("TSV_DB_SOCKET", "remote.invalid"),
        ("PGHOSTADDR", "192.0.2.1"),
        ("PGSERVICE", "external"),
    ],
)
def test_reject_unsafe_settings(monkeypatch: pytest.MonkeyPatch, name: str, value: str) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ImproperlyConfigured):
        runpy.run_path("config/settings.py")
