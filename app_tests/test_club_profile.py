"""Exercise the club profile and distinguish fresh installs from upgrades."""

from base64 import b64decode
from datetime import date

import pytest
from django.apps.registry import Apps
from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import Client

from config.club.models import (
    Affiliation,
    ClubProfile,
    Department,
    InstallationState,
    Member,
    Membership,
    Person,
    SetupDraft,
    installation_state,
)

pytestmark = pytest.mark.django_db

OLD_MIGRATION = "0002_members"
PROFILE_MIGRATION = "0003_club_profile"
LOGO_MIGRATION = "0004_logo"
SETUP_DRAFT_MIGRATION = "0005_setup_draft"
REGISTRATION_POLICY_MIGRATION = "0006_registration_policy"
DEMO_PROVENANCE_MIGRATION = "0007_demo_provenance"
MUSIC_CLUB = "Musikverein Morgenklang"
SHORT_NAME = "MVM"
LOGO_PNG = b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNgYGgAAACEAIHJde6SAAAAAElFTkSuQmCC"
)


@pytest.fixture
def isolated_migration_db(db: None) -> None:
    assert settings.ENVIRONMENT in {"local", "ci"}
    assert connection.settings_dict["NAME"] == f"test_club_{settings.ENVIRONMENT}"
    assert connection.vendor == "postgresql"
    # The db fixture rolls back PostgreSQL DDL and data together without a flush.
    assert connection.in_atomic_block


def migrate_to_historical_club_schema(migration: str) -> Apps:
    call_command("migrate", "club", migration, interactive=False, verbosity=0)
    return MigrationExecutor(connection).loader.project_state([("club", migration)]).apps


@pytest.fixture
def previous_club_schema(isolated_migration_db: None) -> Apps:
    return migrate_to_historical_club_schema(OLD_MIGRATION)


def assert_no_club_activity() -> None:
    assert not User.objects.exists()
    assert not Person.objects.exists()
    assert not Member.objects.exists()
    assert not Department.objects.exists()


def test_missing_profile_is_existing_even_without_activity() -> None:
    ClubProfile.objects.all().delete()
    assert_no_club_activity()
    assert installation_state() is InstallationState.EXISTING


def test_fresh_migrate_creates_marker_only_on_first_run(isolated_migration_db: None) -> None:
    with transaction.atomic():
        # The empty schema hides pytest's migrated tables and rolls back with the savepoint.
        with connection.cursor() as cursor:
            cursor.execute("CREATE SCHEMA fresh_club_install")
            cursor.execute("SET LOCAL search_path TO fresh_club_install")

        call_command("migrate", interactive=False, verbosity=0)

        assert_no_club_activity()
        marker = ClubProfile.objects.get()
        assert (marker.pk, marker.name, marker.short_name, marker.fresh_marker) == (1, "", "", True)
        assert (marker.registration_domain, marker.registration_revision) == ("", 0)
        marker.full_clean()
        assert installation_state() is InstallationState.FRESH

        call_command("migrate", interactive=False, verbosity=0)
        assert list(
            ClubProfile.objects.values_list("pk", "name", "short_name", "fresh_marker")
        ) == [
            (1, "", "", True),
        ]
        assert installation_state() is InstallationState.FRESH

        marker.delete()
        call_command("migrate", interactive=False, verbosity=0)
        assert not ClubProfile.objects.exists()
        assert installation_state() is InstallationState.EXISTING
        transaction.set_rollback(True)


@pytest.mark.parametrize("activity", ["user", "person", "member", "department"])
def test_fresh_marker_is_existing_if_there_is_any_activity(activity: str) -> None:
    assert_no_club_activity()
    ClubProfile.objects.update_or_create(
        pk=1, defaults={"name": "", "short_name": "", "fresh_marker": True}
    )
    assert installation_state() is InstallationState.FRESH

    if activity == "user":
        User.objects.create_user(username="existing-account")
    elif activity in {"person", "member"}:
        person = Person.objects.create(first_name="Alex", last_name="Example")
        if activity == "member":
            Member.objects.create(person=person, number="G05-1")
    else:
        Department.objects.create(name="Wind Ensemble")

    assert installation_state() is InstallationState.EXISTING


