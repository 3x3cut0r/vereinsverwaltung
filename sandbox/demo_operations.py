"""Provision a bundled synthetic club or restore its verified records in place."""

import re
from datetime import datetime
from uuid import uuid4

from django.conf import settings
from django.contrib.auth.models import Group, User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import OperationalError, connection, transaction
from django.utils.timezone import localdate, now
from django.views.decorators.debug import sensitive_variables

from config.access import ROLES
from config.club.models import (
    Affiliation,
    ClubProfile,
    CollectionSchedule,
    Contract,
    ContractPolicy,
    Department,
    InstallationState,
    Member,
    MemberNote,
    Membership,
    NoteField,
    Person,
    RosterPerson,
    SetupDraft,
    TariffVersion,
    Voucher,
    VoucherProgram,
    installation_state,
)
from sandbox.demo_package import DemoPackage, reference_crest_png, reference_package
from sandbox.extended_demo import create_roster

DEVELOPER_EMAIL = "developer@example.invalid"


class DemoError(Exception):
    """An operator-safe refusal without details of existing records."""


def demo_allowed() -> bool:
    environment = settings.ENVIRONMENT
    database = connection.settings_dict["NAME"]
    if environment == "ci":
        return bool(database == "test_club_ci")
    if environment not in {"local", "dev"}:
        return False
    if environment == "dev" and not (
        not settings.DEBUG
        and settings.SECURE_SSL_REDIRECT
        and settings.CSRF_COOKIE_SECURE
        and settings.SESSION_COOKIE_SECURE
        and re.fullmatch(settings.DEV_REVISION_PATTERN, settings.DEV_REVISION)
    ):
        return False
    target = f"{settings.DB_PREFIX}_{environment}"
    return database in {target, f"test_{target}"}


def package_for(version: str) -> DemoPackage:
    if not demo_allowed():
        raise DemoError("Für diese Installation sind keine Demo-Daten zugelassen.")
    try:
        return reference_package(version)
    except ValueError as error:
        raise DemoError("Diese Version des Demo-Pakets wird nicht unterstützt.") from error


def require_local_accounts_target() -> None:
    if settings.ENVIRONMENT != "local" or connection.settings_dict["NAME"] not in {
        "club_local",
        "test_club_local",
    }:
        raise DemoError("Gemeinsame Demo-Passwörter sind nur in der lokalen Sandbox zulässig.")


def admin_email(package: DemoPackage) -> str:
    return next(account.email for account in package.accounts if account.role == "administrator")


def require_fresh_target() -> None:
    if installation_state() != InstallationState.FRESH or Group.objects.exists():
        raise DemoError("Die Installation enthält bereits Daten.")
    _require_no_contract_or_fee_state()


def _require_no_contract_or_fee_state() -> None:
    if Contract.objects.exists() or ContractPolicy.objects.filter(enabled=True).exists():
        raise DemoError("Die Installation enthält bereits Vertragsdaten oder Vertragsfreigaben.")
    # Collection plans require a fee assignment, which requires a contract.
    if (
        TariffVersion.objects.exists()
        or CollectionSchedule.objects.exists()
        or VoucherProgram.objects.exists()
        or Voucher.objects.exists()
    ):
        raise DemoError("Die Installation enthält bereits Beitragsdaten.")


def _check_note_fields() -> None:
    # Only the standard field definitions from the initial member migration may coexist.
    if set(NoteField.objects.values_list("label", "restricted")) != {
        ("Allgemeine Notiz", False),
        ("Beitrags-Notiz", True),
        ("zwischenzeitlich ausgetreten", False),
    }:
        raise DemoError("Die Notizfelder entsprechen nicht der Grundeinrichtung.")


