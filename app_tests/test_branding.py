"""GC04: render neutral or configured club branding in the shared layout."""

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.utils.html import escape

from config.club.models import ClubProfile
from sandbox.demo_package import reference_package

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("fresh_marker", [False, True], ids=["missing", "fresh"])
def test_unconfigured_login_uses_neutral_branding(client: Client, fresh_marker: bool) -> None:
    ClubProfile.objects.all().delete()
    if fresh_marker:
        ClubProfile.objects.create(fresh_marker=True)

    response = client.get("/")

    assert response.status_code == 200
    assert b"<h1>Vereinsverwaltung</h1>" in response.content
    assert b"Anmelden" in response.content
    assert b"<title>Vereinsverwaltung</title>" in response.content
    assert reference_package("1").short_name.encode() not in response.content


@pytest.mark.parametrize("configured", [False, True], ids=["missing", "configured"])
def test_authenticated_layout_uses_club_branding(client: Client, configured: bool) -> None:
    name, short_name = "Sportverein Morgenwiese", "SVM"
    ClubProfile.objects.all().delete()
    if configured:
        ClubProfile.objects.create(name=name, short_name=short_name)
    client.force_login(User.objects.create_user(username="branding-test"))

    response = client.get("/overview/")

    assert response.status_code == 200
    title = response.content.split(b"<title>", 1)[1].split(b"</title>", 1)[0]
    sidebar = response.content.split(b"<aside>", 1)[1].split(b"</aside>", 1)[0]
    assert b"Meine Rollen" in sidebar
    assert b"Abmelden" in sidebar
    if configured:
        assert name.encode() in title
        assert short_name.encode() in sidebar
    else:
        assert b"Vereinsverwaltung" in sidebar
    assert reference_package("1").short_name.encode() not in response.content


def test_configured_login_escapes_full_and_short_names(client: Client) -> None:
    name = 'Sportverein & "Wiese" <em>Nord</em>'
    short_name = "SV <strong>Nord</strong>"
    ClubProfile.objects.update_or_create(
        pk=1, defaults={"name": name, "short_name": short_name, "fresh_marker": False}
    )

    response = client.get("/")

    assert response.status_code == 200
    title = response.content.split(b"<title>", 1)[1].split(b"</title>", 1)[0]
    sidebar = response.content.split(b"<aside>", 1)[1].split(b"</aside>", 1)[0]
    assert escape(name).encode() in title
    assert escape(short_name).encode() in sidebar
    assert name.encode() not in response.content
    assert short_name.encode() not in response.content
    assert reference_package("1").short_name.encode() not in response.content
