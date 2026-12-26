import re
import secrets
from unittest.mock import patch

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client
from django.urls import reverse

from config.club.models import AccountRevision, Department

pytestmark = pytest.mark.django_db


@pytest.fixture
def administrator(client: Client) -> User:
    user = User.objects.create_user(username="administrator@example.org")
    user.groups.add(Group.objects.create(name="administrator"))
    client.force_login(user)
    return user


def password_data() -> dict[str, str]:
    value = secrets.token_urlsafe(24)
    return {"new_password1": value, "new_password2": value}


def edit_version(client: Client, path: str) -> str:
    response = client.get(path)
    match = re.search(rb'<input type="hidden" name="version" value="([^"]+)"', response.content)
    assert match is not None
    return match[1].decode()


def test_account_routes_deny_direct_access_after_role_loss(
    client: Client, administrator: User
) -> None:
    paths = [
        reverse("accounts"),
        reverse("account_create"),
        reverse("account_edit", args=[administrator.pk]),
        reverse("account_password", args=[administrator.pk]),
    ]
    for path in paths:
        response = client.get(path)
        assert response.status_code == 200
        assert "no-store" in response["Cache-Control"]
    administrator.groups.clear()
    administrator.is_staff = administrator.is_superuser = True
    administrator.save(update_fields=["is_staff", "is_superuser"])
    for path in paths:
        assert client.get(path).status_code == 403
    for path in paths[1:]:
        assert client.post(path, password_data()).status_code == 403


@pytest.mark.parametrize("domain", ["tsv-aschach.de", "example.org"])
def test_create_normalized_password_account_without_privileges(
    client: Client, administrator: User, domain: str
) -> None:
    path = reverse("account_create")
    assert b"<h1>Konto anlegen</h1>" in client.get(path).content
    data = password_data()
    response = client.post(
        path,
        data
        | {
            "email": f"  New.Account@{domain.upper()}  ",
            "username": "forged",
            "roles": ["administrator"],
            "is_staff": "on",
            "is_superuser": "on",
        },
    )
    user = User.objects.get(username=f"new.account@{domain}")
    assert response.status_code == 302
    assert user.email == user.username
    assert user.check_password(data["new_password1"])
    assert user.is_active and not user.is_staff and not user.is_superuser
    assert not user.groups.exists()


def test_create_rejects_duplicate_and_invalid_password(client: Client, administrator: User) -> None:
    path = reverse("account_create")
    User.objects.create_user(username="legacy", email="Taken@Example.org")
    for email, passwords in (
        ("taken@example.org", password_data()),
        ("fresh@example.org", {"new_password1": "short", "new_password2": "short"}),
    ):
        response = client.post(path, passwords | {"email": email})
        assert response.status_code == 200
        assert not User.objects.filter(username=email).exists()


def test_create_handles_username_uniqueness_race(client: Client, administrator: User) -> None:
    email = "taken@example.org"
    User.objects.create_user(username=email, email=email)
    with patch("config.club.accounts.in_use", side_effect=[False, True]):
        response = client.post(reverse("account_create"), password_data() | {"email": email})
    assert response.status_code == 200
    assert "email" in response.context["form"].errors
    assert User.objects.filter(username=email).count() == 1


def test_edit_assigns_roles_and_departments_and_clears_scope_on_role_loss(
    client: Client, administrator: User
) -> None:
    user = User.objects.create_user(username="target@example.org", email="target@example.org")
    unrelated = Group.objects.create(name="unrelated")
    user.groups.add(unrelated)
    departments = [Department.objects.create(name=name) for name in ("Turnen", "Fußball")]
    path = reverse("account_edit", args=[user.pk])
    data = {
        "roles": ["department", "board"],
        "departments": [department.pk for department in departments],
        "is_active": "on",
        "email": "forged@example.org",
        "username": "forged",
        "is_staff": "on",
        "is_superuser": "on",
    }
    assert client.post(path, data | {"version": edit_version(client, path)}).status_code == 302
    user.refresh_from_db()
    assert user.username == user.email == "target@example.org"
    assert not user.is_staff and not user.is_superuser
    assert set(user.groups.values_list("name", flat=True)) == {"department", "board", "unrelated"}
    assert all(department.heads.filter(pk=user.pk).exists() for department in departments)

    revoke = {"roles": ["board"], "is_active": "", "version": edit_version(client, path)}
    assert client.post(path, data | revoke).status_code == 302
    user.refresh_from_db()
    assert not user.is_active
    assert set(user.groups.values_list("name", flat=True)) == {"board", "unrelated"}
    assert all(not department.heads.filter(pk=user.pk).exists() for department in departments)


