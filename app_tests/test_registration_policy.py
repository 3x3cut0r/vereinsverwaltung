"""G09 / GC05: signup is an explicit, revocable club policy outside production."""

from __future__ import annotations

import re
from collections.abc import Iterator
from secrets import token_urlsafe
from typing import TYPE_CHECKING

import pytest
from django.contrib.auth.models import Group, User
from django.core.mail import EmailMessage
from django.test import Client, override_settings

from config.club.models import ClubProfile

if TYPE_CHECKING:
    from django.test.client import _MonkeyPatchedWSGIResponse

pytestmark = pytest.mark.django_db

PROFILE = "/club/profile/"
START = "/register/"
CONFIRM = "/register/confirm/"
SIGNUP_LINK = rb'<a\b[^>]*\bhref=["\']/register/["\']'
DOMAIN = "morgenwiese.example"
ADDRESS = f"signup@{DOMAIN}"


@pytest.fixture(autouse=True)
def nonproduction() -> Iterator[None]:
    with override_settings(
        ENVIRONMENT="dev", EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"
    ):
        yield


@pytest.fixture
def profile() -> ClubProfile:
    profile, _ = ClubProfile.objects.update_or_create(
        pk=1,
        defaults={"fresh_marker": False, "name": "Sportverein Morgenwiese", "short_name": "SVM"},
    )
    return profile


@pytest.fixture
def admin_browser(profile: ClubProfile) -> Client:
    user = User.objects.create_user(username="policy-admin", is_active=True)
    group, _ = Group.objects.get_or_create(name="administrator")
    user.groups.add(group)
    browser = Client()
    browser.force_login(user)
    return browser


def post_domain(browser: Client, profile: ClubProfile, domain: str) -> _MonkeyPatchedWSGIResponse:
    page = browser.get(PROFILE)
    assert page.status_code == 200
    form = page.context["form"]
    version = form["version"].value()
    assert version
    return browser.post(
        PROFILE,
        {
            "version": version,
            "name": profile.name,
            "short_name": profile.short_name,
            "registration_domain": domain,
        },
    )


def save_domain(browser: Client, profile: ClubProfile, domain: str) -> None:
    assert post_domain(browser, profile, domain).status_code == 302
    profile.refresh_from_db()
    assert profile.registration_domain == domain.lower()


def confirmation(code: str) -> dict[str, str]:
    password = token_urlsafe()
    return {"code": code, "new_password1": password, "new_password2": password}


def assert_signup_closed(browser: Client) -> None:
    login = browser.get("/")
    assert login.status_code == 200
    assert not re.search(SIGNUP_LINK, login.content)
    assert browser.get(START).status_code == 404
    assert browser.post(START, {"email": ADDRESS}).status_code == 404
    assert browser.get(CONFIRM).status_code == 404
    assert browser.post(CONFIRM, confirmation("invalid")).status_code == 404


def request_code(
    browser: Client, outbox: list[EmailMessage], address: str = ADDRESS
) -> EmailMessage:
    before = len(outbox)
    response = browser.post(START, {"email": address})
    assert response.status_code == 302
    assert response["Location"] == CONFIRM
    assert len(outbox) == before + 1
    message = outbox[-1]
    assert message.to == [address.lower()]
    return message


def test_registration_policy_model_defaults() -> None:
    profile = ClubProfile()
    assert profile.registration_domain == ""
    assert profile.registration_revision == 0


@pytest.mark.usefixtures("profile")
def test_signup_is_hidden_and_direct_routes_are_closed_by_default(
    client: Client, mailoutbox: list[EmailMessage]
) -> None:
    assert_signup_closed(client)
    assert not mailoutbox


def test_admin_opts_in_with_domain_alone_and_mail_uses_club_name(
    admin_browser: Client, profile: ClubProfile, client: Client, mailoutbox: list[EmailMessage]
) -> None:
    page = admin_browser.get(PROFILE)
    assert page.status_code == 200
    form = page.context["form"]
    assert {"version", "name", "short_name", "registration_domain"} <= form.fields.keys()
    assert not form["registration_domain"].value()

    save_domain(admin_browser, profile, "MorgenWiese.ExAmPlE")

    assert re.search(SIGNUP_LINK, client.get("/").content)
    assert client.get(START).status_code == 200
    for domain in (f"sub.{DOMAIN}", f"{DOMAIN}.invalid", f"other-{DOMAIN}"):
        response = client.post(START, {"email": f"signup@{domain}"})
        assert response.status_code == 200
        assert response.context["form"].has_error("email")
    assert not mailoutbox

    message = request_code(client, mailoutbox, f"signup@{DOMAIN.upper()}")
    assert profile.name in message.subject
    assert profile.name in message.body


