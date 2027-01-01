from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from uuid import UUID, uuid4

from django.contrib.auth.models import User
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class AccountRevision(models.Model):
    account: models.OneToOneField[User, User] = models.OneToOneField(
        User, on_delete=models.CASCADE, primary_key=True, related_name="+"
    )
    revision: models.PositiveBigIntegerField[int, int] = models.PositiveBigIntegerField(default=0)


class Department(models.Model):
    id: models.BigAutoField[int, int] = models.BigAutoField(primary_key=True)
    name: models.CharField[str, str] = models.CharField(max_length=100, unique=True)
    blsv_code: models.TextField[str, str] = models.TextField(blank=True)
    heads: models.ManyToManyField[User, models.Model] = models.ManyToManyField(
        User, related_name="headed_departments", blank=True
    )
    released_to_board: models.BooleanField[bool, bool] = models.BooleanField(default=False)

    def __str__(self) -> str:
        return self.name


class RosterPerson(models.Model):
    """The read-only list projection is independent of login accounts."""

    id: models.BigAutoField[int, int] = models.BigAutoField(primary_key=True)
    display_name: models.CharField[str, str] = models.CharField(max_length=200)
    departments: models.ManyToManyField[Department, models.Model] = models.ManyToManyField(
        Department, related_name="people"
    )


class Person(models.Model):
    class Gender(models.TextChoices):
        MALE = "m", _("Männlich")
        FEMALE = "w", _("Weiblich")
        DIVERSE = "d", _("Divers")

    id: models.BigAutoField[int, int] = models.BigAutoField(primary_key=True)
    first_name: models.CharField[str, str] = models.CharField(max_length=100)
    last_name: models.CharField[str, str] = models.CharField(max_length=100)
    title: models.CharField[str, str] = models.CharField(max_length=100, blank=True)
    name_suffix: models.CharField[str, str] = models.CharField(max_length=100, blank=True)
    gender: models.CharField[str, str] = models.CharField(max_length=1, choices=Gender, blank=True)
    birth_date: models.DateField[date | None, date | None] = models.DateField(null=True, blank=True)


class Member(models.Model):
    id: models.BigAutoField[int, int] = models.BigAutoField(primary_key=True)
    number: models.CharField[str, str] = models.CharField(max_length=64, unique=True)
    person: models.OneToOneField[Person, Person] = models.OneToOneField(
        Person, on_delete=models.CASCADE
    )
    revision: models.PositiveBigIntegerField[int, int] = models.PositiveBigIntegerField(default=1)


class Membership(models.Model):
    id: models.BigAutoField[int, int] = models.BigAutoField(primary_key=True)
    member: models.ForeignKey[Member, Member] = models.ForeignKey(
        Member, on_delete=models.CASCADE, related_name="periods"
    )
    start: models.DateField[date, date] = models.DateField()
    notice: models.DateField[date | None, date | None] = models.DateField(null=True, blank=True)
    end: models.DateField[date | None, date | None] = models.DateField(null=True, blank=True)


class Affiliation(models.Model):
    id: models.BigAutoField[int, int] = models.BigAutoField(primary_key=True)
    membership: models.ForeignKey[Membership, Membership] = models.ForeignKey(
        Membership, on_delete=models.CASCADE, related_name="affiliations"
    )
    department: models.ForeignKey[Department, Department] = models.ForeignKey(
        Department, on_delete=models.PROTECT
    )
    start: models.DateField[date, date] = models.DateField()
    end: models.DateField[date | None, date | None] = models.DateField(null=True, blank=True)
    end_at_club_exit: models.BooleanField[bool, bool] = models.BooleanField(default=False)


class NoteField(models.Model):
    id: models.BigAutoField[int, int] = models.BigAutoField(primary_key=True)
    label: models.CharField[str, str] = models.CharField(max_length=100, unique=True)
    restricted: models.BooleanField[bool, bool] = models.BooleanField(default=False)


class MemberNote(models.Model):
    id: models.BigAutoField[int, int] = models.BigAutoField(primary_key=True)
    member: models.ForeignKey[Member, Member] = models.ForeignKey(Member, on_delete=models.CASCADE)
    field: models.ForeignKey[NoteField, NoteField] = models.ForeignKey(
        NoteField, on_delete=models.PROTECT
    )
    text: models.TextField[str, str] = models.TextField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["member", "field"], name="club_membernote_member_field")
        ]


