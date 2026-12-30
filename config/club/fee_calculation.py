"""Read-only annual fee previews for explicitly assigned contract tariffs."""

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import Literal

from django.db.models import Count, Exists, OuterRef, Q, QuerySet, Sum
from django.utils.translation import gettext as _

from .models import (
    Contract,
    ContractMember,
    FeeAssignment,
    FeeException,
    Membership,
    TariffVersion,
    Voucher,
)

type FeeStatus = Literal["due", "covered", "review", "exempt", "deferred"]

ZERO = Decimal("0.00")


@dataclass(frozen=True, slots=True)
class FeeResult:
    status: FeeStatus
    amount: Decimal | None
    effective_date: date | None
    tariff: TariffVersion | None
    reason: str
    credit: Decimal = ZERO
    gross: Decimal | None = None


def confirmed_vouchers() -> QuerySet[Voucher]:
    return Voucher.objects.filter(
        confirmed_at__isnull=False,
        confirmed_by__isnull=False,
        program__verified_at__isnull=False,
        program__verified_by__isnull=False,
    )


def voucher_credits(assignment_id: int | None = None) -> dict[int, Decimal | None]:
    """Return confirmed totals by fee assignment, or None for stale eligibility."""
    year = OuterRef("assignment__year")
    open_or_overlapping = Q(end__isnull=True) | Q(end__year__gte=year)
    contract_members = ContractMember.objects.filter(
        open_or_overlapping,
        contract_id=OuterRef("assignment__contract_id"),
        member_id=OuterRef("member_id"),
        start__year__lte=year,
    ).exclude(role=ContractMember.Role.UNKNOWN)
    memberships = Membership.objects.filter(
        open_or_overlapping, member_id=OuterRef("member_id"), start__year__lte=year
    )
    vouchers = confirmed_vouchers()
    if assignment_id is not None:
        vouchers = vouchers.filter(assignment_id=assignment_id)
    totals = vouchers.values("assignment_id").annotate(
        total=Sum("program__value"),
        stale=Count("pk", filter=~Exists(contract_members) | ~Exists(memberships)),
    )
    return {
        key: None if stale else total
        for key, total, stale in totals.values_list("assignment_id", "total", "stale")
    }


def apply_credit(result: FeeResult, credit: Decimal | None) -> FeeResult:
    if result.amount is None:
        return result
    if credit is None:
        return _review(
            _("Die Gutscheinberechtigung passt nicht mehr zum Beitragsjahr. Bitte prüfen."),
            result.effective_date,
            result.tariff,
        )
    if not credit or result.status not in {"due", "deferred"}:
        return result
    remaining = result.amount - credit
    credited = replace(result, amount=remaining, gross=result.amount, credit=credit)
    if remaining < ZERO:
        return replace(
            credited,
            status="review",
            amount=None,
            reason=_("Guthaben übersteigt den Beitrag. Bitte prüfen, keine Auszahlung."),
        )
    if not remaining:
        return replace(credited, status="exempt", reason=_("Durch Gutschein vollständig gedeckt."))
    if result.status == "deferred":
        return credited
    return replace(credited, reason=_("Restbeitrag nach bestätigter Gutschrift."))


def _review(
    reason: str, effective_date: date | None = None, tariff: TariffVersion | None = None
) -> FeeResult:
    return FeeResult("review", None, effective_date, tariff, reason)


def _eligibility_issue(contract: Contract, effective_date: date) -> str | None:
    active_end = Q(end__isnull=True) | Q(end__gte=effective_date)
    assignments = list(
        ContractMember.objects.filter(
            active_end, contract=contract, start__lte=effective_date
        ).values_list("member_id", "role")
    )
    if not assignments:
        return _("Am maßgeblichen Datum ist kein Vertragsmitglied zugeordnet.")

    role = ContractMember.Role
    if contract.kind == Contract.Kind.INDIVIDUAL:
        valid_roles = len(assignments) == 1 and assignments[0][1] == role.INDIVIDUAL
    elif contract.kind == Contract.Kind.FAMILY:
        valid_roles = all(
            member_role in {role.CHILD, role.PARENT, role.PARTNER} for _, member_role in assignments
        )
    else:
        valid_roles = False
    member_ids = {member_id for member_id, _ in assignments}
    if not valid_roles or len(member_ids) != len(assignments):
        return _("Die aktiven Vertragsrollen sind unklar oder widersprüchlich.")

    memberships = list(
        Membership.objects.filter(
            active_end, member_id__in=member_ids, start__lte=effective_date
        ).values_list("member_id", flat=True)
    )
    if len(memberships) != len(member_ids) or set(memberships) != member_ids:
        return _("Die aktiven Vereinsmitgliedschaften passen nicht eindeutig zum Vertrag.")
    return None


