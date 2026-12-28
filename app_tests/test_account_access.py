"""Access to the account and roster entry points."""

import pytest
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import Client, override_settings

from config.club.models import ClubProfile, Department, InstallationState, installation_state

pytestmark = pytest.mark.django_db


@pytest.mark.django_db(transaction=True)
def test_upgrade_preserves_existing_accounts(client: Client) -> None:
    from config.club.models import AccountRevision, RosterPerson

    call_command("migrate", "club", "zero", interactive=False, verbosity=0)
    try:
        legacy = User.objects.create_user(username="previous-admin")
        legacy.groups.add(Group.objects.create(name="administrator"))
    finally:
        call_command("migrate", interactive=False, verbosity=0)
    assert User.objects.get(pk=legacy.pk).groups.get().name == "administrator"
    assert not Department.objects.exists() and not RosterPerson.objects.exists()
    client.force_login(legacy)
    path = f"/accounts/{legacy.pk}/"
    version = client.get(path).context["form"].initial["version"]
    assert not AccountRevision.objects.exists()
    response = client.post(
        path, {"version": version, "roles": ["administrator"], "is_active": "on"}
    )
    assert response.status_code == 302
    assert AccountRevision.objects.get(account=legacy).revision == 1


@pytest.mark.parametrize("environment", ["dev", "prod"])
@pytest.mark.parametrize("opt_in", [False, True], ids=["default-off", "domain-configured"])
def test_registration_entry_point(client: Client, environment: str, opt_in: bool) -> None:
    if opt_in:
        ClubProfile.objects.update_or_create(
            pk=1,
            defaults={
                "fresh_marker": False,
                "name": "Synthetic Club",
                "short_name": "SC",
                "registration_domain": "music.example",
                "registration_revision": 0,
            },
        )
        assert installation_state() == InstallationState.CONFIGURED
    else:
        Department.objects.create(name="Synthetic department")
        assert installation_state() == InstallationState.EXISTING
    signup_open = opt_in and environment != "prod"
    with override_settings(ENVIRONMENT=environment):
        response = client.get("/")
        assert response.status_code == 200
        assert b'href="/setup/"' not in response.content
        assert (b'href="/register/"' in response.content) == signup_open
        assert client.get("/register/").status_code == (200 if signup_open else 404)
    for path in ("/accounts/", "/rosters/"):
        assert client.get(path).status_code == 302


@pytest.mark.parametrize("environment", ["dev", "prod"])
def test_fresh_login_links_to_setup(client: Client, environment: str) -> None:
    ClubProfile.objects.update_or_create(
        pk=1,
        defaults={
            "fresh_marker": True,
            "name": "",
            "short_name": "",
            "logo_png": b"",
            "registration_domain": "",
            "registration_revision": 0,
        },
    )
    assert installation_state() == InstallationState.FRESH
    with override_settings(ENVIRONMENT=environment):
        response = client.get("/")
        assert response.status_code == 200
        assert b'href="/setup/"' in response.content
        assert b'href="/register/"' not in response.content
        assert client.get("/setup/").status_code == 200


def test_account_navigation_follows_role_revocation(client: Client) -> None:
    user = User.objects.create_user(username="test-operator")
    user.groups.add(Group.objects.create(name="administrator"))
    client.force_login(user)
    for path in ("/accounts/", "/rosters/"):
        assert client.get(path).status_code == 200
        assert f'href="{path}"'.encode() in client.get("/overview/").content
    user.groups.clear()
    for path in ("/accounts/", "/rosters/"):
        assert client.get(path).status_code == 403
        assert f'href="{path}"'.encode() not in client.get("/overview/").content
