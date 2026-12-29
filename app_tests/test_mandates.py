"""Exercise contract access, payer history, and dated mandate evidence."""

from datetime import date

import pytest
from django.conf import settings
from django.contrib.auth.models import Group, User
from django.test import Client

from config.club import contracts
from config.club.models import Contract, ContractMember, Mandate, Member, PayerAssignment, Person

pytestmark = pytest.mark.django_db

CONTRACTS = "/contracts/"
JAN = date(2025, 1, 1)
FEB = date(2025, 2, 1)
MAR = date(2025, 3, 1)
REFERENCE = "TEST-001"
EXTERNAL = {"first_name": "Mara", "last_name": "Externzahler-Test"}


@pytest.fixture
def contract() -> Contract:
    return Contract.objects.create(kind="family")


@pytest.fixture
def payer(contract: Contract) -> PayerAssignment:
    person = Person.objects.create(**EXTERNAL)
    return PayerAssignment.objects.create(contract=contract, person=person, start=JAN)


@pytest.fixture
def mandate(payer: PayerAssignment) -> Mandate:
    return Mandate.objects.create(
        payer=payer, payer_name="Mara Externzahler-Test", reference=REFERENCE, signed=JAN, start=JAN
    )


def sign_in(client: Client, role: str) -> None:
    user = User.objects.create_user(username=f"test-contracts-{role}")
    if role:
        group, _ = Group.objects.get_or_create(name=role)
        user.groups.add(group)
    client.force_login(user)


def detail(contract: Contract) -> str:
    return f"{CONTRACTS}{contract.pk}/"


def payer_post(**fields: str | int) -> dict[str, str | int]:
    return {"action": "payer", "start": FEB.isoformat()} | fields


def mandate_post(payer: PayerAssignment, **fields: str | int) -> dict[str, str | int]:
    return {
        "action": "mandate",
        "payer": payer.pk,
        "reference": "TEST-002",
        "signed": JAN.isoformat(),
        "start": FEB.isoformat(),
    } | fields


def revoke_post(mandate: Mandate, end: str = "2025-02-01") -> dict[str, str | int]:
    return {"action": "revoke", "mandate": mandate.pk, "end": end}


def state() -> tuple[list[dict[str, object]], ...]:
    return tuple(
        list(model.objects.order_by("pk").values())
        for model in (Contract, ContractMember, Person, Member, PayerAssignment, Mandate)
    )


@pytest.mark.parametrize(
    ("role", "list_status", "detail_status"),
    [
        ("membership", 200, 200),
        ("treasurer", 200, 200),
        ("administrator", 200, 403),
        ("board", 403, 403),
        ("department", 403, 403),
        ("preview", 403, 403),
        ("importer", 403, 403),
        ("exporter", 403, 403),
        ("", 403, 403),
        (None, 302, 302),
    ],
)
def test_contract_get_permissions(
    client: Client,
    contract: Contract,
    mandate: Mandate,
    role: str | None,
    list_status: int,
    detail_status: int,
) -> None:
    if role is not None:
        sign_in(client, role)
    before = state()
    listing = client.get(CONTRACTS)
    page = client.get(detail(contract))
    assert listing.status_code == list_status
    assert page.status_code == detail_status
    assert (f'href="{detail(contract)}"'.encode() in listing.content) == (detail_status == 200)
    for marker in (mandate.reference, mandate.payer.person.last_name):
        if role != "treasurer":
            assert marker.encode() not in listing.content
        assert (marker.encode() in page.content) == (role == "treasurer")
    assert state() == before


@pytest.mark.parametrize("role", ["membership", "administrator", "board", "", None])
def test_payer_and_mandate_posts_require_treasurer(
    client: Client, contract: Contract, mandate: Mandate, role: str | None
) -> None:
    if role is not None:
        sign_in(client, role)
    before = state()
    for payload in (
        payer_post(first_name="Nora", last_name="Beispiel"),
        mandate_post(mandate.payer),
        revoke_post(mandate),
    ):
        response = client.post(detail(contract), payload)
        assert response.status_code == (302 if role is None else 403), payload["action"]
        if role is None:
            assert response["Location"] == f"/?next={detail(contract)}"
        assert state() == before, payload["action"]


def test_treasurer_cannot_post_family_assignments(client: Client, contract: Contract) -> None:
    sign_in(client, "treasurer")
    person = Person.objects.create(first_name="Alex", last_name="Beispiel")
    member = Member.objects.create(number="0042", person=person)
    before = state()
    response = client.post(
        detail(contract),
        {"action": "assign", "member": member.pk, "role": "child", "start": JAN.isoformat()},
    )
    assert response.status_code == 403
    assert state() == before


