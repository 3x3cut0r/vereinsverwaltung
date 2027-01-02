"""Access and navigation on isolated synthetic data."""

import secrets
from unittest.mock import patch

import pytest
from django.conf import settings
from django.contrib.auth.models import AnonymousUser, Group, User
from django.contrib.sessions.models import Session
from django.test import Client

from sandbox.models import Sample

pytestmark = pytest.mark.django_db


def test_guest_sees_only_sign_in(client: Client) -> None:
    Sample.objects.create(code="private", label="Private sample")
    response = client.get("/")
    assert response.status_code == 200
    assert b"Private sample" not in response.content
    assert b"Anmelden" in response.content
    for path in ("/overview/", "/roles/administrator/", "/samples/"):
        response = client.get(path)
        assert response.status_code == 302
        assert response["Location"] == f"/?next={path}"
        assert b"Private sample" not in response.content


@pytest.fixture
def account() -> User:
    return User.objects.create_user(username="test-account")


def test_login_logout_and_csrf(account: User) -> None:
    client = Client(enforce_csrf_checks=True)
    password = secrets.token_urlsafe()
    account.set_password(password)
    account.save()
    credentials = {"username": account.username, "password": password}
    client.get("/")
    rejected = client.post("/", credentials)
    assert rejected.status_code == 403
    assert b"Formular" in rejected.content
    assert not Session.objects.exists()
    token = client.cookies[settings.CSRF_COOKIE_NAME].value
    response = client.post(
        "/", credentials | {"csrfmiddlewaretoken": token, "next": "//outside.invalid/"}
    )
    assert response.status_code == 302 and response["Location"] == "/overview/"
    session = client.cookies[settings.SESSION_COOKIE_NAME]
    assert session["httponly"]
    assert client.get("/logout/").status_code == 405
    assert client.post("/logout/").status_code == 403
    assert client.post("/logout/", {"csrfmiddlewaretoken": token}).status_code == 403
    assert client.get("/overview/").status_code == 200
    response = client.post(
        "/logout/", {"csrfmiddlewaretoken": client.cookies[settings.CSRF_COOKIE_NAME].value}
    )
    assert response.status_code == 302 and response["Location"] == "/"
    assert not Session.objects.filter(session_key=session.value).exists()
    assert client.get("/overview/").status_code == 302


def test_login_failure_is_generic(client: Client, account: User) -> None:
    password = secrets.token_urlsafe()
    account.set_password(password)
    account.is_active = False
    account.save()
    for name in (account.username, "unknown"):
        response = client.post("/", {"username": name, "password": password})
        assert response.status_code == 200
        assert b'role="alert"' in response.content
        assert b"Anmeldung fehlgeschlagen" in response.content
        assert password.encode() not in response.content
        assert client.get("/overview/").status_code == 302


@pytest.mark.parametrize(
    ("name", "actions"),
    [
        ("administrator", {"manage_accounts", "view_samples"}),
        ("membership", {"view_members", "edit_members", "view_birthdays", "export_birthdays"}),
        ("treasurer", {"view_fees"}),
        ("board", {"view_released_lists"}),
        ("department", {"view_assigned_roster"}),
        ("preview", {"preview_fees"}),
        ("importer", {"upload_import"}),
        ("exporter", {"export"}),
        ("unknown", set()),
    ],
)
def test_role_boundaries(client: Client, account: User, name: str, actions: set[str]) -> None:
    from config.access import roles_for

    account.groups.add(Group.objects.create(name=name))
    client.force_login(account)
    roles = roles_for(account)
    assert {action for role in roles.values() for action in role.actions} == actions
    assert client.get(f"/roles/{name}/").status_code == (200 if actions else 404)
    overview = client.get("/overview/")
    assert "no-store" in overview["Cache-Control"]
    assert (b'href="/reports/birthdays/"' in overview.content) == ("view_birthdays" in actions)
    allowed = "view_samples" in actions
    assert (b'href="/samples/"' in overview.content) == allowed
    Sample.objects.create(code="private", label="Private sample")
    response = client.get("/samples/")
    assert response.status_code == (200 if allowed else 403)
    assert (b"Private sample" in response.content) == allowed
    assert client.post("/samples/").status_code == 405
    assert Sample.objects.get().label == "Private sample"


def test_scoped_navigation_and_revocation(client: Client, account: User) -> None:
    client.force_login(account)
    assert b"Keine Rolle zugewiesen" in client.get("/overview/").content
    assert client.get("/samples/").status_code == 403
    account.groups.add(
        Group.objects.create(name="administrator"), Group.objects.create(name="board")
    )
    response = client.get("/overview/?q=Admin")
    assert b"/roles/administrator/?q=Admin" in response.content
    assert b"Vorstand" not in response.content
    assert b"/overview/?q=Admin" in client.get("/roles/administrator/?q=Admin").content
    assert b"Keine Treffer" in client.get("/overview/?q=absent").content
    assert b"<script>" not in client.get("/overview/", {"q": "<script>"}).content
    account.groups.remove(Group.objects.get(name="administrator"))
    assert client.get("/samples/").status_code == 403
    assert client.get("/roles/administrator/").status_code == 404
    assert b"Vorstand" in client.get("/overview/").content
    account.is_active = False
    account.save()
    assert client.get("/overview/").status_code == 302


def test_unavailable_users_have_no_roles(account: User) -> None:
    from config.access import roles_for

    assert not roles_for(AnonymousUser())
    account.groups.add(Group.objects.create(name="administrator"))
    account.is_active = False
    assert not roles_for(account)


def test_safe_error_pages(client: Client, account: User) -> None:
    bad_request = client.get("/", HTTP_HOST="not-local.invalid")
    assert b"Anfrage" in bad_request.content and b"DEV" in bad_request.content
    client.force_login(account)
    assert b"Kein Zugriff" in client.get("/samples/").content
    missing = client.get("/roles/private-detail/")
    assert b"Nicht gefunden" in missing.content and b"private-detail" not in missing.content
    client.raise_request_exception = False
    with patch("config.views.roles_for", side_effect=RuntimeError("private-detail")):
        failure = client.get("/overview/")
    assert failure.status_code == 500 and b"Serverfehler" in failure.content
    assert b"private-detail" not in failure.content and b"DEV" in failure.content
