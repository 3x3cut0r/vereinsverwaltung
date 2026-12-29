"""Exercise contract access and dated assignments with synthetic members."""

from datetime import date

import pytest
from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.test import Client

from config.club import contract_history
from config.club.models import (
    Affiliation,
    Contract,
    ContractMember,
    Department,
    Member,
    Membership,
    Person,
)

pytestmark = pytest.mark.django_db

CONTRACTS = "/contracts/"
START = date(2025, 1, 1)
POLICY = {"action": "policy", "enabled": "on"}


def sign_in(client: Client, role: str) -> None:
    user = User.objects.create_user(username=f"test-contracts-{role}")
    if role:
        group, _ = Group.objects.get_or_create(name=role)
        user.groups.add(group)
    client.force_login(user)


@pytest.fixture
def members() -> list[Member]:
    result = []
    for number, name in enumerate(("Alex", "Mara", "Robin", "Sascha"), start=1):
        person = Person.objects.create(first_name=name, last_name="Muster")
        member = Member.objects.create(number=f"{number:04d}", person=person)
        Membership.objects.create(member=member, start=START)
        result.append(member)
    return result


@pytest.fixture
def membership_client(client: Client) -> Client:
    sign_in(client, "membership")
    return client


def detail(contract: Contract) -> str:
    return f"{CONTRACTS}{contract.pk}/"


def create_contract(
    client: Client, kind: str = "family", department: Department | None = None
) -> Contract:
    existing = [contract.pk for contract in Contract.objects.all()]
    payload = {"action": "create", "kind": kind}
    if department is not None:
        payload["department"] = str(department.pk)
    response = client.post(CONTRACTS, payload)
    assert response.status_code == 302
    contract = Contract.objects.exclude(pk__in=existing).get()
    assert response["Location"] == detail(contract)
    assert (contract.kind, contract.department) == (kind, department)
    return contract


def assignment(member: Member, role: str, start: date = START) -> dict[str, str]:
    return {"action": "assign", "member": str(member.pk), "role": role, "start": start.isoformat()}


def contract_state() -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    return (
        list(Contract.objects.order_by("pk").values()),
        list(ContractMember.objects.order_by("pk").values()),
    )


def assert_invalid(client: Client, path: str, payload: dict[str, str]) -> None:
    before = contract_state()
    response = client.post(path, payload)
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/html")
    assert response.content.strip()
    assert contract_state() == before


def test_lists_created_contracts_and_keeps_all_four_family_roles(
    membership_client: Client, members: list[Member]
) -> None:
    family = create_contract(membership_client)
    individual = create_contract(membership_client, "individual")
    response = membership_client.get(CONTRACTS)
    assert response.status_code == 200
    for contract in (family, individual):
        assert f'href="{detail(contract)}"'.encode() in response.content
        assert membership_client.get(detail(contract)).status_code == 200

    roles = ("child", "partner", "parent", "unknown")
    for member, role in zip(members, roles, strict=True):
        membership_client.post(detail(family), assignment(member, role))

    assert set(
        ContractMember.objects.filter(contract=family).values_list(
            "member_id", "role", "start", "end"
        )
    ) == {(member.pk, role, START, None) for member, role in zip(members, roles, strict=True)}


def test_switches_contract_and_role_then_leaves_on_inclusive_date(
    membership_client: Client, members: list[Member]
) -> None:
    first = create_contract(membership_client)
    second = create_contract(membership_client)
    member, unaffected = members[:2]
    membership_client.post(detail(first), assignment(unaffected, "partner"))
    membership_client.post(detail(first), assignment(member, "child"))
    membership_client.post(detail(second), assignment(member, "child", date(2025, 3, 1)))
    membership_client.post(detail(second), assignment(member, "parent", date(2025, 4, 1)))
    current = ContractMember.objects.get(contract=second, member=member, end__isnull=True)
    response = membership_client.post(
        detail(second), {"action": "leave", "assignment": current.pk, "end": "2025-04-15"}
    )
    assert response.status_code == 302

    assert list(
        ContractMember.objects.filter(member=member)
        .order_by("start")
        .values_list("contract_id", "role", "start", "end")
    ) == [
        (first.pk, "child", START, date(2025, 2, 28)),
        (second.pk, "child", date(2025, 3, 1), date(2025, 3, 31)),
        (second.pk, "parent", date(2025, 4, 1), date(2025, 4, 15)),
    ]
    assert ContractMember.objects.get(contract=first, member=unaffected).end is None


def test_leave_rejects_stale_and_falsified_assignments(members: list[Member]) -> None:
    contract = Contract.objects.create(kind="family")
    other = Contract.objects.create(kind="family")
    member, unaffected = members[:2]
    contract_history.assign(contract, member, "child", START)
    stale = ContractMember.objects.get(contract=contract)
    change = date(2025, 2, 1)
    contract_history.assign(contract, member, "parent", change)
    contract_history.assign(other, unaffected, "partner", START)
    foreign = ContractMember.objects.get(contract=other)
    falsified = ContractMember.objects.get(contract=contract, end__isnull=True)
    falsified.member = unaffected
    before = contract_state()

    for rejected in (stale, foreign, falsified):
        with pytest.raises(ValidationError):
            contract_history.leave(contract, rejected, change)
        assert contract_state() == before

    current = ContractMember.objects.get(contract=contract, end__isnull=True)
    contract_history.leave(contract, current, change)
    current.refresh_from_db()
    assert current.end == change