def _lock_data() -> None:
    # Row locks alone cannot exclude new rows between inventory checks and writes.
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT setting::int FROM pg_settings WHERE name = 'lock_timeout'")
            timeout = cursor.fetchone()[0]
            bound_wait = not timeout or timeout > 10000
            if bound_wait:
                cursor.execute("SET LOCAL lock_timeout = '10s'")
            cursor.execute(
                "LOCK TABLE auth_user, auth_group, auth_user_groups, auth_user_user_permissions, "
                "auth_group_permissions, club_department, club_department_heads, club_person, "
                "club_member, club_membership, club_affiliation, club_notefield, club_membernote, "
                "club_rosterperson, club_contractpolicy, club_contract, club_contractmember, "
                "club_payerassignment, club_mandate, club_tariffversion, club_feeassignment, "
                "club_feeexception, club_collectionschedule, club_collectionplan, "
                "club_voucherprogram, club_voucher "
                "IN SHARE ROW EXCLUSIVE MODE"
            )
            if bound_wait:
                cursor.execute("SELECT set_config('lock_timeout', %s, true)", [str(timeout)])
    except OperationalError as error:
        if getattr(error.__cause__, "sqlstate", None) != "55P03":
            raise
        raise DemoError("Daten werden gerade bearbeitet. Versuche es später erneut.") from error


def _inventory() -> dict[str, list[int]]:
    # Creation order binds each versioned example to its original database row.
    return {
        "departments": list(Department.objects.order_by("pk").values_list("pk", flat=True)),
        "accounts": list(User.objects.order_by("pk").values_list("pk", flat=True)),
        "groups": list(Group.objects.order_by("pk").values_list("pk", flat=True)),
        "people": list(Person.objects.order_by("pk").values_list("pk", flat=True)),
        "members": list(Member.objects.order_by("pk").values_list("pk", flat=True)),
        "periods": list(Membership.objects.order_by("pk").values_list("pk", flat=True)),
        "affiliations": list(Affiliation.objects.order_by("pk").values_list("pk", flat=True)),
        "fields": list(NoteField.objects.order_by("pk").values_list("pk", flat=True)),
    }


def _create_members(package: DemoPackage, departments: dict[str, Department]) -> None:
    for sample in package.members:
        person = Person.objects.create(first_name=sample.first_name, last_name=sample.last_name)
        member = Member.objects.create(number=sample.number, person=person)
        for item in sample.periods:
            period = Membership.objects.create(
                member=member, start=item.start, notice=item.notice, end=item.end
            )
            for link in item.affiliations:
                Affiliation.objects.create(
                    membership=period,
                    department=departments[link.department],
                    start=link.start,
                    end=link.end,
                    end_at_club_exit=link.end_at_club_exit,
                )


@sensitive_variables("password")
@transaction.atomic
def import_demo(
    version: str,
    password: str,
    *,
    expires_at: datetime | None = None,
    local_accounts: bool = False,
    extended: bool = False,
) -> None:
    if extended and not local_accounts:
        raise DemoError("Der erweiterte Bestand erfordert lokale Demo-Konten.")
    if local_accounts:
        require_local_accounts_target()
    package = package_for(version)
    profile = ClubProfile.objects.select_for_update().filter(pk=1, fresh_marker=True).first()
    if profile is None:
        raise DemoError("Der Demo-Import erfordert eine neue Installation.")
    if not password.strip():
        raise DemoError("Das Passwort darf nicht leer sein.")
    users = {
        account.email: User(username=account.email, email=account.email)
        for account in package.accounts
    }
    developer = User(username=DEVELOPER_EMAIL, email=DEVELOPER_EMAIL) if local_accounts else None
    password_users = (
        [*users.values(), developer] if developer is not None else [users[admin_email(package)]]
    )
    try:
        for user in password_users:
            validate_password(password, user)
            user.set_password(password)
    except ValidationError as error:
        raise DemoError(" ".join(error.messages)) from error
    _lock_data()
    require_fresh_target()
    _check_note_fields()
    if expires_at is not None and expires_at <= now():
        raise DemoError("Die Freigabe ist abgelaufen.")
    try:
        crest = reference_crest_png()
    except OSError as error:
        raise DemoError("Das Demo-Wappen konnte nicht geladen werden.") from error
    departments = {
        item.name: Department.objects.create(
            name=item.name, released_to_board=item.released_to_board
        )
        for item in package.departments
    }
    groups: dict[str, Group] = {}
    for account in package.accounts:
        user = users[account.email]
        if not local_accounts and account.role != "administrator":
            user.set_unusable_password()
        user.save(force_insert=True)
        group = Group.objects.create(name=account.role)
        groups[account.role] = group
        user.groups.add(group)
        if account.head_of:
            departments[account.head_of].heads.add(user)
    if developer is not None:
        developer.save(force_insert=True)
        for role in ROLES:
            if role not in groups:
                groups[role] = Group.objects.create(name=role)
        developer.groups.set(groups[role] for role in ROLES)
        for department in departments.values():
            department.heads.add(developer)
    if extended:
        create_roster(list(departments.values()), users[admin_email(package)], localdate())
    else:
        _create_members(package, departments)
    profile.name, profile.short_name = package.name, package.short_name
    profile.logo_png = crest
    profile.fresh_marker = False
    profile.demo_key, profile.demo_version = package.key, package.version
    profile.demo_inventory = _inventory()
    profile.save()
    SetupDraft.objects.all().delete()


