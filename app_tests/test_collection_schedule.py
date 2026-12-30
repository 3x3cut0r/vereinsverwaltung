"""Collection planning acceptance cases B02, B09 and P03 with synthetic data."""

from datetime import date, timedelta
from decimal import Decimal
from functools import partial

import pytest
from django.contrib.auth.models import User
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext

from app_tests.test_fee_calculation import ANNUAL, LATE, YEAR, YEAR_END, assign_tariff
from app_tests.test_fee_calculation import actor as actor
from app_tests.test_fee_calculation import assignment as assignment
from app_tests.test_fee_calculation import membership as membership
from config.club import collection_schedule
from config.club.models import (
    CollectionPlan,
    CollectionSchedule,
    ContractMember,
    FeeAssignment,
    FeeException,
    Mandate,
    PayerAssignment,
)

pytestmark = pytest.mark.django_db

SECOND = date(YEAR, 11, 20)
NEXT_ANNUAL = date(YEAR + 1, 4, 15)
DAY = timedelta(days=1)

evaluate = partial(
    collection_schedule.evaluate,
    covered_until=None,
    coverage_confirmed=True,
    transitions_confirmed=True,
)


@pytest.fixture
def schedule(actor: User) -> CollectionSchedule:
    return CollectionSchedule.objects.create(year=YEAR, second_date=SECOND, updated_by=actor)


@pytest.fixture
def fee(assignment: ContractMember, actor: User, schedule: CollectionSchedule) -> FeeAssignment:
    tariff = assign_tariff(assignment.contract, actor)
    return FeeAssignment.objects.get(tariff=tariff)


@pytest.fixture
def mandate(assignment: ContractMember) -> Mandate:
    start = date(YEAR - 1, 1, 1)
    payer = PayerAssignment.objects.create(
        contract=assignment.contract, person=assignment.member.person, start=start
    )
    return Mandate.objects.create(
        payer=payer,
        reference="TEST-SCHEDULE-01",
        payer_name="Alex Example",
        signed=start,
        start=start,
    )


def test_schedule_and_plan_are_unique(fee: FeeAssignment, schedule: CollectionSchedule) -> None:
    assert schedule.allow_other is False
    with pytest.raises(IntegrityError), transaction.atomic():
        CollectionSchedule.objects.create(
            year=fee.year, second_date=SECOND + DAY, updated_by=schedule.updated_by
        )

    plan = CollectionPlan.objects.create(
        assignment=fee, method="sepa", updated_by=schedule.updated_by
    )
    assert plan.manual_date is None
    with pytest.raises(IntegrityError), transaction.atomic():
        CollectionPlan.objects.create(assignment=fee, method="other", updated_by=plan.updated_by)


@pytest.mark.parametrize(
    ("start", "target", "amount"),
    [
        pytest.param(date(YEAR - 1, 1, 1), ANNUAL, "70.00", id="existing"),
        pytest.param(ANNUAL, ANNUAL, "70.00", id="annual-day"),
        pytest.param(ANNUAL + DAY, SECOND, "70.00", id="after-annual"),
        pytest.param(LATE - DAY, SECOND, "70.00", id="before-late-rate"),
        pytest.param(LATE, SECOND, "35.00", id="late-rate-start"),
        pytest.param(SECOND, SECOND, "35.00", id="second-day"),
    ],
)
def test_b02_auto_dates_and_tariff_boundaries(
    fee: FeeAssignment,
    assignment: ContractMember,
    mandate: Mandate,
    start: date,
    target: date,
    amount: str,
) -> None:
    assignment.start = start
    assignment.save(update_fields=["start"])

    result = evaluate(fee)

    assert isinstance(result.amount, Decimal)
    assert result.status == "planned"
    assert (result.amount, result.collection_date) == (Decimal(amount), target)
    assert isinstance(result.late, bool)
    if target == ANNUAL:
        assert result.late is False


def test_b09_after_second_manual_follow_up_stays_separate_from_next_annual_fee(
    fee: FeeAssignment, assignment: ContractMember, mandate: Mandate, actor: User
) -> None:
    assignment.start = SECOND + DAY
    assignment.save(update_fields=["start"])
    next_year = YEAR + 1
    CollectionSchedule.objects.create(
        year=next_year, second_date=SECOND.replace(year=next_year), updated_by=actor
    )
    next_tariff = assign_tariff(fee.contract, actor, year=next_year, full="81.25")
    next_fee = FeeAssignment.objects.get(tariff=next_tariff)
    manual = date(next_year, 1, 10)

    with CaptureQueriesContext(connection) as queries:
        pending = evaluate(fee)
        selected = evaluate(fee, manual_date=manual)
        regular = evaluate(next_fee)
        repeated = evaluate(fee)

    assert pending.status == "follow_up"
    assert (pending.amount, pending.collection_date) == (Decimal("35.00"), None)
    assert pending.late is True
    assert pending.reason
    assert selected.status == regular.status == "planned"
    assert (selected.amount, selected.collection_date) == (Decimal("35.00"), manual)
    assert (regular.amount, regular.collection_date) == (Decimal("81.25"), NEXT_ANNUAL)
    assert repeated.status == pending.status
    assert (repeated.amount, repeated.collection_date) == (pending.amount, pending.collection_date)
    assert not [
        query["sql"]
        for query in queries
        if query["sql"].lstrip().upper().startswith(("INSERT ", "UPDATE ", "DELETE ", "TRUNCATE "))
    ]


