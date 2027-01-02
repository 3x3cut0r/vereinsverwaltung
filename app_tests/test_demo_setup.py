import re
from collections.abc import Iterator
from datetime import timedelta
from secrets import token_urlsafe
from unittest.mock import patch
from uuid import UUID

import pytest
from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import Client, override_settings
from django.utils import timezone

from config.club.models import Affiliation, ClubProfile, Department, Member, Membership, SetupDraft
from sandbox.demo_package import reference_package

pytestmark = pytest.mark.django_db

SETUP = "/setup/"
DEMO_REVIEW = {"action": "review", "demo_version": "1"}
PACKAGE = reference_package("1")
PASSWORD_FIELD = rb"\bname\s*=\s*['\"](password[12])['\"]"
BANNER = b"Demo-Daten"
EXISTING_PROFILE = {"name": "Musikverein Morgenklang", "short_name": "MVM"}


@pytest.fixture(autouse=True)
def isolated_demo_setup() -> Iterator[None]:
    environment = settings.ENVIRONMENT
    assert environment in {"local", "ci"}
    assert connection.settings_dict["NAME"] == f"test_club_{environment}"
    ClubProfile.objects.update_or_create(
        pk=1, defaults={"name": "", "short_name": "", "fresh_marker": True}
    )
    yield
    assert not mail.outbox


def review_demo(client: Client, **extra: str) -> str:
    response = client.post(SETUP, DEMO_REVIEW | extra)
    assert response.status_code == 200
    assert PACKAGE.name.encode() in response.content
    assert not re.search(PASSWORD_FIELD, response.content)
    setup_id = client.session["setup_id"]
    assert isinstance(setup_id, str)
    assert UUID(setup_id).version == 4
    assert not SetupDraft.objects.get(pk=setup_id).approved
    return setup_id


def approve_demo(setup_id: str) -> None:
    call_command("approve_setup", setup_id, "--demo-version", "1")


def completion(setup_id: str) -> dict[str, str]:
    password = token_urlsafe(24)
    return {
        "action": "complete",
        "setup_id": setup_id,
        "confirm": "on",
        "password1": password,
        "password2": password,
    }


def assert_no_demo_rows() -> None:
    assert not Department.objects.exists()
    assert not Member.objects.exists()


def assert_fresh_unchanged() -> None:
    profile = ClubProfile.objects.get()
    assert (profile.name, profile.short_name, profile.fresh_marker) == ("", "", True)
    assert not profile.logo_png
    assert not User.objects.exists()
    assert_no_demo_rows()


def assert_package_records() -> None:
    assert set(Department.objects.values_list("name", "released_to_board")) == {
        (department.name, department.released_to_board) for department in PACKAGE.departments
    }
    assert set(
        Department.objects.get(name="Volleyball").heads.values_list("username", flat=True)
    ) == {"department@example.invalid"}

    members = {member.number: member for member in Member.objects.select_related("person")}
    assert set(members) == {sample.number for sample in PACKAGE.members}
    for sample in PACKAGE.members:
        member = members[sample.number]
        assert (member.person.first_name, member.person.last_name) == (
            sample.first_name,
            sample.last_name,
        )
        periods = list(Membership.objects.filter(member=member).order_by("start"))
        assert [(period.start, period.notice, period.end) for period in periods] == [
            (period.start, period.notice, period.end) for period in sample.periods
        ]
        for period, expected in zip(periods, sample.periods, strict=True):
            assert set(
                Affiliation.objects.filter(membership=period).values_list(
                    "department__name", "start", "end", "end_at_club_exit"
                )
            ) == {
                (
                    affiliation.department,
                    affiliation.start,
                    affiliation.end,
                    affiliation.end_at_club_exit,
                )
                for affiliation in expected.affiliations
            }


def test_demo_setup_imports_package_and_preserves_banner_after_rename(client: Client) -> None:
    assert b'name="demo_version"' in client.get(SETUP).content
    assert BANNER not in client.get("/").content
    setup_id = review_demo(client)
    assert_fresh_unchanged()
    approve_demo(setup_id)
    assert_fresh_unchanged()

    response = client.get(SETUP)
    assert response.status_code == 200
    assert set(re.findall(PASSWORD_FIELD, response.content)) == {b"password1", b"password2"}
    data = completion(setup_id)
    assert client.post(SETUP, data).status_code == 302

    profile = ClubProfile.objects.get()
    assert (profile.name, profile.short_name, profile.fresh_marker) == (
        PACKAGE.name,
        PACKAGE.short_name,
        False,
    )
    assert profile.registration_domain == ""
    assert bytes(profile.logo_png).startswith(b"\x89PNG\r\n\x1a\n")
    assert_package_records()

    accounts = {user.username: user for user in User.objects.all()}
    assert len(accounts) == 8
    assert set(accounts) == {account.email for account in PACKAGE.accounts}
    for account in PACKAGE.accounts:
        user = accounts[account.email]
        assert user.email == account.email
        assert not user.is_staff and not user.is_superuser
        assert set(user.groups.values_list("name", flat=True)) == {account.role}
        if account.role == "administrator":
            assert user.is_active and user.check_password(data["password1"])
        else:
            assert not user.has_usable_password()

    anonymous = Client()
    assert BANNER not in anonymous.get("/").content
    ClubProfile.objects.filter(pk=profile.pk).update(**EXISTING_PROFILE)
    login = anonymous.get("/")
    assert login.status_code == 200
    assert BANNER not in login.content
    assert EXISTING_PROFILE["name"].encode() in login.content
    response = anonymous.post(
        "/", {"username": "administrator@example.invalid", "password": data["password1"]}
    )
    assert response.status_code == 302
    overview = anonymous.get("/overview/")
    assert overview.status_code == 200
    assert BANNER not in overview.content
    assert overview.content.count(b"Nur Testdaten") == 1
    assert EXISTING_PROFILE["short_name"].encode() in overview.content