def test_music_club_profile_is_configured() -> None:
    ClubProfile.objects.all().delete()
    profile = ClubProfile(pk=1, name=MUSIC_CLUB, short_name=SHORT_NAME)
    assert profile.fresh_marker is False
    profile.full_clean()
    profile.save(force_insert=True)

    stored = ClubProfile.objects.get()
    assert (stored.pk, stored.name, stored.short_name, stored.fresh_marker) == (
        1,
        MUSIC_CLUB,
        SHORT_NAME,
        False,
    )
    assert installation_state() is InstallationState.CONFIGURED


@pytest.mark.parametrize(
    ("name", "short_name", "fresh_marker"),
    [
        ("", "", False),
        (MUSIC_CLUB, "", False),
        ("", SHORT_NAME, False),
        (MUSIC_CLUB, " \t", False),
        (" \t", SHORT_NAME, False),
        ("", " \t", False),
        (" \t", "", False),
        (" \t", " \n", False),
        (MUSIC_CLUB, "", True),
        ("", SHORT_NAME, True),
        (MUSIC_CLUB, SHORT_NAME, True),
        ("", " \t", True),
        (" \t", "", True),
        (" \t", " \n", True),
    ],
)
def test_invalid_profile_is_rejected_by_model_and_database(
    name: str, short_name: str, fresh_marker: bool
) -> None:
    ClubProfile.objects.all().delete()
    profile = ClubProfile(pk=1, name=name, short_name=short_name, fresh_marker=fresh_marker)
    with pytest.raises(ValidationError):
        profile.full_clean()

    with pytest.raises(IntegrityError), transaction.atomic():
        ClubProfile.objects.bulk_create(
            [ClubProfile(pk=1, name=name, short_name=short_name, fresh_marker=fresh_marker)]
        )


def test_fresh_marker_rejects_nonblank_registration_domain() -> None:
    ClubProfile.objects.all().delete()
    marker = ClubProfile(fresh_marker=True, registration_domain="example.invalid")
    with pytest.raises(ValidationError):
        marker.full_clean()

    with pytest.raises(IntegrityError), transaction.atomic():
        ClubProfile.objects.bulk_create([marker])


@pytest.mark.parametrize("duplicate_pk", [1, 2])
def test_database_rejects_second_profile(duplicate_pk: int) -> None:
    ClubProfile.objects.update_or_create(
        pk=1, defaults={"name": MUSIC_CLUB, "short_name": SHORT_NAME, "fresh_marker": False}
    )

    with pytest.raises(IntegrityError), transaction.atomic():
        ClubProfile.objects.bulk_create(
            [ClubProfile(pk=duplicate_pk, name="Another Club", short_name="AC")]
        )

    assert list(ClubProfile.objects.values_list("pk", "name", "short_name")) == [
        (1, MUSIC_CLUB, SHORT_NAME),
    ]


def test_empty_upgrade_is_existing(previous_club_schema: Apps) -> None:
    assert not User.objects.exists()
    for model in ("Person", "Member", "Department"):
        assert not previous_club_schema.get_model("club", model)._default_manager.exists()

    profile_schema = migrate_to_historical_club_schema(PROFILE_MIGRATION)
    assert not profile_schema.get_model("club", "ClubProfile")._default_manager.exists()

    call_command("migrate", "club", interactive=False, verbosity=0)

    assert_no_club_activity()
    assert not ClubProfile.objects.exists()
    assert installation_state() is InstallationState.EXISTING


