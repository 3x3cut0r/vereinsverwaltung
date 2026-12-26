"""Mailbox proof must precede account creation and must never grant roles."""

import secrets
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth.models import User
from django.core import mail
from django.db import IntegrityError
from django.test import Client, override_settings
from django.utils import timezone

pytestmark = pytest.mark.django_db
ADDRESS = "signup-example@tsv-aschach.de"
START = "/register/"
CONFIRM = "/register/confirm/"


def request_code(client: Client, email: str = ADDRESS) -> str:
    response = client.post(START, {"email": email, "roles": "administrator"})
    assert response.status_code == 302 and response["Location"] == CONFIRM
    message = mail.outbox[-1]
    assert message.to == [email.lower()]
    code = message.body.splitlines()[-1]
    assert code and code.encode() not in client.get(CONFIRM).content
    return code


def confirmation(code: str) -> dict[str, str]:
    password = secrets.token_urlsafe()
    return {"code": code, "new_password1": password, "new_password2": password}


@pytest.mark.parametrize(
    "address",
    [
        "x@example.invalid",
        "x@sub.tsv-aschach.de",
        "x@tsv-aschach.de.invalid",
        "x@not-tsv-aschach.de",
        "x@tsv-aschach.de.",
        "x@@tsv-aschach.de",
        "x@tsv-aschach.de\nBcc: other@example.invalid",
    ],
)
def test_registration_rejects_non_club_addresses(client: Client, address: str) -> None:
    response = client.post(START, {"email": address})
    assert response.status_code == 200 and b"errorlist" in response.content
    assert not mail.outbox and not User.objects.exists()


def test_mailbox_proof_precedes_signup(client: Client) -> None:
    code = request_code(client, ADDRESS.upper())
    assert not User.objects.exists()
    payload = confirmation(code) | {
        "roles": "administrator",
        "email": "other@example.invalid",
        "is_staff": "on",
    }
    assert Client().post(CONFIRM, payload).status_code == 302
    assert client.post(CONFIRM, payload | {"code": "wrong"}).status_code == 200
    assert client.post(CONFIRM, payload | {"new_password2": "wrong"}).status_code == 200
    assert not User.objects.exists()
    response = client.post(CONFIRM, payload)
    assert response.status_code == 302 and response["Location"] == "/"
    user = User.objects.get()
    assert user.username == user.email == ADDRESS
    assert not user.groups.exists() and not user.is_staff and not user.is_superuser
    assert client.post(CONFIRM, payload).status_code == 302
    assert User.objects.count() == 1
    assert client.login(username=ADDRESS, password=payload["new_password1"])
    assert client.get("/rosters/").status_code == 403
    assert client.get("/accounts/").status_code == 403


def test_new_address_and_expiry_require_new_proof(client: Client) -> None:
    old = request_code(client)
    new = request_code(client, "another-example@tsv-aschach.de")
    assert client.post(CONFIRM, confirmation(old)).status_code == 200
    with patch("config.club.registration.now", return_value=timezone.now() + timedelta(hours=1)):
        assert client.post(CONFIRM, confirmation(new)).status_code == 302
    assert client.get(CONFIRM).status_code == 302
    assert not User.objects.exists()


def test_registration_preserves_existing_account(client: Client) -> None:
    code = request_code(client)
    existing = User.objects.create_user(username="prior", email=ADDRESS.upper())
    assert client.post(CONFIRM, confirmation(code)).status_code == 200
    assert client.post(START, {"email": ADDRESS}).status_code == 302
    assert len(mail.outbox) == 1
    assert User.objects.get().password == existing.password


def test_registration_requires_csrf() -> None:
    client = Client(enforce_csrf_checks=True)
    assert client.post(START, {"email": ADDRESS}).status_code == 403
    assert client.post(CONFIRM, confirmation("invalid")).status_code == 403
    assert not mail.outbox and not User.objects.exists()


@override_settings(ENVIRONMENT="prod")
def test_no_production_registration_without_delivery(client: Client) -> None:
    assert b'href="/register/"' not in client.get("/").content
    assert client.post(START, {"email": ADDRESS}).status_code == 404
    assert client.get(CONFIRM).status_code == 404
    assert not mail.outbox


@pytest.mark.parametrize("error", [None, OSError("delivery unavailable")])
def test_failed_delivery_invalidates_previous_code(client: Client, error: OSError | None) -> None:
    prior = request_code(client)
    with patch("config.club.registration.send_mail", return_value=0, side_effect=error):
        response = client.post(START, {"email": "new-example@tsv-aschach.de"})
    assert response.status_code == 200 and b"errorlist" in response.content
    assert client.post(CONFIRM, confirmation(prior)).status_code == 302
    assert not User.objects.exists()


def test_confirmation_limits_failed_attempts(client: Client) -> None:
    code = request_code(client)
    for _ in range(5):
        client.post(CONFIRM, confirmation("invalid"))
    assert client.post(CONFIRM, confirmation(code)).status_code == 302
    assert not User.objects.exists()


def test_duplicate_registration_race_does_not_replace_account(client: Client) -> None:
    code = request_code(client)
    existing = User.objects.create_user(username=ADDRESS)
    with patch("config.club.registration.in_use", side_effect=[False, True]):
        assert client.post(CONFIRM, confirmation(code)).status_code == 200
    assert User.objects.get().password == existing.password


def test_registration_does_not_swallow_unrelated_database_errors(client: Client) -> None:
    code = request_code(client)
    with patch("config.club.registration.ConfirmationForm.save", side_effect=IntegrityError):
        with pytest.raises(IntegrityError):
            client.post(CONFIRM, confirmation(code))