def apply_rate(
    tariff: TariffVersion, effective_date: date, exceptions: list[FeeException]
) -> FeeResult:
    rate = tariff.late_amount if effective_date >= tariff.late_date else tariff.full_amount
    if not exceptions:
        status: FeeStatus = "exempt" if rate == ZERO else "due"
        return FeeResult(status, rate, effective_date, tariff, _("Betrag gemäß Tarif."))
    if len(exceptions) != 1:
        return _review(_("Beitragsausnahmen überschneiden sich."), effective_date, tariff)

    exception = exceptions[0]
    kind = FeeException.Kind
    amount = exception.amount
    if not exception.reason.strip():
        return _review(_("Die Begründung der Beitragsausnahme fehlt."), effective_date, tariff)
    if exception.kind == kind.REDUCTION:
        if amount is not None and amount.is_finite() and ZERO <= amount <= rate:
            status = "exempt" if amount == ZERO else "due"
            return FeeResult(status, amount, effective_date, tariff, _("Ermäßigter Beitrag."))
        return _review(
            _("Der ermäßigte Beitrag fehlt, ist ungültig oder übersteigt den Tarifbetrag."),
            effective_date,
            tariff,
        )
    if amount is None:
        if exception.kind == kind.WAIVER:
            return FeeResult("exempt", ZERO, effective_date, tariff, _("Der Beitrag ist erlassen."))
        if exception.kind == kind.HONORARY:
            return FeeResult(
                "exempt", ZERO, effective_date, tariff, _("Ehrenmitgliedschaft: beitragsfrei.")
            )
        if exception.kind == kind.DEFERRAL:
            return FeeResult("deferred", rate, effective_date, tariff, _("Beitrag gestundet."))
    return _review(_("Die Beitragsausnahme ist widersprüchlich."), effective_date, tariff)


def calculate_fee(
    contract: Contract,
    year: int,
    *,
    entry: date | None,
    covered_until: date | None,
    coverage_confirmed: bool,
    transitions_confirmed: bool,
) -> FeeResult:
    """A blank coverage date means no prior coverage only after confirmation."""
    if not date.min.year <= year <= date.max.year:
        return _review(_("Das Beitragsjahr ist ungültig."))
    if entry is not None and entry.year != year:
        return _review(_("Das Eintrittsdatum liegt nicht im Beitragsjahr."))
    if contract.pk is None:
        return _review(_("Der Vertrag ist nicht gespeichert."))
    try:
        assignment = FeeAssignment.objects.select_related("tariff").get(
            contract=contract, year=year
        )
    except FeeAssignment.DoesNotExist:
        return _review(_("Für dieses Vertragsjahr ist kein Tarif zugeordnet."))
    except FeeAssignment.MultipleObjectsReturned:
        return _review(_("Für dieses Vertragsjahr sind mehrere Tarife zugeordnet."))
    tariff = assignment.tariff
    if (
        tariff.year != year
        or tariff.annual_date.year != year
        or tariff.late_date.year != year
        or tariff.late_date <= tariff.annual_date
        or not all(
            amount.is_finite() and amount >= ZERO
            for amount in (tariff.full_amount, tariff.late_amount)
        )
    ):
        return _review(_("Die Angaben zum Tarif sind widersprüchlich."), tariff=tariff)

    effective_date = max(tariff.annual_date, entry) if entry is not None else tariff.annual_date
    if not transitions_confirmed:
        return _review(_("Vertrags- oder Tarifwechsel sind noch unklar."), effective_date, tariff)
    if issue := _eligibility_issue(contract, effective_date):
        return _review(issue, effective_date, tariff)
    if entry is not None:
        first_start = (
            ContractMember.objects.filter(contract=contract)
            .order_by("start")
            .values_list("start", flat=True)
            .first()
        )
        if entry != first_start:
            return _review(
                _("Das Eintrittsdatum passt nicht zum Vertragsbeginn."), effective_date, tariff
            )

    if not coverage_confirmed:
        return _review(_("Die Beitragsdeckung ist nicht bestätigt."), effective_date, tariff)
    if covered_until is not None:
        if covered_until >= date(year, 12, 31):
            return FeeResult(
                "covered",
                ZERO,
                effective_date,
                tariff,
                _("Das Beitragsjahr ist vollständig abgedeckt."),
            )
        if covered_until.year == year:
            return _review(
                _("Das Beitragsjahr ist nur teilweise abgedeckt."), effective_date, tariff
            )

    exceptions = list(
        FeeException.objects.filter(
            contract=contract, start__lte=effective_date, end__gte=effective_date
        )[:2]
    )
    result = apply_rate(tariff, effective_date, exceptions)
    return apply_credit(result, voucher_credits(assignment.pk).get(assignment.pk, ZERO))
