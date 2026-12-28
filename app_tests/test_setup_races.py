from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from secrets import token_urlsafe
from threading import Barrier
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, connections
from django.test import Client
from django.utils import timezone

from config.club.models import ClubProfile, SetupDraft

pytestmark = pytest.mark.django_db

SETUP = "/setup/"
PROFILES = (
    {"name": "Morgenklang", "short_name": "MKM"},
    {"name": "Abendklang", "short_name": "AKM"},
)
EMAILS = ("morning-admin@example.invalid", "evening-admin@example.invalid")


@pytest.fixture
def fresh_marker() -> None:
    ClubProfile.objects.update_or_create(
        pk=1, defaults={"name": "", "short_name": "", "fresh_marker": True}
    )
    assert_fresh_unchanged()


@pytest.fixture
def no_profile() -> None:
    ClubProfile.objects.all().delete()


def assert_fresh_unchanged() -> None:
    profile = ClubProfile.objects.get(pk=1)
    assert (profile.name, profile.short_name, profile.fresh_marker) == ("", "", True)
    assert not User.objects.exists()


def assert_configured(expected: dict[str, str]) -> None:
    profile = ClubProfile.objects.get()
    assert (profile.name, profile.short_name, profile.fresh_marker) == (
        expected["name"],
        expected["short_name"],
        False,
    )


def review(client: Client, fields: dict[str, str]) -> str:
    response = client.post(SETUP, {"action": "review", **fields})
    assert response.status_code == 200
    assert fields["name"].encode() in response.content
    setup_id = client.session["setup_id"]
    assert isinstance(setup_id, str)
    assert UUID(setup_id).version == 4
    return setup_id


def completion(setup_id: str) -> dict[str, str]:
    return {"action": "complete", "setup_id": setup_id, "confirm": "on"}


def credentials(setup_id: str) -> dict[str, str]:
    password = token_urlsafe(24)
    return completion(setup_id) | {"password1": password, "password2": password}


def create_admin(email: str) -> User:
    admin = User.objects.create_user(username=email, email=email, password=token_urlsafe(24))
    admin.groups.add(Group.objects.get_or_create(name="administrator")[0])
    return admin


def race_completions(
    first: tuple[Client, dict[str, str]],
    second: tuple[Client, dict[str, str]],
    *,
    lock_table: str,
) -> int:
    assert connections["default"].vendor == "postgresql"
    ready = Barrier(2, timeout=10)

    def complete(client: Client, data: dict[str, str]) -> int:
        db = connections["default"]
        synchronized = False

        def wait_before_lock(
            execute: Callable[..., object],
            sql: str,
            params: object,
            many: bool,
            context: dict[str, object],
        ) -> object:
            nonlocal synchronized
            if (
                not synchronized
                and f'FROM "{lock_table}"' in sql
                and (" FOR UPDATE" in sql or " FOR NO KEY UPDATE" in sql)
            ):
                # Both transactions reach the serialization lock before either can acquire it.
                assert db.in_atomic_block
                ready.wait()
                synchronized = True
            return execute(sql, params, many, context)

        try:
            with db.cursor() as cursor:
                cursor.execute("SET statement_timeout = '10s'")
                cursor.execute("SET lock_timeout = '5s'")
            with db.execute_wrapper(wait_before_lock):
                response = client.post(SETUP, data)
            assert synchronized, f"Completion did not reach the lock on {lock_table}"
            return response.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = (executor.submit(complete, *first), executor.submit(complete, *second))
        statuses = [future.result(timeout=20) for future in futures]

    assert statuses.count(302) == 1, statuses
    assert sum(400 <= status < 500 for status in statuses) == 1, statuses
    return statuses.index(302)


