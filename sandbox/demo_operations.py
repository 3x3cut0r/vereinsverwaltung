"""Provision a bundled synthetic club or restore its verified records in place."""

import re
from datetime import datetime
from uuid import uuid4

from django.conf import settings
from django.contrib.auth.models import Group, User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import OperationalError, connection, transaction
from django.utils.timezone import now
from django.views.decorators.debug import sensitive_variables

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
from sandbox.demo_package import DemoPackage, reference_package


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
def import_demo(version: str, password: str, *, expires_at: datetime | None = None) -> None:
    package = package_for(version)
    profile = ClubProfile.objects.select_for_update().filter(pk=1, fresh_marker=True).first()
    if profile is None:
        raise DemoError("Der Demo-Import erfordert eine neue Installation.")
    email = admin_email(package)
    administrator = User(username=email, email=email)
    if not password.strip():
        raise DemoError("Das Passwort darf nicht leer sein.")
    try:
        validate_password(password, administrator)
    except ValidationError as error:
        raise DemoError(" ".join(error.messages)) from error
    administrator.set_password(password)
    _lock_data()
    require_fresh_target()
    _check_note_fields()
    if expires_at is not None and expires_at <= now():
        raise DemoError("Die Freigabe ist abgelaufen.")
    departments = {
        item.name: Department.objects.create(
            name=item.name, released_to_board=item.released_to_board
        )
        for item in package.departments
    }
    for account in package.accounts:
        if account.role == "administrator":
            user = administrator
        else:
            user = User(username=account.email, email=account.email)
            user.set_unusable_password()
        user.save(force_insert=True)
        user.groups.add(Group.objects.create(name=account.role))
        if account.head_of:
            departments[account.head_of].heads.add(user)
    _create_members(package, departments)
    profile.name, profile.short_name = package.name, package.short_name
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
    for user, account in zip(User.objects.order_by("pk"), package.accounts, strict=True):
        _require_original(
            user.username == user.email == account.email
            and not user.is_staff
            and not user.is_superuser
            and list(user.groups.values_list("name", flat=True)) == [account.role]
            and not user.user_permissions.exists()
            and not user.groups.filter(permissions__isnull=False).exists()
        )
    departments = list(Department.objects.order_by("pk"))
    for department, item in zip(departments, package.departments, strict=True):
        heads = [account.email for account in package.accounts if account.head_of == item.name]
        _require_original(list(department.heads.values_list("email", flat=True)) == heads)
        if department.name != item.name:
            # Free swapped unique names before restoring any original name.
            Department.objects.filter(pk=department.pk).update(name=str(uuid4()))
    for department, item in zip(departments, package.departments, strict=True):
        department.name, department.released_to_board = item.name, item.released_to_board
        department.save(update_fields=["name", "released_to_board"])
    _restore_members(package)
    profile.name, profile.short_name = package.name, package.short_name
    profile.save(update_fields=["name", "short_name"])
