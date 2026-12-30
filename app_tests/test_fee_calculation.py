"""Fee preview acceptance cases B01–B06, using synthetic data only."""

from datetime import date
from decimal import Decimal
from functools import partial

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext

from config.club import fee_calculation
from config.club.models import (
    Affiliation,
    Contract,
    ContractMember,
    Department,
    FeeAssignment,
    FeeException,
    Member,
    Membership,
    Person,
    TariffVersion,
)

pytestmark = pytest.mark.django_db

YEAR = 2026
START = date(YEAR, 1, 1)
ANNUAL = date(YEAR, 4, 15)
LATE = date(YEAR, 7, 1)
YEAR_END = date(YEAR, 12, 31)

preview = partial(
    fee_calculation.calculate_fee,
    entry=None,
    covered_until=None,
    coverage_confirmed=True,
    transitions_confirmed=True,
)


@pytest.fixture
def actor() -> User:
    return User.objects.create_user(username="test-fee-preview")


@pytest.fixture
def membership() -> Membership:
    person = Person.objects.create(first_name="Alex", last_name="Example")
    member = Member.objects.create(number="TEST-FEE-01", person=person)
    return Membership.objects.create(member=member, start=START)


@pytest.fixture
def assignment(membership: Membership) -> ContractMember:
    contract = Contract.objects.create(kind=Contract.Kind.INDIVIDUAL)
    return ContractMember.objects.create(
        contract=contract,
        member=membership.member,
        role=ContractMember.Role.INDIVIDUAL,
        start=START,
    )


def assign_tariff(
    contract: Contract,
    actor: User,
    *,
    year: int = YEAR,
    name: str = "Active",
    full: str = "70.00",
    late: str = "35.00",
    annual_date: date | None = None,
    late_date: date | None = None,
) -> TariffVersion:
    tariff = TariffVersion.objects.create(
        name=name,
        year=year,
        annual_date=annual_date or date(year, 4, 15),
        late_date=late_date or date(year, 7, 1),
        full_amount=Decimal(full),
        late_amount=Decimal(late),
        source="Synthetic tariff decision",
        created_by=actor,
    )
    FeeAssignment.objects.create(contract=contract, tariff=tariff, year=year, created_by=actor)
    return tariff


@pytest.mark.parametrize(
    ("name", "full", "late"),
    [
        ("Youth", "30.00", "15.00"),
        ("Active", "70.00", "35.00"),
        ("Family", "100.00", "50.00"),
        ("Passive", "40.00", "20.00"),
        ("Age 65", "40.00", "20.00"),
        ("Honorary", "0.00", "0.00"),
    ],
)
def test_b01_reference_tariff_columns_on_june_30_and_july_1(
    assignment: ContractMember, actor: User, name: str, full: str, late: str
) -> None:
    contract = assignment.contract
    if name == "Family":
        contract.kind = Contract.Kind.FAMILY
        contract.save(update_fields=["kind"])
        assignment.role = ContractMember.Role.PARENT
        assignment.save(update_fields=["role"])
    tariff = assign_tariff(contract, actor, name=name, full=full, late=late)

    for entry, expected in ((date(YEAR, 6, 30), full), (LATE, late)):
        assignment.start = entry
        assignment.save(update_fields=["start"])
        result = preview(contract, YEAR, entry=entry)
        assert isinstance(result.amount, Decimal)
        assert (result.amount, result.effective_date, result.tariff) == (
            Decimal(expected),
            entry,
            tariff,
        )
        if result.amount > 0:
            assert result.status == "due"


def test_later_family_member_does_not_restart_the_contract(actor: User) -> None:
    contract = Contract.objects.create(kind=Contract.Kind.FAMILY)
    assign_tariff(contract, actor, name="Family", full="100.00", late="50.00")
    for role, start in (("parent", START), ("child", LATE)):
        person = Person.objects.create(first_name=role, last_name="Example")
        member = Member.objects.create(number=role, person=person)
        Membership.objects.create(member=member, start=start)
        ContractMember.objects.create(contract=contract, member=member, role=role, start=start)
    result = preview(contract, YEAR, entry=LATE)
    assert result.status == "review" and result.amount is None
    assert preview(contract, YEAR).amount == Decimal("100.00")