def test_populated_upgrade_preserves_account_and_club_records(previous_club_schema: Apps) -> None:
    user = User.objects.create_user(username="upgrade-account", email="upgrade@example.invalid")
    person = previous_club_schema.get_model("club", "Person")._default_manager.create(
        first_name="Alex", last_name="Example"
    )
    member = previous_club_schema.get_model("club", "Member")._default_manager.create(
        number="G05-42", person_id=person.pk
    )
    department = previous_club_schema.get_model("club", "Department")._default_manager.create(
        name="Wind Ensemble"
    )
    joined = date(2024, 1, 1)
    membership = previous_club_schema.get_model("club", "Membership")._default_manager.create(
        member_id=member.pk, start=joined
    )
    affiliation = previous_club_schema.get_model("club", "Affiliation")._default_manager.create(
        membership_id=membership.pk, department_id=department.pk, start=joined
    )

    profile_schema = migrate_to_historical_club_schema(PROFILE_MIGRATION)
    assert not profile_schema.get_model("club", "ClubProfile")._default_manager.exists()

    call_command("migrate", "club", interactive=False, verbosity=0)

    assert list(User.objects.values_list("pk", "username", "email")) == [
        (user.pk, "upgrade-account", "upgrade@example.invalid"),
    ]
    assert list(Person.objects.values_list("pk", "first_name", "last_name")) == [
        (person.pk, "Alex", "Example"),
    ]
    assert list(Member.objects.values_list("pk", "number", "person_id")) == [
        (member.pk, "G05-42", person.pk),
    ]
    assert list(Department.objects.values_list("pk", "name")) == [(department.pk, "Wind Ensemble")]
    assert list(Membership.objects.values_list("pk", "member_id", "start")) == [
        (membership.pk, member.pk, joined),
    ]
    assert list(
        Affiliation.objects.values_list("pk", "membership_id", "department_id", "start")
    ) == [
        (affiliation.pk, membership.pk, department.pk, joined),
    ]
    assert not ClubProfile.objects.exists()
    assert installation_state() is InstallationState.EXISTING


def test_reversing_logo_migration_preserves_profile_names(isolated_migration_db: None) -> None:
    logo_schema = migrate_to_historical_club_schema(LOGO_MIGRATION)
    profiles = logo_schema.get_model("club", "ClubProfile")._default_manager
    profiles.update_or_create(
        pk=1,
        defaults={
            "name": MUSIC_CLUB,
            "short_name": SHORT_NAME,
            "fresh_marker": False,
            "logo_png": LOGO_PNG,
        },
    )
    assert bytes(profiles.get(pk=1).logo_png) == LOGO_PNG

    profile_schema = migrate_to_historical_club_schema(PROFILE_MIGRATION)
    historical_profile = profile_schema.get_model("club", "ClubProfile")._default_manager.get(pk=1)
    assert (historical_profile.name, historical_profile.short_name) == (MUSIC_CLUB, SHORT_NAME)
    assert historical_profile.fresh_marker is False

    restored_schema = migrate_to_historical_club_schema(LOGO_MIGRATION)
    restored_profile = restored_schema.get_model("club", "ClubProfile")._default_manager.get(pk=1)
    assert (restored_profile.name, restored_profile.short_name) == (MUSIC_CLUB, SHORT_NAME)
    assert bytes(restored_profile.logo_png) == b""


def test_registration_policy_upgrade_defaults_preserve_profile(isolated_migration_db: None) -> None:
    previous_schema = migrate_to_historical_club_schema(SETUP_DRAFT_MIGRATION)
    user = User.objects.create_user(username="g09-upgrade", email="g09-upgrade@example.invalid")
    person = previous_schema.get_model("club", "Person")._default_manager.create(
        first_name="Sam", last_name="Example"
    )
    member = previous_schema.get_model("club", "Member")._default_manager.create(
        number="G09-42", person_id=person.pk
    )
    previous_schema.get_model("club", "ClubProfile")._default_manager.update_or_create(
        pk=1,
        defaults={
            "name": MUSIC_CLUB,
            "short_name": SHORT_NAME,
            "fresh_marker": False,
            "logo_png": LOGO_PNG,
        },
    )

    policy_schema = migrate_to_historical_club_schema(REGISTRATION_POLICY_MIGRATION)
    profile = policy_schema.get_model("club", "ClubProfile")._default_manager.get(pk=1)
    assert (profile.name, profile.short_name, profile.fresh_marker) == (
        MUSIC_CLUB,
        SHORT_NAME,
        False,
    )
    assert bytes(profile.logo_png) == LOGO_PNG
    assert (profile.registration_domain, profile.registration_revision) == ("", 0)
    assert list(User.objects.values_list("pk", "username", "email")) == [
        (user.pk, "g09-upgrade", "g09-upgrade@example.invalid"),
    ]
    assert list(Person.objects.values_list("pk", "first_name", "last_name")) == [
        (person.pk, "Sam", "Example"),
    ]
    assert list(Member.objects.values_list("pk", "number", "person_id")) == [
        (member.pk, "G09-42", person.pk),
    ]