def _require_original(condition: bool) -> None:
    if not condition:
        raise DemoError("Die Daten lassen sich nicht eindeutig dem Demo-Paket zuordnen.")


def _restore_members(package: DemoPackage) -> None:
    people = Person.objects.order_by("pk")
    members = Member.objects.order_by("pk")
    periods = iter(Membership.objects.order_by("pk"))
    links = iter(Affiliation.objects.order_by("pk"))
    for sample, person, member in zip(package.members, people, members, strict=True):
        _require_original(member.person == person and member.number == sample.number)
        person.first_name, person.last_name = sample.first_name, sample.last_name
        person.save(update_fields=["first_name", "last_name"])
        member.revision += 1
        member.save(update_fields=["revision"])
        for item in sample.periods:
            period = next(periods)
            _require_original(period.member == member)
            period.start, period.notice, period.end = item.start, item.notice, item.end
            period.save(update_fields=["start", "notice", "end"])
            for expected in item.affiliations:
                row = next(links)
                _require_original(
                    row.membership == period and row.department.name == expected.department
                )
                row.start, row.end = expected.start, expected.end
                row.end_at_club_exit = expected.end_at_club_exit
                row.save(update_fields=["start", "end", "end_at_club_exit"])


@transaction.atomic
def reset_demo(confirmation: str) -> None:
    if settings.ENVIRONMENT != "local" or not demo_allowed() or confirmation != "club_local":
        raise DemoError("Bestätige die lokale Demo-Datenbank ausdrücklich.")
    profile = ClubProfile.objects.select_for_update().filter(pk=1).first()
    if profile is None or not profile.demo_key or profile.fresh_marker:
        raise DemoError("Keine Demo-Installation.")
    package = package_for(profile.demo_version)
    _require_original(profile.demo_key == package.key)
    _lock_data()
    _require_no_contract_or_fee_state()
    _check_note_fields()
    _require_original(profile.demo_inventory == _inventory())
    _require_original(not MemberNote.objects.exists() and not RosterPerson.objects.exists())
    users = list(User.objects.order_by("pk"))
    expected_roles = {account.email: {account.role} for account in package.accounts}
    local_accounts = len(users) == len(package.accounts) + 1
    if local_accounts:
        require_local_accounts_target()
        # Local import appends the developer after the versioned accounts.
        expected_roles[DEVELOPER_EMAIL] = set(ROLES)
    _require_original(len(users) == len(expected_roles))
    group_names = {role for roles in expected_roles.values() for role in roles}
    _require_original(set(Group.objects.values_list("name", flat=True)) == group_names)
    _require_original(not Group.objects.filter(permissions__isnull=False).exists())
    for user, (email, roles) in zip(users, expected_roles.items(), strict=True):
        _require_original(
            user.username == user.email == email
            and not user.is_staff
            and not user.is_superuser
            and set(user.groups.values_list("name", flat=True)) == roles
            and not user.user_permissions.exists()
        )
    departments = list(Department.objects.order_by("pk"))
    for department, item in zip(departments, package.departments, strict=True):
        heads = {account.email for account in package.accounts if account.head_of == item.name}
        if local_accounts:
            heads.add(DEVELOPER_EMAIL)
        _require_original(set(department.heads.values_list("email", flat=True)) == heads)
    for department, item in zip(departments, package.departments, strict=True):
        if department.name != item.name:
            # Free swapped unique names before restoring any original name.
            Department.objects.filter(pk=department.pk).update(name=str(uuid4()))
    for department, item in zip(departments, package.departments, strict=True):
        department.name, department.released_to_board = item.name, item.released_to_board
        department.save(update_fields=["name", "released_to_board"])
    _restore_members(package)
    profile.name, profile.short_name = package.name, package.short_name
    profile.save(update_fields=["name", "short_name"])
