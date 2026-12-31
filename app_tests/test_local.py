"""A01 and ENV01: only exercise the isolated Django test database."""

import os
import runpy
from unittest.mock import patch

import pytest
from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import Client, override_settings

from sandbox.demo_package import reference_package
from sandbox.models import Sample


@pytest.fixture
def sandbox_environment() -> str:
    environment: str = settings.ENVIRONMENT
    assert environment in {"local", "ci"}
    assert connection.settings_dict["NAME"] == f"test_club_{environment}"
    return environment


@pytest.mark.django_db(transaction=True)
@pytest.mark.usefixtures("sandbox_environment")
def test_upgrade_from_previous_schema() -> None:
    # This first release has no earlier sandbox migration. Use Django's prior schema.
    call_command("migrate", "contenttypes", "0001", interactive=False, verbosity=0)
    try:
        Sample.objects.create(code="upgrade", label="Before migration")
    finally:
        call_command("migrate", interactive=False, verbosity=0)
    assert Sample.objects.get(pk="upgrade").label == "Before migration"


@pytest.mark.django_db
def test_sandbox_start_page(client: Client, sandbox_environment: str) -> None:
    if sandbox_environment == "local":
        call_command("seed_local")
    else:
        Sample.objects.bulk_create(
            [Sample(code=f"ci-{number}", label=f"CI sample {number}") for number in range(1, 4)]
        )
    user = User.objects.create_user(username="sandbox-test")
    user.groups.add(Group.objects.create(name="administrator"))
    client.force_login(user)
    response = client.get("/samples/")
    assert response.status_code == 200
    assert b"DEV" in response.content
    assert reference_package("1").short_name.encode() not in response.content
    assert Sample.objects.count() == 3
    for row in Sample.objects.all():
        assert row.label.encode() in response.content
    assert client.post("/samples/").status_code == 405


@pytest.mark.django_db
def test_seed_and_reset_policy(sandbox_environment: str) -> None:
    if sandbox_environment == "ci":
        Sample.objects.create(code="demo-1", label="Edited CI sample")
        Sample.objects.create(code="probe", label="Keep this")
        with pytest.raises(CommandError, match="local"):
            call_command("seed_local", reset=True)
        assert dict(Sample.objects.values_list("code", "label")) == {
            "demo-1": "Edited CI sample",
            "probe": "Keep this",
        }
        return

    # In local, reseeding preserves edits and reset restores only sample rows.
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


def test_untrusted_host_is_rejected(client: Client) -> None:
    response = client.get("/", HTTP_HOST="not-local.invalid")
    assert response.status_code == 400
    assert b"Anfrage" in response.content


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("CLUB_ENVIRONMENT", "production"),
        ("CLUB_DB_SOCKET", "remote.invalid"),
        ("PGHOSTADDR", "192.0.2.1"),
        ("PGSERVICE", "external"),
    ],
)
def test_reject_unsafe_settings(name: str, value: str) -> None:
    environment = {"CLUB_ENVIRONMENT": "local", "CLUB_PROJECT": "club-local", name: value}
    with patch.dict(os.environ, environment, clear=True), pytest.raises(ImproperlyConfigured):
        runpy.run_path("config/settings.py")