@pytest.mark.django_db(transaction=True)
def test_concurrent_approved_fresh_drafts_only_create_the_winning_admin(fresh_marker: None) -> None:
    clients = (Client(), Client())
    drafts = [
        review(client, profile | {"email": email})
        for client, profile, email in zip(clients, PROFILES, EMAILS, strict=True)
    ]
    assert drafts[0] != drafts[1]
    for setup_id in drafts:
        call_command("approve_setup", setup_id)
    assert SetupDraft.objects.filter(pk__in=drafts, approved=True).count() == 2
    assert_fresh_unchanged()

    payloads = [credentials(setup_id) for setup_id in drafts]
    winner = race_completions(
        (clients[0], payloads[0]), (clients[1], payloads[1]), lock_table=ClubProfile._meta.db_table
    )

    assert_configured(PROFILES[winner])
    admin = User.objects.get()
    assert admin.email == admin.username == EMAILS[winner]
    assert admin.is_active and not admin.is_staff and not admin.is_superuser
    assert admin.groups.filter(name="administrator").exists()
    assert admin.check_password(payloads[winner]["password1"])


@pytest.mark.django_db(transaction=True)
def test_concurrent_upgrade_admins_only_save_the_winning_profile(no_profile: None) -> None:
    clients = (Client(), Client())
    admins = [create_admin(email) for email in EMAILS]
    for client, admin in zip(clients, admins, strict=True):
        client.force_login(admin)
    before = list(User.objects.order_by("pk").values())
    drafts = [review(client, profile) for client, profile in zip(clients, PROFILES, strict=True)]
    assert drafts[0] != drafts[1]
    assert not ClubProfile.objects.exists()

    winner = race_completions(
        (clients[0], completion(drafts[0])),
        (clients[1], completion(drafts[1])),
        lock_table=Group._meta.db_table,
    )

    assert_configured(PROFILES[winner])
    assert list(User.objects.order_by("pk").values()) == before
    assert set(User.objects.filter(groups__name="administrator")) == set(admins)


def test_fresh_setup_rolls_back_created_admin_when_profile_save_fails(
    client: Client, fresh_marker: None
) -> None:
    setup_id = review(client, PROFILES[0] | {"email": EMAILS[0]})
    call_command("approve_setup", setup_id)
    admin_existed_at_save = False

    def fail_save(*args: object, **kwargs: object) -> None:
        nonlocal admin_existed_at_save
        admin_existed_at_save = User.objects.filter(username=EMAILS[0]).exists()
        raise IntegrityError("Profile could not be saved")

    with patch.object(ClubProfile, "save", autospec=True, side_effect=fail_save) as save:
        response = client.post(SETUP, credentials(setup_id))

    save.assert_called_once()
    assert response.status_code == 409
    assert_fresh_unchanged()
    assert admin_existed_at_save, "The profile save must fail after the admin has been inserted"


def test_upgrade_completion_rechecks_admin_role(client: Client, no_profile: None) -> None:
    admin = create_admin(EMAILS[0])
    client.force_login(admin)
    setup_id = review(client, PROFILES[0])
    admin.groups.clear()

    response = client.post(SETUP, completion(setup_id))

    assert 400 <= response.status_code < 500
    assert not ClubProfile.objects.exists()
    assert User.objects.get().pk == admin.pk
    assert not admin.groups.exists()


@pytest.mark.parametrize("reason", ["unknown", "expired"])
def test_approve_setup_rejects_wrong_or_expired_draft(
    client: Client, fresh_marker: None, reason: str
) -> None:
    setup_id = review(client, PROFILES[0] | {"email": EMAILS[0]})
    draft = SetupDraft.objects.get(pk=UUID(setup_id))
    assert not draft.approved
    target = str(uuid4())
    if reason == "expired":
        target = setup_id
        draft.expires_at = timezone.now() - timedelta(seconds=1)
        draft.save(update_fields=["expires_at"])

    with pytest.raises(CommandError):
        call_command("approve_setup", target)

    draft.refresh_from_db()
    assert not draft.approved
    assert_fresh_unchanged()


def test_completion_cannot_replace_reviewed_profile_or_email(
    client: Client, fresh_marker: None
) -> None:
    setup_id = review(client, PROFILES[0] | {"email": EMAILS[0]})
    call_command("approve_setup", setup_id)
    payload = credentials(setup_id)

    response = client.post(SETUP, payload | PROFILES[1] | {"email": EMAILS[1]})

    if 400 <= response.status_code < 500:
        assert_fresh_unchanged()
        response = client.post(SETUP, payload)
    assert response.status_code == 302
    assert_configured(PROFILES[0])
    admin = User.objects.get()
    assert admin.username == admin.email == EMAILS[0]