@pytest.mark.parametrize(
    ("domain", "unicode_domain"),
    [("XN--BCHER-KVA.Example", "bücher.example"), ("Morgenwiese.XN--P1AI", "morgenwiese.рф")],
)
def test_admin_can_enable_signup_with_ascii_idna_labels(
    admin_browser: Client,
    profile: ClubProfile,
    client: Client,
    mailoutbox: list[EmailMessage],
    domain: str,
    unicode_domain: str,
) -> None:
    save_domain(admin_browser, profile, domain)

    assert re.search(SIGNUP_LINK, client.get("/").content)
    response = client.post(START, {"email": f"signup@{unicode_domain}"})
    assert response.status_code == 200
    assert response.context["form"].has_error("email")
    assert not mailoutbox

    request_code(client, mailoutbox, f"signup@{domain}")


def test_admin_can_enable_signup_with_148_character_domain(
    admin_browser: Client, profile: ClubProfile, client: Client, mailoutbox: list[EmailMessage]
) -> None:
    domain = f"{'a' * 63}.{'b' * 63}.{'c' * 12}.example"
    save_domain(admin_browser, profile, domain)

    request_code(client, mailoutbox, f"a@{domain}")


@pytest.mark.parametrize(
    "invalid_domain",
    [
        "*.morgenwiese.example",
        "@morgenwiese.example",
        "https://morgenwiese.example",
        "morgenwiese.example.",
        "morgenwiese..example",
        "-morgenwiese.example",
        "morgen_wiese.example",
        "mörgenwiese.example",
        "morgenwiese.рф",
        "192.0.2.1",
        "2001:db8::1",
        "[2001:db8::1]",
        "xn--a.example",
        "morgenwiese.xn--a",
        "morgenwiese.xn--",
        f"{'a' * 64}.example",
        f"{'a' * 63}.{'b' * 63}.{'c' * 13}.example",
    ],
)
def test_admin_rejects_invalid_domains_without_changing_policy(
    admin_browser: Client, profile: ClubProfile, invalid_domain: str
) -> None:
    save_domain(admin_browser, profile, DOMAIN)
    revision = profile.registration_revision

    response = post_domain(admin_browser, profile, invalid_domain)

    assert response.status_code == 200
    assert response.context is not None
    assert response.context["form"].has_error("registration_domain")
    profile.refresh_from_db()
    assert profile.registration_domain == DOMAIN
    assert profile.registration_revision == revision


def test_prod_admin_cannot_enable_signup(
    admin_browser: Client, profile: ClubProfile, client: Client, mailoutbox: list[EmailMessage]
) -> None:
    with override_settings(ENVIRONMENT="prod"):
        post_domain(admin_browser, profile, DOMAIN)
        profile.refresh_from_db()
        assert profile.registration_domain == ""
        assert profile.registration_revision == 0
        assert_signup_closed(client)
    assert not mailoutbox


def test_clearing_domain_disables_signup_and_reenabling_does_not_restore_old_code(
    admin_browser: Client, profile: ClubProfile, client: Client, mailoutbox: list[EmailMessage]
) -> None:
    save_domain(admin_browser, profile, DOMAIN)
    issued_revision = profile.registration_revision
    old_code = request_code(client, mailoutbox).body.split()[-1]

    save_domain(admin_browser, profile, "")
    disabled_revision = profile.registration_revision
    assert disabled_revision > issued_revision
    assert_signup_closed(Client())
    assert len(mailoutbox) == 1

    save_domain(admin_browser, profile, DOMAIN)
    assert profile.registration_revision > disabled_revision
    assert client.get(START).status_code == 200
    rejected = client.post(CONFIRM, confirmation(old_code))
    assert rejected.status_code == 302
    assert rejected["Location"] == START
    assert not User.objects.filter(email=ADDRESS).exists()

    new_code = request_code(client, mailoutbox).body.split()[-1]
    assert client.post(CONFIRM, confirmation(new_code))["Location"] == "/"
    user = User.objects.get(email=ADDRESS)
    assert not user.groups.exists()
