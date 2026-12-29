"""Exercise contract constraints without going through the service."""

from datetime import date

import pytest
from django.db import IntegrityError, OperationalError, connection, models, transaction

from config.club.models import (
    Contract,
    ContractMember,
    Department,
    Mandate,
    Member,
    PayerAssignment,
    Person,
)

pytestmark = pytest.mark.django_db

START = date(2025, 1, 1)
END = date(2025, 1, 10)
NEXT = date(2025, 1, 11)


def make_member(number: str) -> Member:
    person = Person.objects.create(first_name="Alex", last_name="Muster")
    return Member.objects.create(number=number, person=person)


def make_contract(department: Department | None = None) -> Contract:
    return Contract.objects.create(kind=Contract.Kind.INDIVIDUAL, department=department)


def assign(
    contract: Contract, member: Member, start: date = START, end: date | None = None
) -> ContractMember:
    return ContractMember.objects.create(
        contract=contract, member=member, role=ContractMember.Role.INDIVIDUAL, start=start, end=end
    )


@pytest.mark.parametrize("department_scope", [False, True])
@pytest.mark.parametrize("first_end", [None, END])
def test_rejects_overlap_at_inclusive_boundary(
    department_scope: bool, first_end: date | None
) -> None:
    scope = Department.objects.create(name="Test") if department_scope else None
    member = make_member("0001")
    first, second = make_contract(scope), make_contract(scope)
    assign(first, member, end=first_end)

    with pytest.raises(IntegrityError, match="überschneiden"), transaction.atomic():
        assign(second, member, start=END, end=NEXT)


def test_allows_adjacent_dates_other_members_and_other_scopes() -> None:
    member = make_member("0001")
    first, second = make_contract(), make_contract()
    assign(first, member, end=END)
    assign(second, member, start=NEXT)
    assign(second, make_member("0002"))
    assign(make_contract(Department.objects.create(name="Test")), member)


def test_rejects_update_that_extends_assignment_into_next_one() -> None:
    member = make_member("0001")
    first = assign(make_contract(), member, end=END)
    assign(make_contract(), member, start=NEXT)

    with pytest.raises(IntegrityError, match="überschneiden"), transaction.atomic():
        ContractMember.objects.filter(pk=first.pk).update(end=NEXT)


def test_scope_can_change_only_without_assignments() -> None:
    member = make_member("0001")
    department = Department.objects.create(name="Test")
    assign(make_contract(), member)
    contract = make_contract()
    Contract.objects.filter(pk=contract.pk).update(department=department)
    assign(contract, member)

    with pytest.raises(IntegrityError, match="Geltungsbereich"), transaction.atomic():
        Contract.objects.filter(pk=contract.pk).update(department=None)


@pytest.mark.django_db(transaction=True)
def test_stale_snapshot_cannot_insert_overlapping_assignment() -> None:
    member = make_member("0001")
    first, second = make_contract(), make_contract()
    stale = connection.copy()
    try:
        with stale.cursor() as cursor:
            cursor.execute("BEGIN ISOLATION LEVEL REPEATABLE READ")
            cursor.execute("SELECT 1 FROM club_contractmember")
            assign(first, member, end=END)

            with pytest.raises(OperationalError) as error:
                cursor.execute(
                    'INSERT INTO club_contractmember (contract_id, member_id, role, start, "end") '
                    "VALUES (%s, %s, %s, %s, %s)",
                    [second.pk, member.pk, ContractMember.Role.INDIVIDUAL, END, NEXT],
                )
            assert getattr(error.value.__cause__, "sqlstate", None) == "40001"
    finally:
        stale.close()


def test_mandate_payer_name_is_persisted_and_not_editable() -> None:
    field = Mandate._meta.get_field("payer_name")
    assert isinstance(field, models.CharField)
    assert field.max_length == 512
    assert not field.editable
    payer = PayerAssignment.objects.create(
        contract=make_contract(), person=make_member("0001").person, start=START
    )
    name = "A" * 512
    mandate = Mandate.objects.create(
        payer=payer, payer_name=name, reference="test", signed=START, start=START
    )
    mandate.refresh_from_db()
    assert mandate.payer_name == name