def test_demo_provenance_upgrade_and_reverse_preserve_records(isolated_migration_db: None) -> None:
    previous_schema = migrate_to_historical_club_schema(REGISTRATION_POLICY_MIGRATION)
    # Flush deferred foreign-key checks before changing tables in the same test transaction.
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
    profile_fields = {
        "name": MUSIC_CLUB,
        "short_name": SHORT_NAME,
        "fresh_marker": False,
        "registration_domain": "example.invalid",
    }
    draft_fields = {"name": MUSIC_CLUB, "short_name": SHORT_NAME, "approved": True}
    previous_schema.get_model("club", "ClubProfile")._default_manager.update_or_create(
        pk=1, defaults=profile_fields
    )
    draft = previous_schema.get_model("club", "SetupDraft")._default_manager.create(**draft_fields)

    migrate_to_historical_club_schema(DEMO_PROVENANCE_MIGRATION)
    profile = ClubProfile.objects.get(pk=1)
    upgraded_draft = SetupDraft.objects.get(pk=draft.pk)
    assert (profile.demo_key, profile.demo_version, profile.demo_inventory) == ("", "", {})
    assert (upgraded_draft.demo_key, upgraded_draft.demo_version) == ("", "")

    ClubProfile.objects.filter(pk=1).update(
        demo_key="example", demo_version="1", demo_inventory={"members": [1]}
    )
    demo = SetupDraft.objects.create(**draft_fields, demo_key="example", demo_version="1")
    restored_schema = migrate_to_historical_club_schema(REGISTRATION_POLICY_MIGRATION)
    profiles = restored_schema.get_model("club", "ClubProfile")._default_manager
    drafts = restored_schema.get_model("club", "SetupDraft")._default_manager
    assert profiles.values(*profile_fields).get(pk=1) == profile_fields
    assert drafts.values(*draft_fields).get(pk=draft.pk) == draft_fields
    assert not drafts.filter(pk=demo.pk).exists()

    call_command("migrate", "club", interactive=False, verbosity=0)
    profile.refresh_from_db()
    upgraded_draft.refresh_from_db()
    assert not SetupDraft.objects.filter(pk=demo.pk).exists()
    assert (profile.demo_key, profile.demo_version, profile.demo_inventory) == ("", "", {})
    assert (upgraded_draft.demo_key, upgraded_draft.demo_version) == ("", "")


@pytest.mark.parametrize(
    ("key", "version", "inventory", "fresh"),
    [
        ("", "1", {"members": [1]}, False),
        ("example", "", {"members": [1]}, False),
        ("example", "1", {}, False),
        ("", "", {"members": [1]}, False),
        ("example", "1", {"members": [1]}, True),
    ],
)
def test_database_rejects_invalid_demo_provenance(
    key: str, version: str, inventory: dict[str, list[int]], fresh: bool
) -> None:
    ClubProfile.objects.all().delete()
    with (
        pytest.raises(IntegrityError, match="club_clubprofile_demo_provenance"),
        transaction.atomic(),
    ):
        ClubProfile.objects.create(
            name="" if fresh else MUSIC_CLUB,
            short_name="" if fresh else SHORT_NAME,
            fresh_marker=fresh,
            demo_key=key,
            demo_version=version,
            demo_inventory=inventory,
        )


@pytest.mark.parametrize("environment", ["local", "dev", "ci", "prod"])
def test_demo_banner_without_environment_header(client: Client, environment: str) -> None:
    from django.test import override_settings

    with override_settings(ENVIRONMENT=environment):
        check_demo_banner(client, environment)


def check_demo_banner(client: Client, environment: str) -> None:
    banner = b"Demo-Daten"
    assert banner not in client.get("/").content
    ClubProfile.objects.update_or_create(
        pk=1, defaults={"name": MUSIC_CLUB, "short_name": SHORT_NAME, "fresh_marker": False}
    )
    assert banner not in client.get("/").content

    ClubProfile.objects.filter(pk=1).update(
        demo_key="example", demo_version="1", demo_inventory={"members": [1]}
    )
    assert (banner in client.get("/").content) == (environment == "prod")

    ClubProfile.objects.filter(pk=1).update(name="Another Club", short_name="AC")
    login = client.get("/")
    assert b"Another Club" in login.content
    assert (banner in login.content) == (environment == "prod")
    assert login.content.count(b"Nur Testdaten") == (environment != "prod")
