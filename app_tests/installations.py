"""Exercise both setup paths in a single disposable local web build."""

import re
from secrets import token_urlsafe

from django.conf import settings
from django.contrib.auth.models import User
from django.core import mail
from django.core.management import call_command
from django.db import connection
from django.test import Client

from config.club.models import (
    ClubProfile,
    Department,
    InstallationState,
    Member,
    Membership,
    installation_state,
)
from sandbox.demo_package import reference_package

LOCAL_DB = "club_local"
MUSIC_DB = "test_music_local"
DEMO_DB = "test_club_local"
MUSIC_NAME = "Musikverein Morgenklang"
MUSIC_ADMIN = "music-admin@example.invalid"
PACKAGE = reference_package("1")


def require(condition: object, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def verify_database(expected: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database(), current_user, inet_server_addr() IS NULL")
        require(cursor.fetchone() == (expected, LOCAL_DB, True), "Unexpected database target")


def create_database(name: str) -> None:
    connection.settings_dict["TEST"]["NAME"] = name
    connection.creation.create_test_db(verbosity=0, autoclobber=False, serialize=False)
    verify_database(name)
    require(installation_state() == InstallationState.FRESH, "Expected a fresh installation")


def configure(*, demo: bool) -> Client:
    client = Client(HTTP_HOST="127.0.0.1")
    fields = (
        {"demo_version": PACKAGE.version}
        if demo
        else {"name": MUSIC_NAME, "short_name": "MVM", "email": MUSIC_ADMIN}
    )
    response = client.post("/setup/", {"action": "review", **fields})
    require(response.status_code == 200, "Setup review failed")
    draft = client.session["setup_id"]
    options = ["--demo-version", PACKAGE.version] if demo else []
    call_command("approve_setup", draft, *options)
    password = token_urlsafe(32)
    response = client.post(
        "/setup/",
        {
            "action": "complete",
            "setup_id": draft,
            "confirm": "on",
            "password1": password,
            "password2": password,
        },
    )
    require(response.status_code == 302, "Setup completion failed")
    name = PACKAGE.name if demo else MUSIC_NAME
    login = client.get("/")
    require(login.status_code == 200 and name.encode() in login.content, "Wrong login branding")
    username = "administrator@example.invalid" if demo else MUSIC_ADMIN
    result = client.post("/", {"username": username, "password": password})
    require(result.status_code == 302, "Administrator login failed")
    return client


def check_music(client: Client) -> None:
    verify_database(MUSIC_DB)
    profile = ClubProfile.objects.get()
    require(
        profile.name == MUSIC_NAME
        and not profile.demo_key
        and not profile.registration_domain
        and User.objects.get().username == MUSIC_ADMIN
        and not Department.objects.exists()
        and not Member.objects.exists(),
        "Unexpected reference data in music installation",
    )
    page = client.get("/overview/")
    require(
        page.status_code == 200 and b"MVM" in page.content and b"Demo-Daten" not in page.content,
        "Music club session or branding changed",
    )


def reject_foreign_session(source: Client) -> None:
    # A rejected session clears the requesting client's cookie.
    visitor = Client(HTTP_HOST="127.0.0.1")
    key = settings.SESSION_COOKIE_NAME
    visitor.cookies[key] = source.cookies[key].value
    response = visitor.get("/overview/")
    require(
        response.status_code == 302 and response.headers.get("Location") == "/?next=/overview/",
        "Expected a login redirect for a foreign session",
    )


def check_installations() -> None:
    require(
        settings.ENVIRONMENT == "local"
        and re.fullmatch(r"club-smoke-[0-9]+-[0-9]+", settings.PROJECT)
        and settings.EMAIL_BACKEND == "django.core.mail.backends.locmem.EmailBackend"
        and connection.settings_dict["NAME"] == LOCAL_DB,
        "Two-installation probe requires the disposable local stack",
    )
    verify_database(LOCAL_DB)
    mail.get_connection()
    create_database(MUSIC_DB)
    music = configure(demo=False)
    check_music(music)

    create_database(DEMO_DB)
    demo = configure(demo=True)
    page = demo.get("/overview/")
    require(
        page.status_code == 200
        and b"Demo-Daten" not in page.content
        and page.content.count(b"Nur Testdaten") == 1
        and b'class="club-logo"' in page.content
        and PACKAGE.short_name.encode() in page.content,
        "Expected a branded demo overview",
    )
    require(
        ClubProfile.objects.get().demo_key == PACKAGE.key
        and not User.objects.filter(username=MUSIC_ADMIN).exists()
        and Department.objects.count() == len(PACKAGE.departments)
        and Member.objects.count() == len(PACKAGE.members)
        and Membership.objects.filter(member__number="003").count() == 2,
        "Demo inventory or re-entry history differs",
    )
    reject_foreign_session(music)
    require(demo.get("/overview/").status_code == 200, "Demo session changed")

    # Reconnect without creating or migrating again. The stack owns both databases.
    connection.close()
    connection.settings_dict["NAME"] = MUSIC_DB
    verify_database(MUSIC_DB)
    reject_foreign_session(demo)
    check_music(music)
    require(not mail.outbox, "Setup unexpectedly generated mail")