def test_demo_setup_rejects_blank_password_and_expiry_during_hashing(client: Client) -> None:
    setup_id = review_demo(client)
    approve_demo(setup_id)
    data = completion(setup_id)
    blank = dict(data, password1=" " * 24, password2=" " * 24)
    assert client.post(SETUP, blank).status_code == 200
    assert_fresh_unchanged()
    with patch("sandbox.demo_operations.now", return_value=timezone.now() + timedelta(hours=1)):
        assert client.post(SETUP, data).status_code != 302
    assert_fresh_unchanged()


def test_demo_setup_requires_explicit_approval_and_original_session(client: Client) -> None:
    setup_id = review_demo(client)
    data = completion(setup_id)
    assert 400 <= client.post(SETUP, data).status_code < 500
    with pytest.raises(CommandError):
        call_command("approve_setup", setup_id)
    with pytest.raises(CommandError):
        call_command("approve_setup", setup_id, "--demo-version", "2")
    assert not SetupDraft.objects.get(pk=setup_id).approved

    approve_demo(setup_id)
    assert SetupDraft.objects.get(pk=setup_id).approved
    outsider = Client()
    assert review_demo(outsider) != setup_id
    assert 400 <= outsider.post(SETUP, data).status_code < 500
    assert client.session["setup_id"] == setup_id
    assert SetupDraft.objects.get(pk=setup_id).approved
    assert_fresh_unchanged()


@pytest.mark.parametrize("version", ["2", "01", ["1", "2"]])
def test_demo_setup_rejects_forged_review_version(client: Client, version: str | list[str]) -> None:
    response = client.post(SETUP, DEMO_REVIEW | {"demo_version": version})
    assert response.status_code == 200 or 400 <= response.status_code < 500
    assert "setup_id" not in client.session
    assert not SetupDraft.objects.exists()
    assert_fresh_unchanged()


def test_demo_setup_requires_csrf_for_review_and_completion() -> None:
    client = Client(enforce_csrf_checks=True)
    assert client.get(SETUP).status_code == 200
    assert client.post(SETUP, DEMO_REVIEW).status_code == 403
    assert "setup_id" not in client.session
    assert not SetupDraft.objects.exists()
    csrf = client.cookies[settings.CSRF_COOKIE_NAME].value
    setup_id = review_demo(client, csrfmiddlewaretoken=csrf)
    approve_demo(setup_id)
    assert client.post(SETUP, completion(setup_id)).status_code == 403
    assert_fresh_unchanged()


@pytest.mark.parametrize("approved_first", [False, True], ids=["review", "completion"])
def test_demo_setup_refuses_existing_installation(client: Client, approved_first: bool) -> None:
    data = DEMO_REVIEW
    if approved_first:
        setup_id = review_demo(client)
        approve_demo(setup_id)
        data = completion(setup_id)

    ClubProfile.objects.filter(pk=1).update(**EXISTING_PROFILE, fresh_marker=False)
    admin = User.objects.create_user(username="existing-admin@example.invalid")
    admin.groups.add(Group.objects.get_or_create(name="administrator")[0])
    if not approved_first:
        client.force_login(admin)
    assert 400 <= client.post(SETUP, data).status_code < 500
    if not approved_first:
        assert "setup_id" not in client.session
        assert not SetupDraft.objects.exists()
    assert list(User.objects.all()) == [admin]
    profile = ClubProfile.objects.get()
    assert (profile.name, profile.short_name, profile.fresh_marker) == (
        *EXISTING_PROFILE.values(),
        False,
    )
    assert_no_demo_rows()


def test_demo_setup_refuses_upgrade_for_existing_admin(client: Client) -> None:
    ClubProfile.objects.all().delete()
    admin = User.objects.create_user(username="existing-admin@example.invalid")
    admin.groups.add(Group.objects.get_or_create(name="administrator")[0])
    client.force_login(admin)

    response = client.post(SETUP, DEMO_REVIEW)
    assert response.status_code == 200 or 400 <= response.status_code < 500
    assert "setup_id" not in client.session
    assert not SetupDraft.objects.exists()
    assert not ClubProfile.objects.exists()
    assert list(User.objects.all()) == [admin]
    assert_no_demo_rows()


@pytest.mark.parametrize("approved_first", [False, True], ids=["review", "completion"])
def test_demo_setup_refuses_prod(client: Client, approved_first: bool) -> None:
    data = DEMO_REVIEW
    if approved_first:
        setup_id = review_demo(client)
        approve_demo(setup_id)
        data = completion(setup_id)

    with override_settings(ENVIRONMENT="prod"):
        response = client.post(SETUP, data, secure=True)
    assert response.status_code == 200 or 400 <= response.status_code < 500
    if not approved_first:
        assert "setup_id" not in client.session
        assert not SetupDraft.objects.exists()
    assert_fresh_unchanged()
