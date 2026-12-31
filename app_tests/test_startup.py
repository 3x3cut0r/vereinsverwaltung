"""Exercise environment-specific startup on the isolated pytest database."""

from collections.abc import Iterator
from contextlib import contextmanager
from secrets import token_urlsafe
from unittest.mock import patch

import pytest
from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import Client, override_settings

from config.club.models import ClubProfile, Department, Member, SetupDraft
from sandbox.demo_package import reference_package

pytestmark = pytest.mark.django_db

SETUP = "/setup/"
DEMO_REVIEW = {"action": "review", "demo_version": "1"}
DEMO_CHOICE = b'name="demo_version"'
PASSWORD_READER = "sandbox.management.commands.import_demo.read_password"
RESET_ARGS = ("--confirm", "club_local")
PACKAGE = reference_package("1")
REMOTE_SECURITY = {
    "DEBUG": False,
    "SECURE_SSL_REDIRECT": True,
    "CSRF_COOKIE_SECURE": True,
    "SESSION_COOKIE_SECURE": True,
}
UNPROTECTED_DEV = [
    pytest.param({"SECURE_SSL_REDIRECT": False}, id="no-https-redirect"),
    pytest.param({"CSRF_COOKIE_SECURE": False}, id="insecure-csrf-cookie"),
    pytest.param({"SESSION_COOKIE_SECURE": False}, id="insecure-session-cookie"),
    pytest.param({"DEBUG": True}, id="debug"),
    pytest.param({"DEV_REVISION": ""}, id="missing-revision"),
    pytest.param({"DEV_REVISION": "main"}, id="invalid-revision"),
]


@pytest.fixture(autouse=True)
def fresh_test_db(db: None) -> Iterator[None]:
    assert settings.ENVIRONMENT in {"ci", "local"}
    assert connection.settings_dict["NAME"] == f"test_club_{settings.ENVIRONMENT}"
    assert connection.in_atomic_block
    ClubProfile.objects.update_or_create(
        pk=1, defaults={"name": "", "short_name": "", "fresh_marker": True}
    )
    yield
    assert not mail.outbox


