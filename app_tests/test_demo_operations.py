"""Exercise demo import and reset through their management commands."""

from collections import Counter
from collections.abc import Callable, Iterator
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from secrets import token_urlsafe
from typing import Any
from unittest.mock import patch

import pytest
from django.conf import settings
from django.contrib.auth import authenticate
from django.contrib.auth.models import Group, Permission, User
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, connection
from django.test import override_settings
from PIL import Image

from config.access import ROLES
from config.club.models import (
    AccountRevision,
    Affiliation,
    ClubProfile,
    CollectionSchedule,
    Contract,
    ContractMember,
    ContractPolicy,
    Department,
    FeeAssignment,
    InstallationState,
    Member,
    Membership,
    NoteField,
    PayerAssignment,
    Person,
    TariffVersion,
    Voucher,
    VoucherProgram,
)
from sandbox.demo_operations import _lock_data
from sandbox.demo_package import reference_package

pytestmark = pytest.mark.django_db
PASSWORD_READER = "sandbox.management.commands.import_demo.read_password"
GETPASS = "sandbox.management.commands.demo_accounts.getpass"
DEVELOPER_EMAIL = "developer@example.invalid"
PACKAGE = reference_package("1")
CREST_PATH = Path(__file__).resolve().parents[1] / "config/club/profiles/reference_crest.png"


def assert_reference_crest() -> None:
    logo = bytes(ClubProfile.objects.get().logo_png)
    assert logo.startswith(b"\x89PNG\r\n\x1a\n")
    assert logo == CREST_PATH.read_bytes()