@pytest.mark.parametrize(
    ("entry", "effective", "expected"),
    [
        (None, ANNUAL, "81.25"),
        (date(YEAR, 3, 10), ANNUAL, "81.25"),
        (ANNUAL, ANNUAL, "81.25"),
        (date(YEAR, 4, 16), date(YEAR, 4, 16), "81.25"),
        (LATE, LATE, "81.25"),
        (date(YEAR, 7, 2), date(YEAR, 7, 2), "32.10"),
        (date(YEAR, 12, 2), date(YEAR, 12, 2), "32.10"),
    ],
)
def test_b02_entry_uses_effective_date_and_configured_rates(
    assignment: ContractMember, actor: User, entry: date | None, effective: date, expected: str
) -> None:
    tariff = assign_tariff(
        assignment.contract, actor, full="81.25", late="32.10", late_date=date(YEAR, 7, 2)
    )
    if entry is not None:
        assignment.start = entry
        assignment.save(update_fields=["start"])

    result = preview(assignment.contract, YEAR, entry=entry)

    assert result.status == "due"
    assert isinstance(result.amount, Decimal)
    assert (result.amount, result.effective_date, result.tariff) == (
        Decimal(expected),
        effective,
        tariff,
    )


@pytest.mark.parametrize(
    ("year", "annual", "prior_name", "prior_full", "name", "full"),
    [
        pytest.param(YEAR, ANNUAL, "Youth", "30.00", "Active", "70.00", id="18th-birthday"),
        pytest.param(YEAR, ANNUAL, "Active", "70.00", "Age 65", "40.00", id="65th-birthday"),
        pytest.param(2028, date(2028, 2, 29), "Youth", "30.00", "Active", "70.00", id="leap-day"),
        pytest.param(YEAR, ANNUAL, "Family", "100.00", "Family", "100.00", id="last-family-child"),
    ],
)
def test_b03_transition_requires_confirmation_and_uses_explicit_assignment(
    assignment: ContractMember,
    membership: Membership,
    actor: User,
    year: int,
    annual: date,
    prior_name: str,
    prior_full: str,
    name: str,
    full: str,
) -> None:
    contract = assignment.contract
    prior_start = date(year - 1, 1, 1)
    membership.start = prior_start
    membership.save(update_fields=["start"])
    assignment.start = prior_start
    if name == "Family":
        contract.kind = Contract.Kind.FAMILY
        contract.save(update_fields=["kind"])
        assignment.role = ContractMember.Role.PARTNER
        child = Member.objects.create(
            number="TEST-FEE-02",
            person=Person.objects.create(first_name="Robin", last_name="Example"),
        )
        child_end = date(YEAR, 4, 14)
        Membership.objects.create(member=child, start=prior_start, end=child_end)
        ContractMember.objects.create(
            contract=contract,
            member=child,
            role=ContractMember.Role.CHILD,
            start=prior_start,
            end=child_end,
        )
    assignment.save(update_fields=["start", "role"])
    prior = assign_tariff(
        contract,
        actor,
        year=year - 1,
        name=prior_name,
        full=prior_full,
        late=str(Decimal(prior_full) / 2),
    )
    tariff = assign_tariff(
        contract,
        actor,
        year=year,
        name=name,
        full=full,
        late=str(Decimal(full) / 2),
        annual_date=annual,
    )

    previous = preview(contract, year - 1)
    assert (previous.status, previous.amount, previous.tariff) == (
        "due",
        Decimal(prior_full),
        prior,
    )

    blocked = preview(contract, year, transitions_confirmed=False)
    assert (blocked.status, blocked.amount) == ("review", None)
    assert blocked.reason

    confirmed = preview(contract, year)
    assert (confirmed.status, confirmed.amount, confirmed.effective_date, confirmed.tariff) == (
        "due",
        Decimal(full),
        annual,
        tariff,
    )


@pytest.mark.parametrize(
    ("kind", "amount", "status", "expected"),
    [
        ("waiver", None, "exempt", "0.00"),
        ("honorary", None, "exempt", "0.00"),
        ("reduction", Decimal("24.50"), "due", "24.50"),
        ("deferral", None, "deferred", None),
    ],
)
def test_b04_exception_only_applies_in_its_window(
    assignment: ContractMember,
    actor: User,
    kind: str,
    amount: Decimal | None,
    status: str,
    expected: str | None,
) -> None:
    contract = assignment.contract
    tariff = assign_tariff(contract, actor)
    FeeException.objects.create(
        contract=contract,
        start=date(YEAR, 4, 16),
        end=date(YEAR, 4, 17),
        kind=kind,
        amount=amount,
        reason="Synthetic approved exception",
        created_by=actor,
    )

    for entry in (date(YEAR, 4, 16), date(YEAR, 4, 17)):
        assignment.start = entry
        assignment.save(update_fields=["start"])
        result = preview(contract, YEAR, entry=entry)
        assert result.status == status
        assert result.reason
        if expected is not None:
            assert isinstance(result.amount, Decimal)
            assert result.amount == Decimal(expected)

    for outside_entry in (None, date(YEAR, 4, 18)):
        assignment.start = outside_entry or START
        assignment.save(update_fields=["start"])
        result = preview(contract, YEAR, entry=outside_entry)
        assert (result.status, result.amount, result.tariff) == ("due", Decimal("70.00"), tariff)