def test_edit_rejects_invalid_assignments_without_writes(
    client: Client, administrator: User
) -> None:
    user = User.objects.create_user(username="target@example.org")
    department = Department.objects.create(name="Turnen")
    path = reverse("account_edit", args=[user.pk])
    version = edit_version(client, path)
    for roles, departments, field in (
        (["unrecognized"], [], "roles"),
        (["department"], [department.pk + 1], "departments"),
        (["board"], [department.pk], "departments"),
    ):
        response = client.post(
            path, {"roles": roles, "departments": departments, "version": version}
        )
        assert response.status_code == 200
        assert field in response.context["form"].errors
        user.refresh_from_db()
        assert user.is_active and not user.groups.exists() and not department.heads.exists()


@pytest.mark.parametrize("data", [{"is_active": "on"}, {"roles": ["administrator"]}])
def test_edit_prevents_self_lockout(
    client: Client, administrator: User, data: dict[str, str | list[str]]
) -> None:
    path = reverse("account_edit", args=[administrator.pk])
    response = client.post(path, data | {"version": edit_version(client, path)})
    assert response.status_code == 200
    assert response.context["form"].errors
    administrator.refresh_from_db()
    assert administrator.is_active and administrator.groups.filter(name="administrator").exists()


@pytest.mark.parametrize("changed", ["roles", "departments", "is_active"])
def test_stale_edit_cannot_restore_revoked_access(
    client: Client, administrator: User, changed: str
) -> None:
    target = User.objects.create_user(username="target@example.org")
    roles = [Group.objects.create(name=name) for name in ("board", "department")]
    target.groups.add(*roles)
    department = Department.objects.create(name="Turnen")
    department.heads.add(target)
    path = reverse("account_edit", args=[target.pk])
    second_client = Client()
    second_client.force_login(administrator)
    original: dict[str, str | list[str] | list[int]] = {
        "roles": ["board", "department"],
        "departments": [department.pk],
        "is_active": "on",
    }
    revoked = original.copy()
    changes: dict[str, str | list[str] | list[int]] = {
        "roles": ["department"],
        "departments": [],
        "is_active": "",
    }
    revoked[changed] = changes[changed]
    stale = original | {"version": edit_version(client, path)}
    response = second_client.post(path, revoked | {"version": edit_version(second_client, path)})
    assert response.status_code == 302

    response = client.post(path, stale)
    assert response.status_code == 409
    assert b"Konto neu laden" in response.content
    target.refresh_from_db()
    assert sorted(target.groups.values_list("name", flat=True)) == revoked["roles"]
    assert department.heads.filter(pk=target.pk).exists() == bool(revoked["departments"])
    assert target.is_active == bool(revoked["is_active"])


def test_stale_edit_is_rejected_after_deactivation_and_reactivation(
    client: Client, administrator: User
) -> None:
    target = User.objects.create_user(username="target@example.org")
    path = reverse("account_edit", args=[target.pk])
    stale_version = edit_version(client, path)
    assert not AccountRevision.objects.filter(account=target).exists()
    assert client.post(path, {"version": stale_version}).status_code == 302
    active = {"is_active": "on"}
    assert client.post(path, active | {"version": edit_version(client, path)}).status_code == 302

    response = client.post(path, active | {"version": stale_version, "roles": ["board"]})
    assert response.status_code == 409
    assert not target.groups.exists()