@pytest.mark.parametrize("action", ["payer", "mandate", "revoke"])
def test_treasurer_posts_require_csrf(contract: Contract, mandate: Mandate, action: str) -> None:
    client = Client(enforce_csrf_checks=True)
    sign_in(client, "treasurer")
    url = detail(contract)
    payload = {
        "payer": payer_post(first_name="Nora", last_name="Beispiel"),
        "mandate": mandate_post(mandate.payer),
        "revoke": revoke_post(mandate),
    }[action]
    before = state()
    assert client.get(url).status_code == 200
    assert client.post(url, payload).status_code == 403
    assert state() == before
    token = client.cookies[settings.CSRF_COOKIE_NAME].value
    assert client.post(url, payload | {"csrfmiddlewaretoken": token}).status_code == 302
    assert state() != before


def test_same_external_payer_has_independent_contract_evidence(client: Client) -> None:
    sign_in(client, "treasurer")
    first = Contract.objects.create(kind="family")
    second = Contract.objects.create(kind="family")
    assert client.post(detail(first), payer_post(**EXTERNAL)).status_code == 302
    person = Person.objects.get(**EXTERNAL)
    assert not Member.objects.filter(person=person).exists()
    assert client.post(detail(second), payer_post(person=person.pk)).status_code == 302
    assert Person.objects.count() == 1
    first_payer = PayerAssignment.objects.get(contract=first, person=person, start=FEB, end=None)
    second_payer = PayerAssignment.objects.get(contract=second, person=person, start=FEB, end=None)
    assert first_payer.pk != second_payer.pk

    assert contracts.current_mandate(first, FEB) is None
    assert contracts.current_mandate(second, FEB) is None
    response = client.post(detail(first), mandate_post(first_payer, reference=REFERENCE))
    assert response.status_code == 302
    first_mandate = Mandate.objects.get(payer=first_payer, reference=REFERENCE)
    assert (first_mandate.signed, first_mandate.start, first_mandate.end) == (JAN, FEB, None)
    assert first_mandate.revoked is False
    assert contracts.current_mandate(first, date(2025, 1, 31)) is None
    assert contracts.current_mandate(first, FEB) == first_mandate
    assert contracts.current_mandate(second, FEB) is None
    assert client.post(detail(second), mandate_post(second_payer)).status_code == 302
    assert contracts.current_mandate(second, FEB) == Mandate.objects.get(payer=second_payer)
    assert contracts.current_mandate(first, FEB) == first_mandate
    for rows in state():
        assert all("iban" not in field.lower() for row in rows for field in row)


def test_foreign_payer_and_mandate_ids_are_rejected(
    client: Client, contract: Contract, mandate: Mandate
) -> None:
    sign_in(client, "treasurer")
    other = Contract.objects.create(kind="family")
    PayerAssignment.objects.create(contract=other, person=mandate.payer.person, start=JAN)
    before = state()
    for payload in (mandate_post(mandate.payer), revoke_post(mandate)):
        assert client.post(detail(other), payload).status_code == 200, payload["action"]
        assert state() == before, payload["action"]
    assert contracts.current_mandate(contract, FEB) == mandate
    assert contracts.current_mandate(other, FEB) is None


def test_mandate_snapshots_payer_name_at_creation(
    client: Client, contract: Contract, payer: PayerAssignment
) -> None:
    sign_in(client, "treasurer")
    url = detail(contract)
    assert client.post(url, mandate_post(payer)).status_code == 302
    evidence = Mandate.objects.get(payer=payer)
    assert evidence.payer_name == "Mara Externzahler-Test"

    person = payer.person
    person.first_name = "Nora"
    person.last_name = "Beispiel"
    person.save(update_fields=["first_name", "last_name"])
    response = client.post(url, mandate_post(payer, reference="TEST-003", start=MAR.isoformat()))
    assert response.status_code == 302
    evidence.refresh_from_db()
    assert evidence.payer_name == "Mara Externzahler-Test"
    assert Mandate.objects.get(reference="TEST-003").payer_name == "Nora Beispiel"


@pytest.mark.parametrize(
    ("action", "fields"),
    [
        ("payer", {"start": "2025-02-30"}),
        ("mandate", {"signed": "not a date"}),
        ("mandate", {"start": "2025-02-29"}),
        ("mandate", {"end": "not a date"}),
        ("mandate", {"end": "2025-01-31"}),
        ("revoke", {"end": "not a date"}),
        ("revoke", {"end": "2024-12-31"}),
    ],
)
def test_invalid_dates_leave_every_period_and_person_unchanged(
    client: Client, contract: Contract, mandate: Mandate, action: str, fields: dict[str, str]
) -> None:
    sign_in(client, "treasurer")
    payload = {
        "payer": payer_post(first_name="Nora", last_name="Beispiel"),
        "mandate": mandate_post(mandate.payer),
        "revoke": revoke_post(mandate),
    }[action] | fields
    before = state()
    assert client.post(detail(contract), payload).status_code == 200
    assert state() == before


