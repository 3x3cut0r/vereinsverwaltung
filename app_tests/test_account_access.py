"""Access to the account and roster entry points."""

import pytest
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import Client

pytestmark = pytest.mark.django_db


@pytest.mark.django_db(transaction=True)
def test_upgrade_preserves_existing_accounts(client: Client) -> None:
    from config.club.models import AccountRevision, Department, RosterPerson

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


def test_registration_entry_point(client: Client) -> None:
    assert b'href="/register/"' in client.get("/").content
    assert client.get("/register/").status_code == 200
    for path in ("/accounts/", "/rosters/"):
        assert client.get(path).status_code == 302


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