# Explicit whitespace ranges keep the check independent of the database locale.
_NONBLANK_NAME = "[^\t-\r\x1c-\x20\x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]"


class ClubProfile(models.Model):
    id: models.IntegerField[int, int] = models.IntegerField(primary_key=True, default=1)
    name: models.CharField[str, str] = models.CharField(max_length=200, blank=True)
    short_name: models.CharField[str, str] = models.CharField(max_length=100, blank=True)
    fresh_marker: models.BooleanField[bool, bool] = models.BooleanField(default=False)
    logo_png: models.BinaryField[bytes, bytes] = models.BinaryField(default=bytes, blank=True)
    registration_domain: models.CharField[str, str] = models.CharField(
        max_length=253, blank=True, default=""
    )
    registration_revision: models.PositiveBigIntegerField[int, int] = (
        models.PositiveBigIntegerField(default=0)
    )
    demo_key: models.CharField[str, str] = models.CharField(
        max_length=100, default="", blank=True, editable=False
    )
    demo_version: models.CharField[str, str] = models.CharField(
        max_length=100, default="", blank=True, editable=False
    )
    demo_inventory: models.JSONField[dict[str, list[int]], dict[str, list[int]]] = models.JSONField(
        default=dict, blank=True, editable=False
    )

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(pk=1), name="club_clubprofile_singleton"),
            models.CheckConstraint(
                condition=models.Q(fresh_marker=True, name="", short_name="")
                | models.Q(
                    fresh_marker=False, name__regex=_NONBLANK_NAME, short_name__regex=_NONBLANK_NAME
                ),
                name="club_clubprofile_valid_names",
            ),
            models.CheckConstraint(
                condition=models.Q(fresh_marker=False) | models.Q(logo_png=b""),
                name="club_clubprofile_no_marker_logo",
            ),
            models.CheckConstraint(
                condition=models.Q(fresh_marker=False) | models.Q(registration_domain=""),
                name="club_clubprofile_no_marker_registration_domain",
            ),
            models.CheckConstraint(
                condition=models.Q(demo_key="", demo_version="", demo_inventory={})
                | (
                    models.Q(fresh_marker=False, demo_inventory__contains={})
                    & ~models.Q(demo_key="")
                    & ~models.Q(demo_version="")
                    & ~models.Q(demo_inventory={})
                ),
                name="club_clubprofile_demo_provenance",
            ),
        ]


def setup_draft_expiry() -> datetime:
    return timezone.now() + timedelta(minutes=15)


class SetupDraft(models.Model):
    id: models.UUIDField[UUID, UUID] = models.UUIDField(
        primary_key=True, default=uuid4, editable=False
    )
    name: models.CharField[str, str] = models.CharField(max_length=200, blank=True)
    short_name: models.CharField[str, str] = models.CharField(max_length=100, blank=True)
    email: models.EmailField[str, str] = models.EmailField(blank=True)
    actor: models.ForeignKey[User | None, User | None] = models.ForeignKey(
        User, on_delete=models.CASCADE, null=True, blank=True
    )
    actor_id: int | None
    expires_at: models.DateTimeField[datetime, datetime] = models.DateTimeField(
        default=setup_draft_expiry
    )
    approved: models.BooleanField[bool, bool] = models.BooleanField(default=False)
    demo_key: models.CharField[str, str] = models.CharField(
        max_length=100, default="", blank=True, editable=False
    )
    demo_version: models.CharField[str, str] = models.CharField(
        max_length=100, default="", blank=True, editable=False
    )


class InstallationState(StrEnum):
    FRESH = "fresh"
    EXISTING = "existing"
    CONFIGURED = "configured"


def installation_state() -> InstallationState:
    profile = ClubProfile.objects.filter(pk=1).first()
    if profile is None:
        return InstallationState.EXISTING
    if not profile.fresh_marker:
        return InstallationState.CONFIGURED
    if any(model.objects.exists() for model in (User, Person, Department, RosterPerson)):
        return InstallationState.EXISTING
    return InstallationState.FRESH