def test_mandate_switch_closes_previous_period_without_fallback(
    client: Client, contract: Contract, mandate: Mandate
) -> None:
    sign_in(client, "treasurer")
    payer = mandate.payer
    response = client.post(detail(contract), mandate_post(payer, end="2025-02-28"))
    assert response.status_code == 302
    mandate.refresh_from_db()
    payer.refresh_from_db()
    replacement = Mandate.objects.get(payer=payer, reference="TEST-002")
    assert (mandate.end, mandate.revoked, payer.end) == (date(2025, 1, 31), False, None)
    assert (replacement.start, replacement.end) == (FEB, date(2025, 2, 28))
    assert contracts.current_mandate(contract, date(2025, 1, 31)) == mandate
    assert contracts.current_mandate(contract, FEB) == replacement
    assert contracts.current_mandate(contract, date(2025, 2, 28)) == replacement
    assert contracts.current_mandate(contract, MAR) is None


def test_payer_switch_closes_old_period_without_carrying_forward_mandate(
    client: Client, contract: Contract, mandate: Mandate
) -> None:
    sign_in(client, "treasurer")
    former = mandate.payer
    successor = Person.objects.create(first_name="Nora", last_name="Beispiel")
    assert client.post(detail(contract), payer_post(person=successor.pk)).status_code == 302
    replacement = PayerAssignment.objects.get(contract=contract, person=successor)
    former.refresh_from_db()
    mandate.refresh_from_db()
    assert former.end == date(2025, 1, 31)
    assert (replacement.start, replacement.end) == (FEB, None)
    assert list(Mandate.objects.filter(payer__contract=contract)) == [mandate]
    assert contracts.current_mandate(contract, date(2025, 1, 31)) == mandate
    assert contracts.current_mandate(contract, FEB) is None


def test_payer_switch_before_future_mandate_keeps_evidence_but_never_activates_it(
    client: Client, contract: Contract, mandate: Mandate
) -> None:
    sign_in(client, "treasurer")
    former = mandate.payer
    url = detail(contract)
    payload = mandate_post(former, start=MAR.isoformat())
    assert client.post(url, payload).status_code == 302
    future = Mandate.objects.get(payer=former, start=MAR)
    assert contracts.current_mandate(contract, MAR) == future

    assert client.post(url, payer_post(first_name="Nora", last_name="Beispiel")).status_code == 302
    former.refresh_from_db()
    future.refresh_from_db()
    assert former.end == date(2025, 1, 31)
    assert (future.reference, future.signed, future.start, future.end, future.revoked) == (
        payload["reference"],
        JAN,
        MAR,
        None,
        False,
    )
    assert contracts.current_mandate(contract, date(2025, 1, 31)) == mandate
    assert contracts.current_mandate(contract, FEB) is None
    assert contracts.current_mandate(contract, MAR) is None


def test_revoked_dates_cannot_be_replaced_and_survive_payer_switch(
    client: Client, contract: Contract, mandate: Mandate
) -> None:
    sign_in(client, "treasurer")
    url = detail(contract)
    assert client.post(url, revoke_post(mandate)).status_code == 302
    before = state()
    assert client.post(url, mandate_post(mandate.payer)).status_code == 200
    assert client.post(url, revoke_post(mandate, "2025-01-31")).status_code == 200
    assert state() == before

    assert client.post(url, payer_post(first_name="Nora", last_name="Beispiel")).status_code == 302
    mandate.refresh_from_db()
    assert (mandate.start, mandate.end, mandate.revoked) == (JAN, FEB, True)
    assert contracts.current_mandate(contract, date(2025, 1, 31)) == mandate
    assert contracts.current_mandate(contract, FEB) is None


def test_revocation_keeps_evidence_through_inclusive_end_without_writing_on_lookup(
    client: Client, contract: Contract, mandate: Mandate
) -> None:
    sign_in(client, "treasurer")
    url = detail(contract)
    before = state()
    assert client.get(url, revoke_post(mandate)).status_code == 200
    assert state() == before
    assert client.post(url, revoke_post(mandate)).status_code == 302
    mandate.refresh_from_db()
    assert (mandate.end, mandate.revoked) == (FEB, True)
    before = state()
    assert contracts.current_mandate(contract, date(2024, 12, 31)) is None
    assert contracts.current_mandate(contract, JAN) == mandate
    assert contracts.current_mandate(contract, FEB) == mandate
    assert contracts.current_mandate(contract, date(2025, 2, 2)) is None
    assert state() == before
