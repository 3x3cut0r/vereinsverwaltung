import re
from datetime import timedelta
from secrets import token_urlsafe
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.db.models import QuerySet
from django.test import Client
from django.utils import timezone

from config.club.models import (
    ClubProfile,
    Department,
    Member,
    NoteField,
    Person,
    RosterPerson,
    SetupDraft,
)

pytestmark = pytest.mark.django_db

SETUP = "/setup/"
PROFILE = {"name": "Musikverein Morgenklang", "short_name": "MVM"}
EMAIL = "first-admin@example.invalid"
REVIEW = {"action": "review", **PROFILE, "email": EMAIL}
PASSWORD_FIELD = rb"\bname\s*=\s*['\"](password[12])['\"]"


@pytest.fixture
def fresh() -> None:
    ClubProfile.objects.update_or_create(
        pk=1, defaults={"name": "", "short_name": "", "fresh_marker": True}
    )
    assert_fresh_unchanged()


def assert_fresh_unchanged() -> None:
    profile = ClubProfile.objects.get()
    assert (profile.name, profile.short_name, profile.fresh_marker) == ("", "", True)
    assert not User.objects.exists()


def assert_configured() -> None:
    profile = ClubProfile.objects.get()
    assert (profile.name, profile.short_name, profile.fresh_marker) == (*PROFILE.values(), False)


def review(client: Client, data: dict[str, str]) -> str:
    response = client.post(SETUP, data)
    assert response.status_code == 200
    assert PROFILE["name"].encode() in response.content
    assert not re.search(PASSWORD_FIELD, response.content)
    setup_id = client.session["setup_id"]
    assert isinstance(setup_id, str)
    assert UUID(setup_id).version == 4
    return setup_id


def completion(setup_id: str) -> dict[str, str]:
    return {"action": "complete", "setup_id": setup_id, "confirm": "on"}


def credentials(setup_id: str) -> dict[str, str]:
    password = token_urlsafe(24)
    return completion(setup_id) | {"password1": password, "password2": password}


def test_fresh_setup_requires_operator_approval_and_creates_one_app_admin(fresh: None) -> None:
    client = Client(enforce_csrf_checks=True)
    response = client.get(SETUP)
    assert response.status_code == 200
    assert not re.search(PASSWORD_FIELD, response.content)
    assert client.post(SETUP, REVIEW).status_code == 403
    csrf = {"csrfmiddlewaretoken": client.cookies[settings.CSRF_COOKIE_NAME].value}

    setup_id = review(client, REVIEW | csrf)
    assert setup_id != review(Client(), REVIEW)
    assert_fresh_unchanged()

    call_command("approve_setup", setup_id)
    response = client.get(SETUP)
    assert response.status_code == 200
    assert set(re.findall(PASSWORD_FIELD, response.content)) == {b"password1", b"password2"}
    data = credentials(setup_id)
    assert client.post(SETUP, data).status_code == 403
    assert_fresh_unchanged()
    assert client.post(SETUP, data | csrf).status_code == 302

    admin = User.objects.get()
    assert admin.email == admin.username == EMAIL
    assert admin.is_active and not admin.is_staff and not admin.is_superuser
    assert admin.groups.filter(name="administrator").exists()
    assert admin.check_password(data["password1"])
    assert_configured()

    assert 400 <= client.post(SETUP, data | csrf).status_code < 500
    assert User.objects.count() == 1
    assert_configured()


def test_music_club_setup_does_not_inherit_reference_data(client: Client, fresh: None) -> None:
    setup_id = review(client, REVIEW)
    call_command("approve_setup", setup_id)
    assert client.post(SETUP, credentials(setup_id)).status_code == 302

    assert_configured()
    profile = ClubProfile.objects.get()
    assert profile.registration_domain == ""
    assert (profile.demo_key, profile.demo_version, profile.demo_inventory) == ("", "", {})
    admin = User.objects.get()
    assert admin.email == admin.username == EMAIL
    assert list(admin.groups.values_list("name", flat=True)) == ["administrator"]
    assert not Department.objects.exists()
    assert not Member.objects.exists()
    assert not Person.objects.exists()
    assert not RosterPerson.objects.exists()
    assert set(NoteField.objects.values_list("label", "restricted")) == {
        ("Allgemeine Notiz", False),
        ("Beitrags-Notiz", True),
        ("zwischenzeitlich ausgetreten", False),
    }