class ContractPolicy(models.Model):
    id: models.IntegerField[int, int] = models.IntegerField(primary_key=True, default=1)
    enabled: models.BooleanField[bool, bool] = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(pk=1), name="club_contractpolicy_singleton"),
        ]


class Contract(models.Model):
    class Kind(models.TextChoices):
        FAMILY = "family", _("Familienvertrag")
        INDIVIDUAL = "individual", _("Einzelvertrag")

    id: models.BigAutoField[int, int] = models.BigAutoField(primary_key=True)
    kind: models.CharField[str, str] = models.CharField(max_length=10, choices=Kind.choices)
    department: models.ForeignKey[Department | None, Department | None] = models.ForeignKey(
        Department, on_delete=models.PROTECT, null=True, blank=True
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(kind__in=("family", "individual")),
                name="club_contract_valid_kind",
            ),
        ]


class ContractMember(models.Model):
    class Role(models.TextChoices):
        CHILD = "child", _("Kind")
        PARTNER = "partner", _("Partner/Partnerin")
        PARENT = "parent", _("Elternteil")
        UNKNOWN = "unknown", _("Unbekannt")
        INDIVIDUAL = "individual", _("Einzelmitglied")

    id: models.BigAutoField[int, int] = models.BigAutoField(primary_key=True)
    contract: models.ForeignKey[Contract, Contract] = models.ForeignKey(
        Contract, on_delete=models.PROTECT
    )
    member: models.ForeignKey[Member, Member] = models.ForeignKey(Member, on_delete=models.PROTECT)
    role: models.CharField[str, str] = models.CharField(max_length=10, choices=Role.choices)
    start: models.DateField[date, date] = models.DateField()
    end: models.DateField[date | None, date | None] = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    role__in=("child", "partner", "parent", "unknown", "individual")
                ),
                name="club_contractmember_valid_role",
            ),
            models.CheckConstraint(
                condition=models.Q(end__isnull=True) | models.Q(end__gte=models.F("start")),
                name="club_contractmember_valid_dates",
            ),
            models.UniqueConstraint(
                fields=["contract", "member", "start"], name="club_contractmember_unique_start"
            ),
            models.UniqueConstraint(
                fields=["contract", "member"],
                condition=models.Q(end__isnull=True),
                name="club_contractmember_one_open",
            ),
        ]


class PayerAssignment(models.Model):
    id: models.BigAutoField[int, int] = models.BigAutoField(primary_key=True)
    contract: models.ForeignKey[Contract, Contract] = models.ForeignKey(
        Contract, on_delete=models.PROTECT
    )
    person: models.ForeignKey[Person, Person] = models.ForeignKey(Person, on_delete=models.PROTECT)
    start: models.DateField[date, date] = models.DateField()
    end: models.DateField[date | None, date | None] = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(end__isnull=True) | models.Q(end__gte=models.F("start")),
                name="club_payerassignment_valid_dates",
            ),
            models.UniqueConstraint(
                fields=["contract", "start"], name="club_payerassignment_unique_start"
            ),
            models.UniqueConstraint(
                fields=["contract"],
                condition=models.Q(end__isnull=True),
                name="club_payerassignment_one_open",
            ),
        ]


class Mandate(models.Model):
    id: models.BigAutoField[int, int] = models.BigAutoField(primary_key=True)
    payer: models.ForeignKey[PayerAssignment, PayerAssignment] = models.ForeignKey(
        PayerAssignment, on_delete=models.PROTECT
    )
    reference: models.CharField[str, str] = models.CharField(max_length=100, unique=True)
    payer_name: models.CharField[str, str] = models.CharField(max_length=512, editable=False)
    signed: models.DateField[date, date] = models.DateField()
    start: models.DateField[date, date] = models.DateField()
    end: models.DateField[date | None, date | None] = models.DateField(null=True, blank=True)
    revoked: models.BooleanField[bool, bool] = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(signed__lte=models.F("start")),
                name="club_mandate_valid_signature",
            ),
            models.CheckConstraint(
                condition=models.Q(end__isnull=True) | models.Q(end__gte=models.F("start")),
                name="club_mandate_valid_dates",
            ),
            models.CheckConstraint(
                condition=models.Q(revoked=False) | models.Q(end__isnull=False),
                name="club_mandate_revoked_has_end",
            ),
            models.UniqueConstraint(fields=["payer", "start"], name="club_mandate_unique_start"),
            models.UniqueConstraint(
                fields=["payer"], condition=models.Q(end__isnull=True), name="club_mandate_one_open"
            ),
        ]