def test_rejects_invalid_dates_and_duplicate_starts_without_writes(
    membership_client: Client, members: list[Member]
) -> None:
    first = create_contract(membership_client)
    second = create_contract(membership_client)
    member = members[0]
    start = date(2025, 2, 1)
    valid = assignment(member, "child", start)
    membership_client.post(detail(first), valid)
    current = ContractMember.objects.get(contract=first, member=member)
    assert current.start == start

    for start_text in ("", "01.03.2025", "2025-02-30", "2025-01-31"):
        assert_invalid(membership_client, detail(second), valid | {"start": start_text})
    assert_invalid(membership_client, detail(first), valid)
    assert_invalid(membership_client, detail(first), valid | {"role": "parent"})
    assert_invalid(membership_client, detail(second), valid)
    for end in ("", "15.02.2025", "2025-02-30", "2025-01-31"):
        assert_invalid(
            membership_client,
            detail(first),
            {"action": "leave", "assignment": str(current.pk), "end": end},
        )


def test_individual_contract_accepts_only_one_member_and_individual_role(
    membership_client: Client, members: list[Member]
) -> None:
    contract = create_contract(membership_client, "individual")
    first, second = members[:2]
    assert_invalid(membership_client, detail(contract), assignment(first, "child"))
    membership_client.post(detail(contract), assignment(first, "individual"))
    row = ContractMember.objects.get(contract=contract)
    assert (row.member, row.role, row.start, row.end) == (first, "individual", START, None)
    assert_invalid(
        membership_client, detail(contract), assignment(second, "individual", date(2025, 2, 1))
    )


def test_only_administrator_enables_department_contracts_and_scopes_coexist(
    membership_client: Client, members: list[Member]
) -> None:
    department = Department.objects.create(name="Turnen")
    member = members[0]
    Affiliation.objects.create(
        membership=Membership.objects.get(member=member), department=department, start=START
    )
    club = create_contract(membership_client)
    membership_client.post(detail(club), assignment(member, "child"))
    club_row = ContractMember.objects.get(contract=club, member=member)
    scoped = {"action": "create", "kind": "family", "department": str(department.pk)}
    assert_invalid(membership_client, CONTRACTS, scoped)

    before = contract_state()
    membership_client.post(CONTRACTS, POLICY)
    assert contract_state() == before
    assert_invalid(membership_client, CONTRACTS, scoped)

    administrator = Client()
    sign_in(administrator, "administrator")
    administrator.post(CONTRACTS, POLICY)
    first = create_contract(membership_client, department=department)
    second = create_contract(membership_client, department=department)
    membership_client.post(detail(first), assignment(member, "parent"))
    first_row = ContractMember.objects.get(contract=first, member=member)
    assert (first_row.role, first_row.start, first_row.end) == ("parent", START, None)
    club_row.refresh_from_db()
    assert club_row.end is None

    switch = date(2025, 2, 1)
    membership_client.post(detail(second), assignment(member, "unknown", switch))
    first_row.refresh_from_db()
    club_row.refresh_from_db()
    assert first_row.end == date(2025, 1, 31)
    assert club_row.end is None
    row = ContractMember.objects.get(contract=second, member=member)
    assert (row.role, row.start, row.end) == ("unknown", switch, None)


@pytest.mark.parametrize(
    "role",
    [
        None,
        "",
        "administrator",
        "treasurer",
        "board",
        "department",
        "preview",
        "importer",
        "exporter",
    ],
)
def test_contract_writes_require_membership_but_treasurer_can_view(
    membership_client: Client, members: list[Member], role: str | None
) -> None:
    contract = create_contract(membership_client)
    assigned, other = members[:2]
    membership_client.post(detail(contract), assignment(assigned, "child"))
    current = ContractMember.objects.get(contract=contract, member=assigned)
    assert current.end is None

    denied = Client()
    if role is not None:
        sign_in(denied, role)
    status = 302 if role is None else 403
    before = contract_state()
    assert denied.get(CONTRACTS).status_code == (
        200 if role in {"treasurer", "administrator"} else status
    )
    assert denied.get(detail(contract)).status_code == (200 if role == "treasurer" else status)
    for path, payload in (
        (CONTRACTS, {"action": "create", "kind": "family"}),
        (detail(contract), assignment(other, "parent")),
        (detail(contract), {"action": "leave", "assignment": str(current.pk), "end": "2025-02-15"}),
    ):
        assert denied.post(path, payload).status_code == status
        assert contract_state() == before
