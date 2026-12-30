"""V01 voucher credit and T05a collection planning with synthetic data."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from app_tests.test_collection_schedule import evaluate
from app_tests.test_collection_schedule import fee as fee
from app_tests.test_collection_schedule import mandate as mandate
from app_tests.test_collection_schedule import schedule as schedule
from app_tests.test_fee_calculation import ANNUAL, START, YEAR_END, assign_tariff, preview
from app_tests.test_fee_calculation import actor as actor
from app_tests.test_fee_calculation import assignment as assignment
from app_tests.test_fee_calculation import membership as membership
from config.club.collections import _calendar
from config.club.models import (
    CollectionSchedule,
    Contract,
    ContractMember,
    FeeAssignment,
    FeeException,
    Mandate,
    Member,
    Membership,
    Person,
    Voucher,
    VoucherProgram,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def voucher(fee: FeeAssignment, assignment: ContractMember, actor: User) -> Voucher:
    today = timezone.localdate()
    now = timezone.now()
    program = VoucherProgram.objects.create(
        name="Synthetic sports voucher program",
        issuer="Example Sports Office",
        instructions="File the voucher manually.",
        submission_route="Manual submission",
        eligibility="Synthetic test member is eligible.",
        value=Decimal("40.00"),
        expires_on=today + timedelta(days=30),
        deadline=today + timedelta(days=60),
        verified_at=now,
        verified_by=actor,
        created_by=actor,
    )
    return Voucher.objects.create(
        program=program,
        assignment=fee,
        member=assignment.member,
        fingerprint="ab" * 32,
        created_by=actor,
        confirmed_at=now,
        confirmed_by=actor,
        submitted_on=None,
        reimbursed_on=None,
        rejected_on=None,
    )


def test_v01_confirmed_credit_applies_after_fee_reduction(
    fee: FeeAssignment, voucher: Voucher, actor: User
) -> None:
    fee.tariff.full_amount = Decimal("90.00")
    fee.tariff.save(update_fields=["full_amount"])
    FeeException.objects.create(
        contract=fee.contract,
        start=ANNUAL,
        end=YEAR_END,
        kind=FeeException.Kind.REDUCTION,
        amount=Decimal("70.00"),
        reason="Synthetic approved reduction",
        created_by=actor,
    )

    result = preview(fee.contract, fee.year)

    assert result.status == "due"
    assert isinstance(result.credit, Decimal)
    assert result.credit == Decimal("40.00")
    assert result.amount == Decimal("30.00")


def test_v01_unconfirmed_voucher_does_not_reduce_fee(fee: FeeAssignment, voucher: Voucher) -> None:
    voucher.confirmed_at = voucher.confirmed_by = None
    voucher.save(update_fields=["confirmed_at", "confirmed_by"])

    result = preview(fee.contract, fee.year)

    assert result.amount == Decimal("70.00")


@pytest.mark.parametrize("surface", ["fee", "collection", "calendar"])
@pytest.mark.parametrize("expired_period", ["contract", "membership", None])
def test_v01_confirmed_voucher_checks_family_eligibility_in_the_fee_year(
    fee: FeeAssignment,
    assignment: ContractMember,
    membership: Membership,
    voucher: Voucher,
    mandate: Mandate,
    schedule: CollectionSchedule,
    expired_period: str | None,
    surface: str,
) -> None:
    fee.contract.kind = Contract.Kind.FAMILY
    fee.contract.save(update_fields=["kind"])
    previous_year = START.replace(year=START.year - 1)
    before_year = START - timedelta(days=1)
    assignment.role = ContractMember.Role.CHILD
    assignment.start = previous_year
    assignment.end = before_year if expired_period == "contract" else START
    assignment.save(update_fields=["role", "start", "end"])
    membership.start = previous_year
    membership.end = before_year if expired_period == "membership" else START
    membership.save(update_fields=["start", "end"])
    person = Person.objects.create(first_name="Sam", last_name="Example")
    member = Member.objects.create(number="TEST-FEE-02", person=person)
    Membership.objects.create(member=member, start=previous_year)
    ContractMember.objects.create(
        contract=fee.contract, member=member, role=ContractMember.Role.PARENT, start=previous_year
    )

    amount = None if expired_period else Decimal("30.00")
    target = None if expired_period else ANNUAL
    if surface == "fee":
        result = preview(fee.contract, fee.year)
        assert (result.status, result.amount) == ("review" if expired_period else "due", amount)
    elif surface == "collection":
        collection = evaluate(fee)
        assert (collection.status, collection.amount, collection.collection_date) == (
            "review" if expired_period else "planned",
            amount,
            target,
        )
    else:
        regular, follow_up, other = _calendar({fee.year: schedule})
        assert not follow_up and not other
        (row,) = regular
        assert (row.assignment.pk, row.needs_review, row.target) == (
            fee.pk,
            bool(expired_period),
            target,
        )
        if expired_period:
            assert row.reason


def test_v01_calendar_query_count_does_not_scale_with_voucher_rows(
    fee: FeeAssignment, voucher: Voucher, schedule: CollectionSchedule, actor: User
) -> None:
    schedules = {fee.year: schedule}
    with CaptureQueriesContext(connection) as one_row:
        regular, _, _ = _calendar(schedules)
    assert len(regular) == 1

    tariff = assign_tariff(fee.contract, actor, year=fee.year + 1)
    next_fee = FeeAssignment.objects.get(tariff=tariff)
    Voucher.objects.create(
        assignment=next_fee,
        member=voucher.member,
        program=voucher.program,
        fingerprint="cd" * 32,
        created_by=actor,
        confirmed_at=voucher.confirmed_at,
        confirmed_by=actor,
    )
    with CaptureQueriesContext(connection) as two_rows:
        regular, _, _ = _calendar(schedules)
    assert len(regular) == 2
    assert len(two_rows) == len(one_row)


@pytest.mark.parametrize(
    ("value", "fee_status", "amount", "collection_status", "target"),
    [
        pytest.param("40.00", "due", Decimal("30.00"), "planned", ANNUAL, id="partial"),
        pytest.param("70.00", "exempt", Decimal("0.00"), "excluded", None, id="full"),
        pytest.param("71.00", "review", None, "review", None, id="excess"),
    ],
)
def test_v01_credit_amount_and_t05a_collection_target(
    fee: FeeAssignment,
    voucher: Voucher,
    mandate: Mandate,
    value: str,
    fee_status: str,
    amount: Decimal | None,
    collection_status: str,
    target: date | None,
) -> None:
    voucher.program.value = Decimal(value)
    voucher.program.save(update_fields=["value"])

    with CaptureQueriesContext(connection) as queries:
        result = preview(fee.contract, fee.year)
        collection = evaluate(fee)

    assert (result.status, result.amount) == (fee_status, amount)
    assert (collection.status, collection.amount, collection.collection_date) == (
        collection_status,
        amount,
        target,
    )
    assert not [
        query["sql"]
        for query in queries
        if query["sql"].lstrip().upper().startswith(("INSERT ", "UPDATE ", "DELETE ", "TRUNCATE "))
    ]


def test_v01_confirmed_credit_does_not_lift_deferral(
    fee: FeeAssignment, voucher: Voucher, actor: User
) -> None:
    FeeException.objects.create(
        contract=fee.contract,
        start=ANNUAL,
        end=YEAR_END,
        kind=FeeException.Kind.DEFERRAL,
        reason="Synthetic approved deferral",
        created_by=actor,
    )

    result = preview(fee.contract, fee.year)

    assert result.status == "deferred"
    assert result.amount == Decimal("30.00")


@pytest.mark.parametrize("kind", [FeeException.Kind.WAIVER, FeeException.Kind.HONORARY])
def test_v01_confirmed_credit_is_not_applied_to_an_exempt_fee(
    fee: FeeAssignment, voucher: Voucher, actor: User, kind: str
) -> None:
    FeeException.objects.create(
        contract=fee.contract,
        start=ANNUAL,
        end=YEAR_END,
        kind=kind,
        reason="Synthetic approved exemption",
        created_by=actor,
    )

    result = preview(fee.contract, fee.year)

    assert (result.status, result.amount, result.credit) == (
        "exempt",
        Decimal("0.00"),
        Decimal("0.00"),
    )


@pytest.mark.parametrize("outcome", ["reimbursed_on", "rejected_on"], ids=["paid", "rejected"])
def test_v01_reimbursement_outcome_does_not_change_member_credit(
    fee: FeeAssignment, voucher: Voucher, outcome: str
) -> None:
    today = timezone.localdate()
    voucher.submitted_on = today
    setattr(voucher, outcome, today)
    voucher.save(update_fields=["submitted_on", outcome])

    result = preview(fee.contract, fee.year)

    assert result.credit == Decimal("40.00")
    assert result.amount == Decimal("30.00")
