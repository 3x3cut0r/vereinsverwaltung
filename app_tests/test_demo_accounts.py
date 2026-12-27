"""Exercise the local-only demo account bootstrap on the isolated test database."""

from collections.abc import Iterator
from secrets import token_urlsafe
from unittest.mock import patch

import pytest
from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import Client, override_settings

from config.access import ROLES
from config.club.models import AccountRevision, Department, RosterPerson

PASSWORD_READER = "sandbox.management.commands.demo_accounts.read_password"


@pytest.fixture
def local_demo_db(db: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    environment = settings.ENVIRONMENT
    assert environment in {"ci", "local"}
    assert connection.settings_dict["NAME"] == f"test_tsv_{environment}"
    assert connection.in_atomic_block
    # Only the name check is simulated; the open transaction stays on the pytest database.
    monkeypatch.setitem(connection.settings_dict, "NAME", "test_tsv_local")
    with override_settings(ENVIRONMENT="local"):
        yield


def demo_state() -> tuple[list[object], ...]:
    return (
        list(User.objects.order_by("pk").values()),
        list(User.objects.order_by("pk", "groups").values_list("pk", "groups")),
        list(Group.objects.order_by("pk").values()),
        list(AccountRevision.objects.order_by("pk").values()),
        list(
            Department.objects.order_by("pk", "heads").values_list(
                "pk", "name", "released_to_board", "heads"
            )
        ),
        list(
            RosterPerson.objects.order_by("pk", "departments").values_list(
                "pk", "display_name", "departments"
            )
        ),
    )


def assert_demo_state_unchanged(before: tuple[list[object], ...]) -> None:
    if demo_state() != before:
        pytest.fail("Demo account, department, or roster data changed")


def assert_password_not_disclosed(password: str, *texts: str) -> None:
    if any(password in text for text in texts):
        pytest.fail("The demo password was disclosed")


@pytest.mark.usefixtures("local_demo_db")
def test_demo_accounts_can_log_in_and_rerun_is_a_noop(
    capsys: pytest.CaptureFixture[str],
) -> None:
    password = token_urlsafe(24)
    with patch(PASSWORD_READER, side_effect=[password, password]) as read_password:
        call_command("demo_accounts")
    output = capsys.readouterr()
    assert_password_not_disclosed(password, output.out, output.err)
    assert read_password.call_count == 2

    assert User.objects.count() == len(ROLES)
    for role in ROLES:
        email = f"{role}@example.invalid"
        user = User.objects.get(username=email, email=email)
        assert list(user.groups.values_list("name", flat=True)) == [role]

        client = Client(enforce_csrf_checks=True)
        assert client.get("/").status_code == 200
        token = client.cookies[settings.CSRF_COOKIE_NAME].value
        response = client.post(
            "/", {"username": email, "password": password, "csrfmiddlewaretoken": token}
        )
        assert response.status_code == 302
        assert response["Location"] == "/overview/"

        overview = client.get("/overview/")
        assert overview.status_code == 200
        for candidate in ROLES:
            role_link = f'href="/roles/{candidate}/"'.encode()
            assert (role_link in overview.content) == (candidate == role)
        assert client.get(f"/roles/{role}/").status_code == 200
        is_administrator = role == "administrator"
        assert (b'href="/accounts/"' in overview.content) == is_administrator
        assert client.get("/accounts/").status_code == (200 if is_administrator else 403)

    head = User.objects.get(username="department@example.invalid")
    assert Department.objects.filter(heads=head, people__isnull=False).exists()
    assert Department.objects.filter(released_to_board=True, people__isnull=False).exists()

    before = demo_state()
    with patch(PASSWORD_READER, side_effect=AssertionError("Unexpected password prompt")) as read:
        call_command("demo_accounts")
    read.assert_not_called()
    assert_demo_state_unchanged(before)


@pytest.mark.usefixtures("local_demo_db")
@pytest.mark.parametrize("field", ["username", "email"])
@pytest.mark.parametrize("uppercase", [False, True], ids=["exact", "casefold"])
def test_demo_accounts_rejects_partial_collisions(field: str, uppercase: bool) -> None:
    address = "administrator@example.invalid"
    existing = {"username": "existing", "email": "existing@example.invalid"}
    existing[field] = address.upper() if uppercase else address
    # Keep the exact email casing rather than normalizing the domain in create_user().
    User.objects.create(**existing)
    before = demo_state()
    password = token_urlsafe(24)

    with patch(PASSWORD_READER, side_effect=[password, password]), pytest.raises(CommandError):
        call_command("demo_accounts")

    assert_demo_state_unchanged(before)


@pytest.mark.usefixtures("local_demo_db")
def test_demo_accounts_rejects_complete_foreign_set_without_demo_department() -> None:
    for role in ROLES:
        email = f"{role}@example.invalid"
        user = User.objects.create_user(username=email, email=email)
        user.groups.add(Group.objects.create(name=role))
    before = demo_state()

    with (
        patch(PASSWORD_READER, side_effect=AssertionError("Unexpected password prompt")) as read,
        pytest.raises(CommandError),
    ):
        call_command("demo_accounts")

    read.assert_not_called()
    assert_demo_state_unchanged(before)


@pytest.mark.usefixtures("local_demo_db")
@pytest.mark.parametrize("blank", [True, False], ids=["blank", "mismatch"])
def test_demo_accounts_rejects_invalid_passwords(blank: bool) -> None:
    password = token_urlsafe(24)
    answers = ["", ""] if blank else [password, password + "!"]
    before = demo_state()

    with patch(PASSWORD_READER, side_effect=answers), pytest.raises(CommandError):
        call_command("demo_accounts")

    assert_demo_state_unchanged(before)


@pytest.mark.usefixtures("local_demo_db")
def test_demo_accounts_rejects_weak_password_and_rolls_back(
    capsys: pytest.CaptureFixture[str],
) -> None:
    password = "qZ4!"
    before = demo_state()

    with (
        patch(PASSWORD_READER, side_effect=[password, password]) as read,
        pytest.raises(CommandError) as error,
    ):
        call_command("demo_accounts")

    output = capsys.readouterr()
    assert_password_not_disclosed(password, output.out, output.err, str(error.value))
    assert read.call_count == 2
    assert_demo_state_unchanged(before)


@pytest.mark.parametrize("environment", ["ci", "dev", "prod"])
def test_demo_accounts_rejects_nonlocal_before_database_access(environment: str) -> None:
    # Without the db fixture, pytest-django fails on any database access.
    with (
        override_settings(ENVIRONMENT=environment),
        patch(PASSWORD_READER, side_effect=AssertionError("Unexpected password prompt")) as read,
        pytest.raises(CommandError),
    ):
        call_command("demo_accounts")
    read.assert_not_called()