@pytest.mark.parametrize("reason", ["unapproved", "expired", "wrong-session", "wrong-id"])
def test_fresh_completion_requires_current_approval_and_session(
    client: Client, fresh: None, reason: str
) -> None:
    setup_id = review(client, REVIEW)
    if reason != "unapproved":
        call_command("approve_setup", setup_id)
    if reason == "wrong-session":
        client = Client()
        review(client, REVIEW)
    if reason == "wrong-id":
        setup_id = str(uuid4())
    data = credentials(setup_id)
    if reason == "expired":
        with patch("django.utils.timezone.now", return_value=timezone.now() + timedelta(days=365)):
            response = client.post(SETUP, data)
    else:
        response = client.post(SETUP, data)
    assert 400 <= response.status_code < 500
    assert_fresh_unchanged()


def test_stale_edit_preserves_newer_approved_draft(client: Client, fresh: None) -> None:
    old_id = review(client, REVIEW)
    current_id = review(client, REVIEW)
    call_command("approve_setup", current_id)

    data = credentials(old_id) | {"action": "edit"}
    response = client.post(SETUP, data)

    assert response.status_code == 409
    assert data["password1"].encode() not in response.content
    assert client.session["setup_id"] == current_id
    assert SetupDraft.objects.get(pk=current_id).approved


@pytest.mark.parametrize("reason", ["wrong-session", "missing-id", "duplicate-id", "expired"])
def test_edit_requires_exact_current_session_draft(
    client: Client, fresh: None, reason: str
) -> None:
    setup_id = review(client, REVIEW)
    edit = {"action": "edit"}
    if reason == "wrong-session":
        response = Client().post(SETUP, edit | {"setup_id": setup_id})
    elif reason == "missing-id":
        response = client.post(SETUP, edit)
    elif reason == "duplicate-id":
        response = client.post(SETUP, edit | {"setup_id": [setup_id, setup_id]})
    else:
        SetupDraft.objects.filter(pk=setup_id).update(expires_at=timezone.now())
        response = client.post(SETUP, edit | {"setup_id": setup_id})

    assert response.status_code == 409
    assert client.session["setup_id"] == setup_id
    assert SetupDraft.objects.filter(pk=setup_id).exists()


def test_edit_removes_matching_draft_from_session(client: Client, fresh: None) -> None:
    setup_id = review(client, REVIEW)

    assert client.post(SETUP, {"action": "edit", "setup_id": setup_id}).status_code == 200
    assert "setup_id" not in client.session
    assert not SetupDraft.objects.filter(pk=setup_id).exists()


def test_fresh_draft_capacity_rejects_before_lock_and_allows_replacement(
    client: Client, fresh: None
) -> None:
    SetupDraft.objects.bulk_create([SetupDraft() for _ in range(31)])
    old_id = review(client, REVIEW)
    call_command("approve_setup", old_id)
    outsider = Client()
    data = REVIEW | credentials(old_id) | {"action": "review"}

    with patch.object(ClubProfile.objects, "select_for_update") as lock:
        response = outsider.post(SETUP, data)

    assert response.status_code == 429
    lock.assert_not_called()
    assert settings.SESSION_COOKIE_NAME not in outsider.cookies
    for value in (EMAIL, old_id, data["password1"]):
        assert value.encode() not in response.content
    assert SetupDraft.objects.get(pk=old_id).approved
    assert SetupDraft.objects.count() == 32

    replacement_id = review(client, REVIEW)
    assert replacement_id != old_id
    assert not SetupDraft.objects.filter(pk=old_id).exists()
    assert not SetupDraft.objects.get(pk=replacement_id).approved
    assert SetupDraft.objects.count() == 32