def test_stale_edit_is_rejected_after_out_of_band_role_removal(
    client: Client, administrator: User
) -> None:
    target = User.objects.create_user(username="target@example.org")
    board = Group.objects.create(name="board")
    target.groups.add(board)
    path = reverse("account_edit", args=[target.pk])
    version = edit_version(client, path)
    target.groups.remove(board)

    response = client.post(path, {"version": version, "roles": ["board"], "is_active": "on"})
    assert response.status_code == 409
    assert not target.groups.exists()


def test_edit_requires_version_and_password_reset_does_not_change_it(
    client: Client, administrator: User
) -> None:
    target = User.objects.create_user(username="target@example.org")
    path = reverse("account_edit", args=[target.pk])
    roles = {"roles": ["board"], "is_active": "on"}
    assert client.post(path, roles).status_code == 409
    assert not target.groups.exists()
    version = edit_version(client, path)
    response = client.post(reverse("account_password", args=[target.pk]), password_data())
    assert response.status_code == 302
    assert edit_version(client, path) == version
    assert client.post(path, roles | {"version": version}).status_code == 302


def test_deactivation_invalidates_session_even_if_reactivated(
    client: Client, administrator: User
) -> None:
    old_password = password_data()["new_password1"]
    target = User.objects.create_user(username="target@example.org", password=old_password)
    old_session = Client()
    assert old_session.login(username=target.username, password=old_password)
    path = reverse("account_edit", args=[target.pk])
    assert b"beendet alle Sitzungen" in client.get(path).content
    assert client.post(path, {"version": edit_version(client, path)}).status_code == 302
    response = client.post(path, {"version": edit_version(client, path), "is_active": "on"})
    assert response.status_code == 302

    target.refresh_from_db()
    assert target.is_active and not target.has_usable_password()
    assert old_session.get(reverse("overview")).status_code == 302
    assert not old_session.login(username=target.username, password=old_password)
    assert b"setze ein neues Passwort" in client.get(path).content

    passwords = password_data()
    assert client.post(reverse("account_password", args=[target.pk]), passwords).status_code == 302
    assert old_session.login(username=target.username, password=passwords["new_password1"])


@pytest.mark.parametrize("flag", ["is_staff", "is_superuser"])
def test_privileged_django_accounts_cannot_be_modified(
    client: Client, administrator: User, flag: str
) -> None:
    target = User.objects.create_user(
        username="protected@example.org",
        is_staff=flag == "is_staff",
        is_superuser=flag == "is_superuser",
    )
    for route in ("account_edit", "account_password"):
        path = reverse(route, args=[target.pk])
        assert client.get(path).status_code == 403
        assert client.post(path, password_data()).status_code == 403
    target.refresh_from_db()
    assert target.is_active and not target.has_usable_password()


def test_password_reset_validates_and_preserves_own_session(
    client: Client, administrator: User
) -> None:
    path = reverse("account_password", args=[administrator.pk])
    data = password_data()
    response = client.post(path, data | {"new_password2": secrets.token_urlsafe(24)})
    assert response.status_code == 200
    assert data["new_password1"].encode() not in response.content
    administrator.refresh_from_db()
    assert not administrator.has_usable_password()
    assert client.post(path, data).status_code == 302
    administrator.refresh_from_db()
    assert administrator.check_password(data["new_password1"])
    assert client.get(reverse("accounts")).status_code == 200


def test_account_mutations_require_csrf(administrator: User) -> None:
    client = Client(enforce_csrf_checks=True)
    client.force_login(administrator)
    for path in (
        reverse("account_create"),
        reverse("account_edit", args=[administrator.pk]),
        reverse("account_password", args=[administrator.pk]),
    ):
        assert b'name="csrfmiddlewaretoken"' in client.get(path).content
        assert client.post(path, password_data()).status_code == 403