def test_b04_reduction_without_amount_requires_review(
    assignment: ContractMember, actor: User
) -> None:
    contract = assignment.contract
    assign_tariff(contract, actor)
    FeeException.objects.create(
        contract=contract,
        start=ANNUAL,
        end=YEAR_END,
        kind="reduction",
        amount=None,
        reason="Synthetic incomplete exception",
        created_by=actor,
    )

    result = preview(contract, YEAR)

    assert (result.status, result.amount) == ("review", None)
    assert result.reason


def test_b05_year_switch_preserves_previous_tariff(assignment: ContractMember, actor: User) -> None:
    contract = assignment.contract
    old = assign_tariff(contract, actor)
    before = preview(contract, YEAR)
    new_annual = date(YEAR + 1, 5, 6)
    new = assign_tariff(
        contract, actor, year=YEAR + 1, full="82.75", late="41.00", annual_date=new_annual
    )

    current = preview(contract, YEAR + 1)
    historical = preview(contract, YEAR)

    assert (current.status, current.amount, current.effective_date, current.tariff) == (
        "due",
        Decimal("82.75"),
        new_annual,
        new,
    )
    for result in (before, historical):
        assert (result.status, result.amount, result.effective_date, result.tariff) == (
            "due",
            Decimal("70.00"),
            ANNUAL,
            old,
        )


@pytest.mark.parametrize(
    ("covered_until", "confirmed"),
    [(date(YEAR, 12, 30), True), (YEAR_END, False)],
    ids=["partial-year", "unconfirmed-full-year"],
)
def test_b06_incomplete_coverage_requires_review(
    assignment: ContractMember, actor: User, covered_until: date, confirmed: bool
) -> None:
    assign_tariff(assignment.contract, actor)

    result = preview(
        assignment.contract, YEAR, covered_until=covered_until, coverage_confirmed=confirmed
    )

    assert (result.status, result.amount) == ("review", None)
    assert result.reason


@pytest.mark.parametrize("blocker", ["future", "expired", "unknown-role", "unassigned-tariff"])
def test_b06_no_fee_without_active_known_role_and_year_tariff(
    assignment: ContractMember, actor: User, blocker: str
) -> None:
    if blocker != "unassigned-tariff":
        assign_tariff(assignment.contract, actor)
    else:
        assign_tariff(assignment.contract, actor, year=YEAR - 1)
    if blocker == "future":
        assignment.start = date(YEAR, 4, 16)
    elif blocker == "expired":
        assignment.end = date(YEAR, 4, 14)
    elif blocker == "unknown-role":
        assignment.role = ContractMember.Role.UNKNOWN
    assignment.save(update_fields=["start", "end", "role"])

    result = preview(assignment.contract, YEAR)

    assert (result.status, result.amount) == ("review", None)
    assert result.reason


def test_b06_two_departments_one_base_fee_after_coverage_ends_without_writes(
    assignment: ContractMember, membership: Membership, actor: User
) -> None:
    contract = assignment.contract
    end = date(YEAR + 1, 12, 31)
    membership.end = end
    membership.save(update_fields=["end"])
    assignment.end = end
    assignment.save(update_fields=["end"])
    for name in ("Synthetic Football", "Synthetic Walking"):
        Affiliation.objects.create(
            membership=membership,
            department=Department.objects.create(name=name),
            start=START,
            end=end,
        )
    tariffs = {
        year: assign_tariff(contract, actor, year=year) for year in range(YEAR - 1, YEAR + 3)
    }

    with CaptureQueriesContext(connection) as queries:
        for year in (YEAR, YEAR + 1, YEAR, YEAR + 1, YEAR - 1, YEAR + 2):
            result = preview(contract, year, covered_until=YEAR_END, coverage_confirmed=True)
            if year == YEAR:
                assert result.status == "covered"
                assert isinstance(result.amount, Decimal)
                assert result.amount == Decimal("0.00")
            elif year == YEAR + 1:
                assert result.status == "due"
                assert isinstance(result.amount, Decimal)
                assert (result.amount, result.effective_date, result.tariff) == (
                    Decimal("70.00"),
                    date(year, 4, 15),
                    tariffs[year],
                )
            else:
                assert (result.status, result.amount) == ("review", None)

    assert not [
        query["sql"]
        for query in queries
        if query["sql"].lstrip().upper().startswith(("INSERT ", "UPDATE ", "DELETE ", "TRUNCATE "))
    ]
