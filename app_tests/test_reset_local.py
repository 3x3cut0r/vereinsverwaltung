from io import StringIO
from typing import Any
from unittest.mock import Mock, patch

import pytest
from django.contrib.auth.models import Group, User
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder
from django.db.models.signals import post_migrate
from django.test import Client
from django.utils import timezone

from config.club.models import (
    ClubProfile,
    Department,
    InstallationState,
    NoteField,
    SetupDraft,
    installation_state,
)
from sandbox.models import Sample

COMMAND = "sandbox.management.commands.reset_local"
LOCAL_SETTINGS = {
    "ENGINE": "django.db.backends.postgresql",
    "NAME": "club_local",
    "USER": "club_local",
    "HOST": "/var/run/postgresql",
    "PORT": "5432",
    "OPTIONS": {},
}


@pytest.fixture
def local_target(settings: Any) -> Any:
    settings.ENVIRONMENT = "local"
    settings.PROJECT = "club-local"
    with patch(f"{COMMAND}.connection") as db:
        db.settings_dict = LOCAL_SETTINGS.copy()
        yield db


@pytest.mark.parametrize("setting,value", [("ENVIRONMENT", "dev"), ("PROJECT", "club-other")])
def test_reset_rejects_nonlocal_environment(
    local_target: Mock, settings: Any, setting: str, value: str
) -> None:
    setattr(settings, setting, value)
    with patch("builtins.input") as confirm, pytest.raises(CommandError, match="nur lokal"):
        call_command("reset_local")
    confirm.assert_not_called()
    local_target.cursor.assert_not_called()


@pytest.mark.parametrize(
    "key,value",
    [
        ("NAME", "test_club_local"),
        ("USER", "postgres"),
        ("ENGINE", "django.db.backends.sqlite3"),
        ("HOST", "127.0.0.1"),
        ("HOST", "/tmp/other-postgres"),
        ("PORT", "5444"),
        ("OPTIONS", {"hostaddr": "192.0.2.1"}),
    ],
)
def test_reset_rejects_unsafe_connection_settings(local_target: Mock, key: str, value: Any) -> None:
    local_target.settings_dict[key] = value
    with patch("builtins.input") as confirm, pytest.raises(CommandError, match="nur lokal"):
        call_command("reset_local")
    confirm.assert_not_called()
    local_target.cursor.assert_not_called()


@pytest.mark.parametrize(
    "answer", ["", "yes", "club_prod", "club_local ", EOFError, KeyboardInterrupt]
)
def test_reset_requires_exact_confirmation(local_target: Mock, answer: Any) -> None:
    with patch("builtins.input") as confirm, pytest.raises(CommandError, match="abgebrochen"):
        if isinstance(answer, str):
            confirm.return_value = answer
        else:
            confirm.side_effect = answer
        call_command("reset_local", stdout=StringIO())
    local_target.cursor.assert_not_called()


@pytest.mark.parametrize(
    "identity",
    [
        ("wrong_database", "club_local", None),
        ("club_local", "wrong_role", None),
        ("club_local", "club_local", "127.0.0.1"),
        None,
    ],
)
def test_reset_checks_live_database_before_flush(local_target: Mock, identity: Any) -> None:
    local_target.cursor.return_value.__enter__.return_value.fetchone.return_value = identity
    with (
        patch("builtins.input", return_value="club_local"),
        patch(f"{COMMAND}.transaction.atomic"),
        patch(f"{COMMAND}.call_command") as flush,
        pytest.raises(CommandError, match="verbindet"),
    ):
        call_command("reset_local", stdout=StringIO())
    local_target.cursor.assert_called_once()
    flush.assert_not_called()


@pytest.fixture
def populated_test_database(transactional_db: None) -> None:
    assert connection.settings_dict["NAME"].startswith("test_")
    ClubProfile.objects.update_or_create(
        pk=1, defaults={"fresh_marker": False, "name": "Synthetic Club", "short_name": "Test"}
    )
    User.objects.create_user(username="test-user").groups.add(
        Group.objects.create(name="test-role")
    )
    Session.objects.create(session_key="test-session", expire_date=timezone.now())
    Department.objects.create(name="Test department")
    NoteField.objects.create(label="Custom field", restricted=False)
    SetupDraft.objects.create(name="Test draft")
    Sample.objects.create(code="reset-test", label="Test sample")


def test_reset_flushes_data_and_restores_fresh_setup(populated_test_database: None) -> None:
    migrations = MigrationRecorder(connection).applied_migrations().keys()
    assert migrations
    with (
        patch(f"{COMMAND}._validate_configuration"),
        patch(f"{COMMAND}._validate_connection"),
        patch("builtins.input", return_value="club_local"),
    ):
        call_command("reset_local", stdout=StringIO())

    assert not any(
        model.objects.exists() for model in (User, Group, Session, Department, SetupDraft, Sample)
    )
    assert MigrationRecorder(connection).applied_migrations().keys() == migrations
    assert installation_state() == InstallationState.FRESH
    assert set(NoteField.objects.values_list("label", "restricted")) == {
        ("Allgemeine Notiz", False),
        ("Beitrags-Notiz", True),
        ("zwischenzeitlich ausgetreten", False),
    }
    assert Client().get("/setup/").status_code == 200


def test_reset_rolls_back_flush_if_initialization_fails(populated_test_database: None) -> None:
    failure = Mock(side_effect=RuntimeError("initialization failed"))
    post_migrate.connect(failure)
    try:
        with (
            patch(f"{COMMAND}._validate_configuration"),
            patch(f"{COMMAND}._validate_connection"),
            patch("builtins.input", return_value="club_local"),
            pytest.raises(RuntimeError, match="initialization failed"),
        ):
            call_command("reset_local", stdout=StringIO())
    finally:
        post_migrate.disconnect(failure)

    assert User.objects.filter(username="test-user").exists()
    assert NoteField.objects.filter(label="Custom field").exists()
    assert installation_state() == InstallationState.CONFIGURED