class TariffVersion(models.Model):
    class Classification(models.TextChoices):
        UNKNOWN = "unknown", _("Ungeklärt")
        ACTIVE = "active", _("Einzel aktiv")
        PASSIVE = "passive", _("Einzel passiv")
        FAMILY = "family", _("Familie")
        OTHER = "other", _("Sonstiger Tarif")

    id: models.BigAutoField[int, int] = models.BigAutoField(primary_key=True)
    name: models.CharField[str, str] = models.CharField(max_length=100)
    classification: models.CharField[str, str] = models.CharField(
        max_length=7, choices=Classification.choices, default=Classification.UNKNOWN
    )
    year: models.PositiveSmallIntegerField[int, int] = models.PositiveSmallIntegerField()
    annual_date: models.DateField[date, date] = models.DateField()
    late_date: models.DateField[date, date] = models.DateField()
    full_amount: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=10, decimal_places=2
    )
    late_amount: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=10, decimal_places=2
    )
    source: models.CharField[str, str] = models.CharField(max_length=200)
    created_by: models.ForeignKey[User, User] = models.ForeignKey(User, on_delete=models.PROTECT)
    created_at: models.DateTimeField[datetime, datetime] = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["name", "year"], name="club_tariffversion_name_year"),
            models.CheckConstraint(
                condition=models.Q(year__range=(1, 9999)), name="club_tariffversion_valid_year"
            ),
            models.CheckConstraint(
                condition=models.Q(late_date__gt=models.F("annual_date")),
                name="club_tariffversion_valid_dates",
            ),
            models.CheckConstraint(
                condition=models.Q(full_amount__gte=0, late_amount__gte=0),
                name="club_tariffversion_nonnegative_amounts",
            ),
            models.CheckConstraint(
                condition=models.Q(name__regex=_NONBLANK_NAME, source__regex=_NONBLANK_NAME),
                name="club_tariffversion_required_text",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    classification__in=("unknown", "active", "passive", "family", "other")
                ),
                name="club_tariffversion_valid_classification",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.year})"


class AgeTarget(models.Model):
    id: models.BigAutoField[int, int] = models.BigAutoField(primary_key=True)
    year: models.PositiveSmallIntegerField[int, int] = models.PositiveSmallIntegerField()
    age: models.PositiveSmallIntegerField[int, int] = models.PositiveSmallIntegerField()
    tariff: models.ForeignKey[TariffVersion, TariffVersion] = models.ForeignKey(
        TariffVersion, on_delete=models.PROTECT
    )
    created_by: models.ForeignKey[User, User] = models.ForeignKey(User, on_delete=models.PROTECT)
    created_at: models.DateTimeField[datetime, datetime] = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["year", "age"], name="club_age_target_year_age"),
            models.CheckConstraint(
                condition=models.Q(age__in=(18, 65)), name="club_age_target_valid_age"
            ),
            models.CheckConstraint(
                condition=models.Q(year__range=(1, 9999)), name="club_age_target_valid_year"
            ),
        ]


class AgeTiming(models.Model):
    class Timing(models.TextChoices):
        NEXT_YEAR = "next_year", _("1. Januar des Folgejahres")
        BIRTHDAY = "birthday", _("Am Geburtstag")

    id: models.IntegerField[int, int] = models.IntegerField(primary_key=True, default=1)
    timing: models.CharField[str, str] = models.CharField(
        max_length=9, choices=Timing.choices, default=Timing.NEXT_YEAR
    )
    child_switch: models.BooleanField[bool, bool] = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(pk=1), name="club_age_timing_singleton"),
            models.CheckConstraint(
                condition=models.Q(timing__in=("next_year", "birthday")),
                name="club_age_timing_valid_timing",
            ),
        ]


