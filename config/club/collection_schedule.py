"""Read-only SEPA collection planning for assigned annual fees."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from django.db.models import Q
from django.utils.translation import gettext as _

from .contract_history import current_mandate
from .fee_calculation import calculate_fee
from .models import CollectionPlan, CollectionSchedule, ContractMember, FeeAssignment

type CollectionStatus = Literal["planned", "follow_up", "review", "excluded"]


@dataclass(frozen=True, slots=True)
class CollectionResult:
    status: CollectionStatus
    amount: Decimal | None
    collection_date: date | None
    late: bool
    reason: str


def _invalid_second(assignment: FeeAssignment, second_date: date) -> bool:
    return second_date.year != assignment.year or second_date <= assignment.tariff.annual_date


def route_date(
    assignment: FeeAssignment, first_start: date | None, second_date: date | None
) -> tuple[date | None, bool]:
    """Route using the earliest start among assignments overlapping the fee year."""
    if first_start is None or first_start.year > assignment.year:
        return None, False
    if second_date is not None and _invalid_second(assignment, second_date):
        return None, False

    annual_date = assignment.tariff.annual_date
    if first_start <= annual_date:
        return annual_date, False
    if second_date is None:
        return None, False
    if first_start <= second_date:
        return second_date, False
    return None, True


def evaluate(
    assignment: FeeAssignment,
    *,
    covered_until: date | None,
    coverage_confirmed: bool,
    transitions_confirmed: bool,
    method: str = CollectionPlan.Method.SEPA,
    manual_date: date | None = None,
) -> CollectionResult:
    """Preview a collection date without saving a plan or initiating a debit."""
    if method != CollectionPlan.Method.SEPA:
        return CollectionResult(
            "excluded", None, None, False, _("Die Zahlungsart ist keine SEPA-Lastschrift.")
        )

    contract = assignment.contract
    year = assignment.year
    year_start = (
        ContractMember.objects.filter(
            Q(end__isnull=True) | Q(end__gte=date(year, 1, 1)),
            contract=contract,
            start__lte=date(year, 12, 31),
        )
        .order_by("start")
        .values_list("start", flat=True)
        .first()
    )
    second_date = (
        CollectionSchedule.objects.filter(year=year).values_list("second_date", flat=True).first()
    )
    target, late = route_date(assignment, year_start, second_date)

    fee = calculate_fee(
        contract,
        year,
        entry=year_start if year_start and year_start.year == year else None,
        covered_until=covered_until,
        coverage_confirmed=coverage_confirmed,
        transitions_confirmed=transitions_confirmed,
    )
    amount = fee.amount
    if fee.status == "review":
        return CollectionResult("review", amount, None, late, fee.reason)
    if fee.status != "due" or amount is None or amount <= 0:
        return CollectionResult("excluded", amount, None, False, fee.reason)

    if manual_date is not None:
        if fee.effective_date is None or manual_date < fee.effective_date:
            return CollectionResult(
                "review",
                amount,
                None,
                late,
                _("Der manuelle Termin darf nicht vor dem maßgeblichen Beitragsdatum liegen."),
            )
        target = manual_date
    elif second_date is not None and _invalid_second(assignment, second_date):
        return CollectionResult(
            "review",
            amount,
            None,
            False,
            _("Der zweite Termin muss im Beitragsjahr nach dem Jahreslauf liegen."),
        )
    if target is None:
        if late:
            return CollectionResult(
                "follow_up",
                amount,
                None,
                True,
                _("Eintritt nach dem zweiten Einzugstermin: Bitte einen manuellen Termin wählen."),
            )
        return CollectionResult(
            "review", amount, None, False, _("Der zweite Einzugstermin ist nicht festgelegt.")
        )
    if current_mandate(contract, target) is None:
        return CollectionResult(
            "review", amount, None, late, _("Am Einzugstermin liegt kein gültiges Mandat vor.")
        )
    return CollectionResult("planned", amount, target, late, fee.reason)