@pytest.fixture
def local_demo_db(db: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    environment = settings.ENVIRONMENT
    assert environment in {"ci", "local"}
    assert connection.settings_dict["NAME"] == f"test_club_{environment}"
    assert connection.in_atomic_block
    # Simulate the name guard without leaving the open pytest transaction.
    monkeypatch.setitem(connection.settings_dict, "NAME", "test_club_local")
    with override_settings(ENVIRONMENT="local"):
        yield


def test_extended_local_demo(local_demo_db: None) -> None:
    password = token_urlsafe(24)
    with patch(PASSWORD_READER, side_effect=[password, password]):
        call_command("import_demo", "1", "--local-accounts", "--extended")
    assert_reference_crest()
    people = list(Person.objects.all())
    assert len(people) == len({(p.first_name, p.last_name) for p in people}) == 100
    assert all(
        name.casefold() not in {"beispiel", "mustermann", "muster", "test"}
        for person in people
        for name in (person.first_name, person.last_name)
    )
    assert not Person.objects.filter(birth_date=None).exists()
    year = TariffVersion.objects.get(name="Aktiv").year
    ages = Counter(year - p.birth_date.year for p in people if p.birth_date)
    assert set(range(3, 95)) <= ages.keys()
    assert ages[18] == ages[65] == 2
    assert {p.gender for p in people} == {"m", "w", "d"}
    assert Department.objects.count() == Affiliation.objects.values("department").distinct().count()
    assert Member.objects.count() == 100
    assert ContractMember.objects.values("member").distinct().count() == 99
    assert PayerAssignment.objects.count() == Contract.objects.count()
    counts = Counter(FeeAssignment.objects.values_list("tariff__name", flat=True))
    assert set(counts) == {
        "Kinder und Jugendliche",
        "Aktiv",
        "Passiv",
        "Familie",
        "Ab 65",
        "Ehrenmitglied oder Ehrenvorstand",
    }
    assert min(counts.values()) >= 3
    assert not mail.outbox


def test_extended_demo_can_be_reimported_after_reset(local_demo_db: None) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database()")
        assert cursor.fetchone()[0] in {"test_club_ci", "test_club_local"}
    with patch(PASSWORD_READER, return_value=token_urlsafe(24)):
        call_command("import_demo", "1", "--local-accounts", "--extended")
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        with (
            patch("sandbox.management.commands.reset_local._validate_configuration"),
            patch("sandbox.management.commands.reset_local._validate_connection"),
            patch("builtins.input", return_value="club_local"),
        ):
            call_command("reset_local")
        assert not ClubProfile.objects.get().logo_png
        call_command("import_demo", "1", "--local-accounts", "--extended")
    assert_reference_crest()
    assert Member.objects.count() == 100
    assert TariffVersion.objects.count() == 6


def test_extended_requires_local_accounts() -> None:
    with patch(PASSWORD_READER) as reader, pytest.raises(CommandError):
        call_command("import_demo", "1", "--extended")
    reader.assert_not_called()


def demo_state() -> tuple[list[object], ...]:
    return (
        list(ClubProfile.objects.order_by("pk").values()),
        list(User.objects.order_by("pk").values()),
        list(Group.objects.order_by("pk").values()),
        list(User.objects.order_by("pk", "groups").values_list("pk", "groups")),
        list(AccountRevision.objects.order_by("pk").values()),
        list(
            Department.objects.order_by("pk", "heads").values_list(
                "pk", "name", "released_to_board", "heads"
            )
        ),
        list(Person.objects.order_by("pk").values()),
        list(Member.objects.order_by("pk").values()),
        list(Membership.objects.order_by("pk").values()),
        list(Affiliation.objects.order_by("pk").values()),
        list(Contract.objects.order_by("pk").values()),
        list(ContractPolicy.objects.order_by("pk").values()),
        list(TariffVersion.objects.order_by("pk").values()),
        list(CollectionSchedule.objects.order_by("pk").values()),
        list(VoucherProgram.objects.order_by("pk").values()),
        list(Voucher.objects.order_by("pk").values()),
        list(User.user_permissions.through.objects.order_by("user_id", "permission_id").values()),
        list(Group.permissions.through.objects.order_by("group_id", "permission_id").values()),
    )


def assert_unchanged(before: tuple[list[object], ...]) -> None:
    if demo_state() != before:
        pytest.fail("Demo command changed stored rows or relationships")
    assert not mail.outbox


@pytest.fixture
def imported_demo() -> str:
    password = token_urlsafe(24)
    with patch(PASSWORD_READER, side_effect=[password, password]) as read_password:
        call_command("import_demo", "1")
    assert read_password.call_count == 2
    return password


def assert_reference_rows() -> None:
    profile = ClubProfile.objects.get()
    assert (profile.name, profile.short_name) == (PACKAGE.name, PACKAGE.short_name)
    assert not profile.fresh_marker
    assert set(Department.objects.values_list("name", "released_to_board")) == {
        (department.name, department.released_to_board) for department in PACKAGE.departments
    }
    assert set(Member.objects.values_list("number", "person__first_name", "person__last_name")) == {
        (member.number, member.first_name, member.last_name) for member in PACKAGE.members
    }
    assert Person.objects.count() == len(PACKAGE.members)
    assert Counter(
        Membership.objects.values_list("member__number", "start", "notice", "end")
    ) == Counter(
        (member.number, period.start, period.notice, period.end)
        for member in PACKAGE.members
        for period in member.periods
    )
    assert Counter(
        Affiliation.objects.values_list(
            "membership__member__number",
            "membership__start",
            "department__name",
            "start",
            "end",
            "end_at_club_exit",
        )
    ) == Counter(
        (member.number, period.start, link.department, link.start, link.end, link.end_at_club_exit)
        for member in PACKAGE.members
        for period in member.periods
        for link in period.affiliations
    )


def test_import_demo_installs_full_reference_package(imported_demo: str) -> None:
    assert settings.ENVIRONMENT in {"ci", "local"}
    assert connection.settings_dict["NAME"] == f"test_club_{settings.ENVIRONMENT}"
    assert_reference_rows()
    assert_reference_crest()
    assert User.objects.count() == len(PACKAGE.accounts)
    for account in PACKAGE.accounts:
        user = User.objects.get(username=account.email, email=account.email)
        if account.role == "administrator":
            assert user.is_active and user.check_password(imported_demo)
        else:
            assert not user.has_usable_password()
        assert list(user.groups.values_list("name", flat=True)) == [account.role]
        assert list(Department.objects.filter(heads=user).values_list("name", flat=True)) == (
            [account.head_of] if account.head_of is not None else []
        )
    assert not mail.outbox


@pytest.fixture
def imported_local_demo(local_demo_db: None) -> str:
    password = token_urlsafe(24)
    with (
        patch("sys.stdin.isatty", return_value=True),
        patch(GETPASS, side_effect=[password] * 2) as prompt,
    ):
        call_command("import_demo", "1", "--local-accounts")

    assert prompt.call_count == 2
    return password


def test_import_demo_local_accounts_installs_nine_shared_password_logins(
    imported_local_demo: str,
) -> None:
    assert_reference_rows()
    assert_reference_crest()
    expected = {
        account.email: ({account.role}, {account.head_of} if account.head_of else set())
        for account in PACKAGE.accounts
    }
    expected[DEVELOPER_EMAIL] = (
        set(ROLES),
        {department.name for department in PACKAGE.departments},
    )
    assert User.objects.count() == 9
    assert set(User.objects.values_list("username", flat=True)) == expected.keys()
    for email, (roles, scopes) in expected.items():
        user = User.objects.get(username=email, email=email)
        assert user.is_active and not user.is_staff and not user.is_superuser
        assert authenticate(username=email, password=imported_local_demo) == user
        assert set(user.groups.values_list("name", flat=True)) == roles
        assert set(Department.objects.filter(heads=user).values_list("name", flat=True)) == scopes
    assert not mail.outbox


@pytest.mark.usefixtures("local_demo_db")
@pytest.mark.parametrize("environment", ["ci", "dev", "prod"])
def test_import_demo_local_accounts_refuses_non_local_before_prompt(
    environment: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = demo_state()
    monkeypatch.setitem(connection.settings_dict, "NAME", f"test_club_{environment}")
    with (
        override_settings(
            ENVIRONMENT=environment,
            DEBUG=False,
            SECURE_SSL_REDIRECT=True,
            CSRF_COOKIE_SECURE=True,
            SESSION_COOKIE_SECURE=True,
            DEV_REVISION="a" * 40,
        ),
        patch("sys.stdin.isatty", return_value=True),
        patch(GETPASS) as prompt,
        pytest.raises(CommandError) as error,
    ):
        call_command("import_demo", "1", "--local-accounts")

    assert "unrecognized arguments" not in str(error.value)
    prompt.assert_not_called()
    assert_unchanged(before)


@pytest.mark.usefixtures("local_demo_db")
def test_import_demo_local_accounts_rolls_back_after_developer_write() -> None:
    before = demo_state()
    password = token_urlsafe(24)
    original_save = User.save
    developer_written = False

    def fail_after_developer_write(user: User, *args: Any, **kwargs: Any) -> None:
        nonlocal developer_written
        original_save(user, *args, **kwargs)
        if user.username == DEVELOPER_EMAIL:
            developer_written = User.objects.filter(pk=user.pk).exists()
            raise IntegrityError("Synthetic developer account write failure")

    with (
        patch("sys.stdin.isatty", return_value=True),
        patch(GETPASS, side_effect=[password] * 2),
        patch.object(User, "save", fail_after_developer_write),
        pytest.raises((CommandError, IntegrityError)),
    ):
        call_command("import_demo", "1", "--local-accounts")

    assert developer_written
    assert_unchanged(before)


def test_import_demo_refuses_duplicate(imported_demo: str) -> None:
    before = demo_state()
    with patch(PASSWORD_READER) as prompt, pytest.raises(CommandError):
        call_command("import_demo", "1")
    prompt.assert_not_called()
    assert_unchanged(before)


def test_import_demo_refuses_missing_crest_without_changes() -> None:
    before = demo_state()
    password = token_urlsafe(24)
    with (
        patch(PASSWORD_READER, side_effect=[password, password]),
        patch("sandbox.demo_operations.reference_crest_png", side_effect=FileNotFoundError),
        pytest.raises(CommandError, match="Demo-Wappen"),
    ):
        call_command("import_demo", "1")
    assert_unchanged(before)


def add_contract_state(state: str) -> None:
    if state == "contract":
        Contract.objects.create(kind=Contract.Kind.INDIVIDUAL)
    else:
        ContractPolicy.objects.update_or_create(pk=1, defaults={"enabled": True})


def add_tariff(author: User) -> None:
    TariffVersion.objects.create(
        name="Active",
        year=2026,
        annual_date=date(2026, 4, 15),
        late_date=date(2026, 7, 1),
        full_amount=Decimal("70.00"),
        late_amount=Decimal("35.00"),
        source="Synthetic tariff decision",
        created_by=author,
    )


def add_collection_schedule(author: User) -> None:
    CollectionSchedule.objects.create(year=2026, second_date=date(2026, 11, 20), updated_by=author)


def add_voucher_program(author: User) -> None:
    VoucherProgram.objects.create(
        name="Synthetic sports voucher program",
        issuer="Example Sports Office",
        instructions="File the voucher manually.",
        submission_route="Manual submission",
        eligibility="Synthetic test member is eligible.",
        value=Decimal("40.00"),
        expires_on=date(2026, 10, 31),
        deadline=date(2026, 11, 30),
        created_by=author,
    )


@pytest.mark.parametrize(
    "add_state",
    [add_tariff, add_collection_schedule, add_voucher_program],
    ids=["tariff", "schedule", "voucher-program"],
)
@pytest.mark.parametrize("during_prompt", [False, True])
def test_import_demo_refuses_independent_fee_state(
    add_state: Callable[[User], None], during_prompt: bool
) -> None:
    author = User.objects.create_user(username="fee-author@example.invalid")
    password = token_urlsafe(24)
    if not during_prompt:
        add_state(author)
    before = demo_state()

    def confirm_password() -> str:
        nonlocal before
        add_state(author)
        before = demo_state()
        return password

    with (
        # A fee data author alone also makes the installation non-fresh.
        patch("sandbox.demo_operations.installation_state", return_value=InstallationState.FRESH),
        patch(
            "sandbox.management.commands.import_demo.confirmed_password",
            side_effect=confirm_password,
        ) as prompt,
        pytest.raises(CommandError, match="Beitragsdaten"),
    ):
        call_command("import_demo", "1")
    assert prompt.call_count == int(during_prompt)
    assert_unchanged(before)


def test_demo_locks_fee_tables() -> None:
    _lock_data()
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT relation::regclass::text FROM pg_locks "
            "WHERE pid = pg_backend_pid() AND mode = 'ShareRowExclusiveLock' AND granted"
        )
        locked_tables = {row[0] for row in cursor.fetchall()}
    assert {
        "club_tariffversion",
        "club_feeassignment",
        "club_feeexception",
        "club_collectionschedule",
        "club_collectionplan",
        "club_voucherprogram",
        "club_voucher",
    } <= locked_tables


@pytest.mark.parametrize("state", ["contract", "enabled-policy"])
def test_import_demo_refuses_contract_state_before_prompt(state: str) -> None:
    add_contract_state(state)
    before = demo_state()
    with patch(PASSWORD_READER) as prompt, pytest.raises(CommandError):
        call_command("import_demo", "1")
    prompt.assert_not_called()
    assert_unchanged(before)


@pytest.mark.parametrize("state", ["contract", "enabled-policy"])
def test_import_demo_rechecks_contract_state_after_prompt(state: str) -> None:
    password = token_urlsafe(24)
    before: tuple[list[object], ...] = ()

    def confirm_password() -> str:
        nonlocal before
        add_contract_state(state)
        before = demo_state()
        return password

    with (
        patch(
            "sandbox.management.commands.import_demo.confirmed_password",
            side_effect=confirm_password,
        ),
        pytest.raises(CommandError),
    ):
        call_command("import_demo", "1")
    assert_unchanged(before)


@pytest.mark.usefixtures("local_demo_db")
def test_demo_allows_disabled_contract_policy() -> None:
    policy, _ = ContractPolicy.objects.update_or_create(pk=1, defaults={"enabled": False})
    password = token_urlsafe(24)
    with patch(PASSWORD_READER, side_effect=[password] * 2):
        call_command("import_demo", "1")
    Person.objects.update(first_name="Edited")
    call_command("reset_demo", "--confirm", "club_local")
    assert_reference_rows()
    policy.refresh_from_db()
    assert not policy.enabled


def test_import_demo_refuses_custom_fields() -> None:
    NoteField.objects.create(label="Custom")
    password = token_urlsafe(24)
    before = demo_state()
    with patch(PASSWORD_READER, side_effect=[password] * 2), pytest.raises(CommandError):
        call_command("import_demo", "1")
    assert_unchanged(before)


@pytest.mark.parametrize("case", ["existing", "unsupported", "prod", "blank", "mismatch", "weak"])
def test_import_demo_refuses_invalid_requests(case: str) -> None:
    if case == "existing":
        User.objects.create_user(username="existing@example.invalid")
    before = demo_state()
    password = token_urlsafe(24)
    answers = {"blank": ["", ""], "mismatch": [password, password + "!"], "weak": ["qZ4!"] * 2}
    environment = "prod" if case == "prod" else settings.ENVIRONMENT
    with (
        override_settings(ENVIRONMENT=environment),
        patch(PASSWORD_READER, side_effect=answers.get(case, [password] * 2)),
        pytest.raises(CommandError),
    ):
        call_command("import_demo", "2" if case == "unsupported" else "1")
    assert_unchanged(before)


def test_import_demo_rolls_back_after_membership_write_fails() -> None:
    before = demo_state()
    password = token_urlsafe(24)
    with (
        patch(PASSWORD_READER, side_effect=[password] * 2),
        patch.object(Membership, "save", side_effect=IntegrityError()) as save,
        pytest.raises((CommandError, IntegrityError)),
    ):
        call_command("import_demo", "1")
    save.assert_called_once()
    assert_unchanged(before)


@pytest.mark.usefixtures("local_demo_db", "imported_demo")
@pytest.mark.parametrize("args", [(), ("--confirm", "test_club_local")], ids=["missing", "wrong"])
def test_reset_demo_requires_exact_confirmation(args: tuple[str, ...]) -> None:
    before = demo_state()
    with pytest.raises(CommandError):
        call_command("reset_demo", *args)
    assert_unchanged(before)


@pytest.mark.usefixtures("local_demo_db")
def test_reset_demo_refuses_non_demo_profile() -> None:
    ClubProfile.objects.update_or_create(
        pk=1,
        defaults={"name": PACKAGE.name, "short_name": PACKAGE.short_name, "fresh_marker": False},
    )
    before = demo_state()
    with pytest.raises(CommandError):
        call_command("reset_demo", "--confirm", "club_local")
    assert_unchanged(before)


@pytest.mark.usefixtures("local_demo_db", "imported_demo")
@pytest.mark.parametrize("environment", ["prod", "dev", "ci"])
def test_reset_demo_refuses_non_local_environment(environment: str) -> None:
    before = demo_state()
    with override_settings(ENVIRONMENT=environment), pytest.raises(CommandError):
        call_command("reset_demo", "--confirm", "club_local")
    assert_unchanged(before)


@pytest.mark.usefixtures("local_demo_db", "imported_demo")
@pytest.mark.parametrize("state", ["contract", "enabled-policy"])
def test_reset_demo_refuses_contract_state(state: str) -> None:
    Person.objects.update(first_name="Edited")
    add_contract_state(state)
    before = demo_state()
    with pytest.raises(CommandError):
        call_command("reset_demo", "--confirm", "club_local")
    assert_unchanged(before)


@pytest.mark.usefixtures("local_demo_db", "imported_demo")
@pytest.mark.parametrize(
    "add_state",
    [add_tariff, add_collection_schedule, add_voucher_program],
    ids=["tariff", "schedule", "voucher-program"],
)
def test_reset_demo_refuses_independent_fee_state(add_state: Callable[[User], None]) -> None:
    Person.objects.update(first_name="Edited")
    add_state(User.objects.get(username="administrator@example.invalid"))
    before = demo_state()
    with pytest.raises(CommandError, match="Beitragsdaten"):
        call_command("reset_demo", "--confirm", "club_local")
    assert_unchanged(before)


@pytest.mark.usefixtures("local_demo_db", "imported_demo")
@pytest.mark.parametrize("change", ["additional", "replacement", "role", "missing", "link"])
def test_reset_demo_refuses_mixed_data(change: str) -> None:
    if change == "additional":
        Department.objects.create(name="Unrelated department")
    elif change == "role":
        User.objects.get(username="board@example.invalid").groups.clear()
    elif change == "missing":
        Member.objects.get(number="004").delete()
    elif change == "link":
        Person.objects.update(first_name="Edited")
        Affiliation.objects.filter(department__name="Walking").update(
            department=Department.objects.get(name="Volleyball")
        )
    else:
        original = Department.objects.get(name="Volleyball")
        original.name = "Old Volleyball"
        original.save(update_fields=["name"])
        replacement = Department.objects.create(name="Volleyball", released_to_board=True)
        assert replacement.pk != original.pk
        replacement.heads.set(original.heads.all())
        Affiliation.objects.filter(department=original).update(department=replacement)
        original.delete()
    before = demo_state()
    with pytest.raises(CommandError):
        call_command("reset_demo", "--confirm", "club_local")
    assert_unchanged(before)


@pytest.mark.usefixtures("local_demo_db", "imported_demo")
def test_reset_demo_rolls_back_after_partial_restore() -> None:
    Person.objects.update(first_name="Edited")
    before = demo_state()
    with (
        patch.object(Membership, "save", side_effect=IntegrityError()),
        pytest.raises(CommandError),
    ):
        call_command("reset_demo", "--confirm", "club_local")
    assert_unchanged(before)


@pytest.mark.usefixtures("imported_local_demo")
def test_reset_demo_restores_local_demo_without_changing_accounts() -> None:
    Person.objects.update(first_name="Edited")
    department = Department.objects.get(name="Walking")
    department.name = "Edited department"
    department.save(update_fields=["name"])
    assert User.objects.count() == 9
    accounts = demo_state()[1:5]
    heads = list(Department.objects.order_by("pk", "heads").values_list("pk", "heads"))

    call_command("reset_demo", "--confirm", "club_local")

    assert_reference_rows()
    if demo_state()[1:5] != accounts:
        pytest.fail("Reset changed local demo accounts or roles")
    assert list(Department.objects.order_by("pk", "heads").values_list("pk", "heads")) == heads
    assert not mail.outbox


@pytest.mark.usefixtures("imported_local_demo")
@pytest.mark.parametrize(
    "change",
    [
        "username",
        "email",
        "staff",
        "superuser",
        "user-permission",
        "group-permission",
        "missing-role",
        "extra-role",
        "changed-demo-role",
        "missing-head",
        "extra-head",
        "extra-user",
        "extra-group",
    ],
)
def test_reset_demo_refuses_changed_local_demo_accounts(change: str) -> None:
    developer = User.objects.get(username=DEVELOPER_EMAIL)
    department = Department.objects.get(name="Walking")
    board = User.objects.get(username="board@example.invalid")
    if change == "username":
        User.objects.filter(pk=developer.pk).update(username="other@example.invalid")
    elif change == "email":
        User.objects.filter(pk=developer.pk).update(email="other@example.invalid")
    elif change == "staff":
        User.objects.filter(pk=developer.pk).update(is_staff=True)
    elif change == "superuser":
        User.objects.filter(pk=developer.pk).update(is_superuser=True)
    elif change in {"user-permission", "group-permission"}:
        permission = Permission.objects.get(content_type__app_label="auth", codename="change_user")
        if change == "user-permission":
            developer.user_permissions.add(permission)
        else:
            Group.objects.get(name="board").permissions.add(permission)
    elif change == "missing-role":
        developer.groups.remove(Group.objects.get(name="board"))
    elif change == "extra-role":
        developer.groups.add(Group.objects.create(name="unrelated"))
    elif change == "changed-demo-role":
        board.groups.add(Group.objects.get(name="administrator"))
    elif change == "missing-head":
        department.heads.remove(developer)
    elif change == "extra-head":
        department.heads.add(board)
    elif change == "extra-user":
        User.objects.create_user(username="unrelated@example.invalid")
    else:
        Group.objects.create(name="unrelated")
    Person.objects.update(first_name="Edited")
    before = demo_state()

    with pytest.raises(CommandError, match="nicht eindeutig"):
        call_command("reset_demo", "--confirm", "club_local")

    assert_unchanged(before)


@pytest.mark.usefixtures("local_demo_db", "imported_demo")
@pytest.mark.parametrize("logo_state", ["bundled", "empty", "custom"])
def test_reset_demo_restores_edits_in_place_without_changing_passwords_or_logo(
    logo_state: str,
) -> None:
    profile = ClubProfile.objects.get()
    logo = bytes(profile.logo_png)
    if logo_state == "empty":
        logo = b""
    elif logo_state == "custom":
        image = BytesIO()
        Image.new("RGB", (1, 1), "blue").save(image, format="PNG")
        logo = image.getvalue()
    member = Member.objects.get(number="001")
    person = member.person
    period = Membership.objects.get(member=member)
    affiliation = Affiliation.objects.get(membership=period, department__name="Tischtennis")
    ClubProfile.objects.filter(pk=profile.pk).update(
        name="Edited club", short_name="Edited", logo_png=logo
    )
    Person.objects.filter(pk=person.pk).update(first_name="Edited", last_name="Member")
    Membership.objects.filter(pk=period.pk).update(start=date(2023, 2, 1))
    Affiliation.objects.filter(pk=affiliation.pk).update(start=date(2025, 7, 1))
    user = User.objects.get(username="administrator@example.invalid")
    Department.objects.filter(name="Walking").update(name="Temporary")
    Department.objects.filter(name="Fußball").update(name="Walking")
    Department.objects.filter(name="Temporary").update(name="Fußball")
    user.set_password(token_urlsafe(24))
    user.save(update_fields=["password"])
    passwords = dict(User.objects.values_list("pk", "password"))

    call_command("reset_demo", "--confirm", "club_local")

    for row in (profile, member, person, period, affiliation):
        row.refresh_from_db()
    assert member.person == person
    assert period.member == member
    assert affiliation.membership == period
    assert bytes(profile.logo_png) == logo
    assert_reference_rows()
    if dict(User.objects.values_list("pk", "password")) != passwords:
        pytest.fail("Reset changed demo account identities or password hashes")
    assert not mail.outbox