class FeeAssignment(models.Model):
    id: models.BigAutoField[int, int] = models.BigAutoField(primary_key=True)
    contract: models.ForeignKey[Contract, Contract] = models.ForeignKey(
        Contract, on_delete=models.PROTECT
    )
    tariff: models.ForeignKey[TariffVersion, TariffVersion] = models.ForeignKey(
        TariffVersion, on_delete=models.PROTECT
    )
    year: models.PositiveSmallIntegerField[int, int] = models.PositiveSmallIntegerField()
    created_by: models.ForeignKey[User, User] = models.ForeignKey(User, on_delete=models.PROTECT)
    created_at: models.DateTimeField[datetime, datetime] = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["contract", "year"], name="club_feeassignment_contract_year"
            ),
            models.CheckConstraint(
                condition=models.Q(year__range=(1, 9999)), name="club_feeassignment_valid_year"
            ),
        ]


class FeeException(models.Model):
    class Kind(models.TextChoices):
        WAIVER = "waiver", _("Erlass")
        HONORARY = "honorary", _("Ehrenmitgliedschaft")
        REDUCTION = "reduction", _("Ermäßigung")
        DEFERRAL = "deferral", _("Stundung")

    id: models.BigAutoField[int, int] = models.BigAutoField(primary_key=True)
    contract: models.ForeignKey[Contract, Contract] = models.ForeignKey(
        Contract, on_delete=models.PROTECT
    )
    start: models.DateField[date, date] = models.DateField()
    end: models.DateField[date, date] = models.DateField()
    kind: models.CharField[str, str] = models.CharField(max_length=10, choices=Kind.choices)
    amount: models.DecimalField[Decimal | None, Decimal | None] = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )
    reason: models.CharField[str, str] = models.CharField(max_length=200)
    created_by: models.ForeignKey[User, User] = models.ForeignKey(User, on_delete=models.PROTECT)
    created_at: models.DateTimeField[datetime, datetime] = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(end__gte=models.F("start")), name="club_feeexception_valid_dates"
            ),
            models.CheckConstraint(
                condition=models.Q(kind__in=("waiver", "honorary", "reduction", "deferral")),
                name="club_feeexception_valid_kind",
            ),
            models.CheckConstraint(
                condition=models.Q(amount__isnull=True) | models.Q(amount__gte=0),
                name="club_feeexception_nonnegative_amount",
            ),
            models.CheckConstraint(
                condition=models.Q(reason__regex=_NONBLANK_NAME),
                name="club_feeexception_required_reason",
            ),
        ]


class CollectionSchedule(models.Model):
    id: models.BigAutoField[int, int] = models.BigAutoField(primary_key=True)
    year: models.PositiveSmallIntegerField[int, int] = models.PositiveSmallIntegerField(unique=True)
    second_date: models.DateField[date, date] = models.DateField()
    allow_other: models.BooleanField[bool, bool] = models.BooleanField(default=False)
    updated_by: models.ForeignKey[User, User] = models.ForeignKey(User, on_delete=models.PROTECT)
    updated_at: models.DateTimeField[datetime, datetime] = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(second_date__year=models.F("year")),
                name="club_collectionschedule_second_date_in_year",
            ),
        ]


class CollectionPlan(models.Model):
    class Method(models.TextChoices):
        SEPA = "sepa", _("Lastschrift")
        OTHER = "other", _("Andere (kein SEPA)")

    id: models.BigAutoField[int, int] = models.BigAutoField(primary_key=True)
    assignment: models.OneToOneField[FeeAssignment, FeeAssignment] = models.OneToOneField(
        FeeAssignment, on_delete=models.PROTECT, related_name="collection_plan"
    )
    method: models.CharField[str, str] = models.CharField(
        max_length=5, choices=Method.choices, default=Method.SEPA
    )
    manual_date: models.DateField[date | None, date | None] = models.DateField(
        null=True, blank=True
    )
    updated_by: models.ForeignKey[User, User] = models.ForeignKey(User, on_delete=models.PROTECT)
    updated_at: models.DateTimeField[datetime, datetime] = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(method__in=("sepa", "other")),
                name="club_collectionplan_valid_method",
            ),
            models.CheckConstraint(
                condition=models.Q(manual_date__isnull=True) | models.Q(method="sepa"),
                name="club_collectionplan_manual_date_requires_sepa",
            ),
        ]