@pytest.fixture
def protected_dev(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # Only the name check is simulated; the open transaction stays on the pytest database.
    monkeypatch.setitem(connection.settings_dict, "NAME", "test_exampleclub_dev")
    with override_settings(
        ENVIRONMENT="dev",
        PROJECT_PREFIX="exampleclub",
        PROJECT="exampleclub-dev",
        DB_PREFIX="exampleclub",
        DEV_REVISION="a1b2c3d4" * 5,
        **REMOTE_SECURITY,
    ):
        yield


def assert_fresh_unchanged() -> None:
    profile = ClubProfile.objects.get()
    assert (profile.name, profile.short_name, profile.fresh_marker) == ("", "", True)
    assert not profile.demo_key
    assert not Group.objects.exists()
    assert not User.objects.exists()
    assert not Department.objects.exists()
    assert not Member.objects.exists()


def completion(setup_id: str) -> dict[str, str]:
    password = token_urlsafe(24)
    return {
        "action": "complete",
        "setup_id": setup_id,
        "confirm": "on",
        "password1": password,
        "password2": password,
    }


def assert_import_refused_before_prompt() -> None:
    with (
        patch(PASSWORD_READER, side_effect=AssertionError("Unexpected password prompt")),
        pytest.raises(CommandError),
    ):
        call_command("import_demo", "1")


def test_fresh_local_offers_normal_setup_and_demo_review(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(connection.settings_dict, "NAME", "test_club_local")
    with override_settings(ENVIRONMENT="local", PROJECT="club-local", DB_PREFIX="club"):
        response = client.get(SETUP)
        assert response.status_code == 200
        assert b'name="name"' in response.content
        assert DEMO_CHOICE in response.content
        assert not SetupDraft.objects.exists()
        assert_fresh_unchanged()

        review = client.post(SETUP, DEMO_REVIEW)
        assert review.status_code == 200
        assert PACKAGE.name.encode() in review.content
        assert b'name="password1"' not in review.content
        assert not SetupDraft.objects.get(pk=client.session["setup_id"]).approved
        assert_fresh_unchanged()


@pytest.mark.usefixtures("protected_dev")
def test_protected_dev_wizard_requires_approval_and_https(client: Client) -> None:
    assert DEMO_CHOICE in client.get(SETUP, secure=True).content
    review = client.post(SETUP, DEMO_REVIEW, secure=True)
    assert review.status_code == 200
    assert PACKAGE.name.encode() in review.content
    assert b'name="password1"' not in review.content
    for name in (settings.CSRF_COOKIE_NAME, settings.SESSION_COOKIE_NAME):
        assert review.cookies[name]["secure"]

    setup_id = client.session["setup_id"]
    data = completion(setup_id)
    assert not SetupDraft.objects.get(pk=setup_id).approved
    assert 400 <= client.post(SETUP, data, secure=True).status_code < 500
    assert_fresh_unchanged()

    call_command("approve_setup", setup_id, "--demo-version", "1")
    assert client.post(SETUP, data).status_code == 301
    assert_fresh_unchanged()

    assert client.post(SETUP, data, secure=True).status_code == 302
    assert ClubProfile.objects.get().demo_key == PACKAGE.key


@pytest.mark.usefixtures("protected_dev")
def test_protected_dev_command_imports_but_cannot_reset() -> None:
    password = token_urlsafe(24)
    with patch(PASSWORD_READER, side_effect=[password, password]) as prompt:
        call_command("import_demo", "1")
    assert prompt.call_count == 2
    profile = ClubProfile.objects.get()
    assert profile.demo_key == PACKAGE.key
    profile.name = "Synthetic operator edit"
    profile.save(update_fields=["name"])

    with patch("builtins.input") as reset_prompt, pytest.raises(CommandError):
        call_command("reset_demo", *RESET_ARGS)
    reset_prompt.assert_not_called()
    assert ClubProfile.objects.get().name == "Synthetic operator edit"


@pytest.mark.usefixtures("protected_dev")
@pytest.mark.parametrize("unsafe", UNPROTECTED_DEV)
def test_unprotected_dev_command_import_is_refused(unsafe: dict[str, bool | str]) -> None:
    with override_settings(**unsafe):
        assert_import_refused_before_prompt()
    assert_fresh_unchanged()


@pytest.mark.usefixtures("protected_dev")
@pytest.mark.parametrize("unsafe", UNPROTECTED_DEV)
def test_unprotected_dev_cannot_complete_approved_demo(
    client: Client, unsafe: dict[str, bool | str]
) -> None:
    assert client.post(SETUP, DEMO_REVIEW, secure=True).status_code == 200
    setup_id = client.session["setup_id"]
    call_command("approve_setup", setup_id, "--demo-version", "1")

    with override_settings(**unsafe):
        response = client.post(SETUP, completion(setup_id), secure=True)
        assert response.status_code == 200 or 400 <= response.status_code < 500
    assert_fresh_unchanged()


@contextmanager
def blocked_target(environment: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    prefix = "club" if environment == "ci" else "exampleclub"
    project = "club-ci-12-34" if environment == "ci" else "exampleclub-prod"
    # A non-test CI name is only a guard input, never a database connection target.
    with (
        monkeypatch.context() as simulated,
        override_settings(
            ENVIRONMENT=environment,
            DB_PREFIX=prefix,
            PROJECT_PREFIX=prefix,
            PROJECT=project,
            DEV_REVISION="",
            **REMOTE_SECURITY,
        ),
    ):
        simulated.setitem(connection.settings_dict, "NAME", f"{prefix}_{environment}")
        yield


@pytest.mark.parametrize("environment", ["ci", "prod", "unknown"])
def test_blocked_target_has_no_demo_choice_or_forged_review_or_reset(
    client: Client, environment: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with blocked_target(environment, monkeypatch):
        page = client.get(SETUP, secure=True)
        assert page.status_code == 200
        assert DEMO_CHOICE not in page.content

        for data in (DEMO_REVIEW, {"action": "reset", "confirm": "club_local"}):
            response = client.post(SETUP, data, secure=True)
            assert response.status_code == 200 or 400 <= response.status_code < 500
            assert "setup_id" not in client.session
            assert not SetupDraft.objects.exists()
            assert_fresh_unchanged()


@pytest.mark.usefixtures("protected_dev")
@pytest.mark.parametrize("environment", ["ci", "prod", "unknown"])
def test_blocked_target_cannot_complete_previously_approved_demo(
    client: Client, environment: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert client.post(SETUP, DEMO_REVIEW, secure=True).status_code == 200
    setup_id = client.session["setup_id"]
    call_command("approve_setup", setup_id, "--demo-version", "1")

    with blocked_target(environment, monkeypatch):
        response = client.post(SETUP, completion(setup_id), secure=True)
        assert response.status_code == 200 or 400 <= response.status_code < 500
    assert_fresh_unchanged()


@pytest.mark.parametrize("environment", ["ci", "prod", "unknown"])
def test_blocked_target_refuses_demo_commands_before_prompt(
    environment: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with blocked_target(environment, monkeypatch), patch("builtins.input") as prompt:
        assert_import_refused_before_prompt()
        with pytest.raises(CommandError, match="lokale Demo-Datenbank"):
            call_command("reset_demo", *RESET_ARGS)
    prompt.assert_not_called()
    assert_fresh_unchanged()
