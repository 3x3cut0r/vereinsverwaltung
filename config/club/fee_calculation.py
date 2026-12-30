"""Read-only annual fee previews for explicitly assigned contract tariffs."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from django.db.models import Q
from django.utils.translation import gettext as _

from .models import Contract, ContractMember, FeeAssignment, FeeException, Membership, TariffVersion

type FeeStatus = Literal["due", "covered", "review", "exempt", "deferred"]

ZERO = Decimal("0.00")


@dataclass(frozen=True, slots=True)
class FeeResult:
    status: FeeStatus
    amount: Decimal | None
    effective_date: date | None
    tariff: TariffVersion | None
    reason: str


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


def _apply_exception(
    contract: Contract, tariff: TariffVersion, effective_date: date, rate: Decimal
) -> FeeResult:
    exceptions = list(
        FeeException.objects.filter(
            contract=contract, start__lte=effective_date, end__gte=effective_date
        )[:2]
    )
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

    rate = tariff.late_amount if effective_date >= tariff.late_date else tariff.full_amount
    return _apply_exception(contract, tariff, effective_date, rate)