class VoucherProgram(models.Model):
    id: models.BigAutoField[int, int] = models.BigAutoField(primary_key=True)
    name: models.CharField[str, str] = models.CharField(max_length=100)
    issuer: models.CharField[str, str] = models.CharField(max_length=150)
    instructions: models.TextField[str, str] = models.TextField()
    submission_route: models.CharField[str, str] = models.CharField(max_length=200)
    eligibility: models.TextField[str, str] = models.TextField()
    value: models.DecimalField[Decimal, Decimal] = models.DecimalField(
        max_digits=10, decimal_places=2
    )
    expires_on: models.DateField[date, date] = models.DateField()
    deadline: models.DateField[date, date] = models.DateField()
    verified_at: models.DateTimeField[datetime | None, datetime | None] = models.DateTimeField(
        null=True, blank=True
    )
    verified_by: models.ForeignKey[User | None, User | None] = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    created_by: models.ForeignKey[User, User] = models.ForeignKey(User, on_delete=models.PROTECT)
    created_at: models.DateTimeField[datetime, datetime] = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(value__gt=0), name="club_voucherprogram_value_positive"
            ),
            models.UniqueConstraint(
                Lower("issuer"),
                Lower("name"),
                name="club_voucherprogram_identity",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class Voucher(models.Model):
    id: models.BigAutoField[int, int] = models.BigAutoField(primary_key=True)
    program: models.ForeignKey[VoucherProgram, VoucherProgram] = models.ForeignKey(
        VoucherProgram, on_delete=models.PROTECT, related_name="vouchers"
    )
    assignment: models.ForeignKey[FeeAssignment, FeeAssignment] = models.ForeignKey(
        FeeAssignment, on_delete=models.PROTECT, related_name="vouchers"
    )
    member: models.ForeignKey[Member, Member] = models.ForeignKey(
        Member, on_delete=models.PROTECT, related_name="vouchers"
    )
    fingerprint: models.CharField[str, str] = models.CharField(max_length=64)
    created_by: models.ForeignKey[User, User] = models.ForeignKey(User, on_delete=models.PROTECT)
    created_at: models.DateTimeField[datetime, datetime] = models.DateTimeField(auto_now_add=True)
    confirmed_at: models.DateTimeField[datetime | None, datetime | None] = models.DateTimeField(
        null=True, blank=True
    )
    confirmed_by: models.ForeignKey[User | None, User | None] = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    submitted_on: models.DateField[date | None, date | None] = models.DateField(
        null=True, blank=True
    )
    reimbursed_on: models.DateField[date | None, date | None] = models.DateField(
        null=True, blank=True
    )
    rejected_on: models.DateField[date | None, date | None] = models.DateField(
        null=True, blank=True
    )
    submission_reference: models.CharField[str, str] = models.CharField(max_length=100, blank=True)
    submitted_by: models.ForeignKey[User | None, User | None] = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    resolved_by: models.ForeignKey[User | None, User | None] = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["program", "fingerprint"], name="club_voucher_program_fingerprint"
            ),
            models.CheckConstraint(
                condition=models.Q(reimbursed_on__isnull=True) | models.Q(rejected_on__isnull=True),
                name="club_voucher_outcomes_exclusive",
            ),
        ]


class ImportRecord(models.Model):
    id: models.BigAutoField[int, int] = models.BigAutoField(primary_key=True)
    source: models.CharField[str, str] = models.CharField(max_length=100)
    uid: models.CharField[str, str] = models.CharField(max_length=100)
    member: models.OneToOneField[Member, Member] = models.OneToOneField(
        Member, on_delete=models.PROTECT
    )
    payer: models.ForeignKey[Person | None, Person | None] = models.ForeignKey(
        Person, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    coverage: models.TextField[str, str] = models.TextField(blank=True)
    cutover: models.DateField[date, date] = models.DateField()
    fingerprint: models.CharField[str, str] = models.CharField(max_length=64)
    created_by: models.ForeignKey[User, User] = models.ForeignKey(User, on_delete=models.PROTECT)
    created_at: models.DateTimeField[datetime, datetime] = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["source", "uid"], name="club_importrecord_source_uid"),
        ]