def test_reentry_after_previous_year_gap_requires_review_and_is_late(
    fee: FeeAssignment, assignment: ContractMember, mandate: Mandate
) -> None:
    assignment.start = date(YEAR - 1, 1, 1)
    assignment.end = date(YEAR - 1, 12, 30)
    assignment.save(update_fields=["start", "end"])
    reentry = SECOND + DAY
    ContractMember.objects.create(
        contract=assignment.contract, member=assignment.member, role=assignment.role, start=reentry
    )

    for result in (evaluate(fee), evaluate(fee, manual_date=reentry + DAY)):
        assert (result.status, result.amount, result.collection_date) == ("review", None, None)
        assert result.late is True


def test_manual_date_is_allowed_despite_stale_second_date(
    fee: FeeAssignment, schedule: CollectionSchedule, mandate: Mandate
) -> None:
    schedule.second_date = ANNUAL
    schedule.save(update_fields=["second_date"])
    manual = SECOND + DAY

    automatic = evaluate(fee)
    assert (automatic.status, automatic.collection_date) == ("review", None)
    selected = evaluate(fee, manual_date=manual)
    assert (selected.status, selected.amount, selected.collection_date) == (
        "planned",
        Decimal("70.00"),
        manual,
    )


@pytest.mark.parametrize(
    ("offset", "status"), [(-DAY, "review"), (timedelta(0), "planned"), (DAY, "planned")]
)
def test_manual_date_cannot_precede_effective_date(
    fee: FeeAssignment, assignment: ContractMember, mandate: Mandate, offset: timedelta, status: str
) -> None:
    assignment.start = ANNUAL + DAY
    assignment.save(update_fields=["start"])
    target = assignment.start + offset

    result = evaluate(fee, manual_date=target)

    assert result.status == status
    if status == "planned":
        assert (result.amount, result.collection_date) == (Decimal("70.00"), target)
    else:
        assert result.reason


def test_p03_mandate_must_be_valid_on_the_collection_day(
    fee: FeeAssignment, assignment: ContractMember, mandate: Mandate
) -> None:
    assignment.start = LATE
    assignment.save(update_fields=["start"])
    mandate.end = SECOND - DAY
    mandate.save(update_fields=["end"])

    blocked = evaluate(fee)
    assert blocked.status == "review"
    assert blocked.reason
    allowed = evaluate(fee, manual_date=mandate.end)
    assert allowed.status == "planned"
    assert (allowed.amount, allowed.collection_date) == (Decimal("35.00"), mandate.end)
    assert evaluate(fee, manual_date=SECOND).status == "review"


def test_p03_positive_due_without_any_mandate_requires_review(fee: FeeAssignment) -> None:
    result = evaluate(fee)

    assert result.status == "review"
    assert result.reason


@pytest.mark.parametrize("blocker", ["waiver", "covered", "deferral"])
def test_p03_non_collectible_fees_are_excluded(
    fee: FeeAssignment, actor: User, mandate: Mandate, blocker: str
) -> None:
    covered_until = YEAR_END if blocker == "covered" else None
    if blocker != "covered":
        FeeException.objects.create(
            contract=fee.contract,
            start=ANNUAL,
            end=YEAR_END,
            kind=blocker,
            reason="Synthetic approved exception",
            created_by=actor,
        )

    result = evaluate(fee, covered_until=covered_until)

    assert (result.status, result.collection_date) == ("excluded", None)
    assert result.reason


@pytest.mark.parametrize("allow_other", [False, True])
def test_other_method_never_enters_sepa_plan(
    fee: FeeAssignment, schedule: CollectionSchedule, mandate: Mandate, allow_other: bool
) -> None:
    schedule.allow_other = allow_other
    schedule.save(update_fields=["allow_other"])

    result = evaluate(fee, method="other", manual_date=ANNUAL)

    assert (result.status, result.collection_date) == ("excluded", None)
    assert result.reason


@pytest.mark.parametrize("unconfirmed", ["coverage_confirmed", "transitions_confirmed"])
def test_manual_date_does_not_bypass_confirmation(
    fee: FeeAssignment, mandate: Mandate, unconfirmed: str
) -> None:
    result = evaluate(
        fee,
        manual_date=ANNUAL,
        coverage_confirmed=unconfirmed != "coverage_confirmed",
        transitions_confirmed=unconfirmed != "transitions_confirmed",
    )

    assert result.status == "review"
    assert result.reason