def test_expired_fresh_drafts_free_capacity(client: Client, fresh: None) -> None:
    SetupDraft.objects.bulk_create([SetupDraft() for _ in range(31)])
    expired = SetupDraft.objects.create(expires_at=timezone.now())

    review(client, REVIEW)

    assert not SetupDraft.objects.filter(pk=expired.pk).exists()
    assert SetupDraft.objects.count() == 32


def test_fresh_draft_capacity_is_rechecked_after_profile_lock(client: Client, fresh: None) -> None:
    SetupDraft.objects.bulk_create([SetupDraft() for _ in range(31)])
    select_for_update = ClubProfile.objects.select_for_update

    def lock_with_last_slot_taken() -> QuerySet[ClubProfile]:
        SetupDraft.objects.create()
        return select_for_update()

    with patch.object(
        ClubProfile.objects, "select_for_update", side_effect=lock_with_last_slot_taken
    ):
        response = client.post(SETUP, REVIEW)

    assert response.status_code == 429
    assert settings.SESSION_COOKIE_NAME not in client.cookies
    assert SetupDraft.objects.count() == 32


@pytest.mark.parametrize(
    ("field", "value"), [("name", " "), ("short_name", ""), ("email", "not-an-email")]
)
def test_invalid_review_does_not_start_setup(
    client: Client, fresh: None, field: str, value: str
) -> None:
    response = client.post(SETUP, REVIEW | {field: value})
    assert response.status_code == 200 or 400 <= response.status_code < 500
    assert "setup_id" not in client.session
    assert_fresh_unchanged()


@pytest.mark.parametrize(("field", "value"), [("password2", "different"), ("confirm", "")])
def test_invalid_completion_does_not_create_partial_setup(
    client: Client, fresh: None, field: str, value: str
) -> None:
    setup_id = review(client, REVIEW)
    call_command("approve_setup", setup_id)
    response = client.post(SETUP, credentials(setup_id) | {field: value})
    assert response.status_code == 200 or 400 <= response.status_code < 500
    assert_fresh_unchanged()


@pytest.fixture
def upgrade() -> User:
    ClubProfile.objects.all().delete()
    admin = User.objects.create_user(username="existing-admin@example.invalid")
    admin.groups.add(Group.objects.get_or_create(name="administrator")[0])
    return admin


def test_upgrade_admin_completes_profile_without_password_or_new_account(
    client: Client, upgrade: User
) -> None:
    client.force_login(upgrade)
    setup_id = review(client, {"action": "review", **PROFILE})
    assert not ClubProfile.objects.exists()
    assert client.post(SETUP, completion(setup_id)).status_code == 302
    assert_configured()
    assert list(User.objects.all()) == [upgrade]
    assert User.objects.get(pk=upgrade.pk).password == upgrade.password


@pytest.mark.parametrize("actor", ["anonymous", "staff", "inactive-admin"])
def test_upgrade_review_is_restricted_to_active_app_admins(
    client: Client, upgrade: User, actor: str
) -> None:
    if actor == "staff":
        upgrade.groups.clear()
        upgrade.is_staff = upgrade.is_superuser = True
        upgrade.save(update_fields=["is_staff", "is_superuser"])
        client.force_login(upgrade)
    elif actor == "inactive-admin":
        upgrade.is_active = False
        upgrade.save(update_fields=["is_active"])
        client.force_login(upgrade)

    response = client.post(SETUP, REVIEW)
    assert response.status_code == 302 or 400 <= response.status_code < 500
    assert "setup_id" not in client.session
    assert not ClubProfile.objects.exists()
    assert User.objects.count() == 1


def test_configured_setup_is_not_available(client: Client, upgrade: User) -> None:
    ClubProfile.objects.create(**PROFILE)
    client.force_login(upgrade)
    assert client.get(SETUP).status_code == 404
    assert client.post(SETUP, REVIEW).status_code == 404
