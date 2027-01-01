"""Exercise fee configuration and read-only previews with synthetic contracts."""

from datetime import date
from decimal import Decimal
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from app_tests.test_contracts import START, detail, sign_in
from config.access import ROLES
from config.club.models import (
    Contract,
    ContractMember,
    FeeAssignment,
    FeeException,
    Member,
    Membership,
    Person,
    TariffVersion,
)

pytestmark = pytest.mark.django_db

FEES = "/fees/"
TARIFF_POST = {
    "action": "tariff",
    "name": "Test annual tariff",
    "classification": "active",
    "year": "2025",
    "annual_date": "2025-03-20",
    "late_date": "2025-08-01",
    "full_amount": "83.40",
    "late_amount": "27.15",
    "source": "Synthetic club resolution",
}
EXCEPTION_POST = {
    "action": "exception",
    "start": "2025-03-01",
    "end": "2025-03-31",
    "kind": "waiver",
    "reason": "Synthetic exception decision",
}
CALCULATE_POST = {
    "action": "calculate",
    "year": "2025",
    "entry": "",
    "covered_until": "",
    "coverage_confirmed": "on",
    "transitions_confirmed": "on",
}


@pytest.fixture
def contract() -> Contract:
    contract = Contract.objects.create(kind="individual")
    person = Person.objects.create(first_name="Alex", last_name="Muster")
    member = Member.objects.create(number="0001", person=person)
    Membership.objects.create(member=member, start=START)
    ContractMember.objects.create(contract=contract, member=member, role="individual", start=START)
    return contract


@pytest.fixture
def treasurer_client(client: Client) -> Client:
    sign_in(client, "treasurer")
    return client


@pytest.fixture
def treasurer(treasurer_client: Client) -> User:
    return User.objects.get(pk=treasurer_client.session["_auth_user_id"])


def make_tariff(
    treasurer: User, year: int = 2025, *, full: str = "83.40", name: str = TARIFF_POST["name"]
) -> TariffVersion:
    return TariffVersion.objects.create(
        name=name,
        year=year,
        annual_date=date(year, 3, 20),
        late_date=date(year, 8, 1),
        full_amount=Decimal(full),
        late_amount=Decimal("27.15"),
        source=TARIFF_POST["source"],
        created_by=treasurer,
    )


@pytest.fixture
def tariff(treasurer: User) -> TariffVersion:
    return make_tariff(treasurer)


def contract_fees(contract: Contract) -> str:
    return f"{detail(contract)}fees/"


def assign_post(tariff: TariffVersion) -> dict[str, str]:
    return {"action": "assign", "tariff": str(tariff.pk)}


def state() -> tuple[list[dict[str, object]], ...]:
    return tuple(
        list(model.objects.order_by("pk").values())
        for model in (
            TariffVersion,
            FeeAssignment,
            FeeException,
            Contract,
            ContractMember,
            Member,
            Membership,
            Person,
        )
    )


def assert_invalid(client: Client, path: str, payload: dict[str, str]) -> None:
    before = state()
    response = client.post(path, payload)
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/html")
    assert state() == before


def test_treasurer_can_view_fee_pages_and_follow_contract_link(
    treasurer_client: Client, contract: Contract
) -> None:
    before = state()
    for path in (FEES, contract_fees(contract)):
        assert treasurer_client.get(path).status_code == 200
    response = treasurer_client.get(detail(contract))
    assert response.status_code == 200
    assert f'href="{contract_fees(contract)}"'.encode() in response.content
    assert state() == before


@pytest.mark.parametrize("role", [None, "", *(role for role in ROLES if role != "treasurer")])
def test_other_roles_cannot_access_fee_pages_or_actions(
    contract: Contract, tariff: TariffVersion, role: str | None
) -> None:
    client = Client()
    if role is not None:
        sign_in(client, role)
    before = state()
    path = contract_fees(contract)
    for url, payload in (
        (FEES, None),
        (path, None),
        (FEES, TARIFF_POST | {"name": "Another tariff"}),
        (path, assign_post(tariff)),
        (path, EXCEPTION_POST),
        (path, CALCULATE_POST),
    ):
        response = client.get(url) if payload is None else client.post(url, payload)
        if role is None:
            assert response.status_code == 302
            redirect = urlsplit(response["Location"])
            assert redirect.path == reverse("login")
            assert parse_qs(redirect.query)["next"] == [url]
        else:
            assert response.status_code == 403
        assert tariff.source.encode() not in response.content
        assert EXCEPTION_POST["reason"].encode() not in response.content
        assert state() == before


def test_membership_can_view_contract_but_does_not_see_fee_link(
    client: Client, contract: Contract
) -> None:
    sign_in(client, "membership")
    response = client.get(detail(contract))
    assert response.status_code == 200
    assert f'href="{contract_fees(contract)}"'.encode() not in response.content


def test_fee_posts_require_csrf_even_for_treasurer(
    treasurer: User, contract: Contract, tariff: TariffVersion
) -> None:
    client = Client(enforce_csrf_checks=True)
    client.force_login(treasurer)
    path = contract_fees(contract)
    before = state()
    for url, payload in (
        (FEES, TARIFF_POST | {"name": "Another tariff"}),
        (path, assign_post(tariff)),
        (path, EXCEPTION_POST),
        (path, CALCULATE_POST),
    ):
        assert client.get(url).status_code == 200
        assert client.post(url, payload).status_code == 403
        assert state() == before

    for url, payload in (
        (FEES, TARIFF_POST | {"name": "Another tariff"}),
        (path, assign_post(tariff)),
    ):
        csrf = client.cookies[settings.CSRF_COOKIE_NAME].value
        assert client.post(url, payload | {"csrfmiddlewaretoken": csrf}).status_code == 302


def test_creates_tariff_with_configured_values_and_actor(
    treasurer_client: Client, treasurer: User
) -> None:
    assert treasurer_client.post(FEES, TARIFF_POST).status_code == 302
    tariff = TariffVersion.objects.get()
    assert tariff.name == TARIFF_POST["name"]
    assert tariff.classification == TARIFF_POST["classification"]
    assert tariff.year == 2025
    assert (tariff.annual_date, tariff.late_date) == (date(2025, 3, 20), date(2025, 8, 1))
    assert (tariff.full_amount, tariff.late_amount) == (Decimal("83.40"), Decimal("27.15"))
    assert tariff.source == TARIFF_POST["source"]
    assert tariff.created_by == treasurer


def test_duplicate_tariff_does_not_replace_published_rates(
    treasurer_client: Client, tariff: TariffVersion
) -> None:
    assert_invalid(treasurer_client, FEES, TARIFF_POST | {"full_amount": "150.00"})
    assert treasurer_client.post(FEES, TARIFF_POST | {"action": "delete"}).status_code == 403
    tariff.refresh_from_db()
    assert tariff.full_amount == Decimal("83.40")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", ""),
        ("year", "not-a-year"),
        ("annual_date", "2025-02-30"),
        ("late_date", "2025-03-19"),
        ("full_amount", "-1.00"),
        ("late_amount", "not-an-amount"),
        ("source", ""),
    ],
)
def test_invalid_tariffs_leave_existing_version_unchanged(
    treasurer_client: Client, tariff: TariffVersion, field: str, value: str
) -> None:
    assert_invalid(treasurer_client, FEES, TARIFF_POST | {field: value})


def test_assigns_tariffs_by_year_without_replacing_existing_assignment(
    treasurer_client: Client, treasurer: User, contract: Contract, tariff: TariffVersion
) -> None:
    path = contract_fees(contract)
    assert treasurer_client.post(path, assign_post(tariff)).status_code == 302
    assignment = FeeAssignment.objects.get()
    assert (assignment.contract, assignment.tariff, assignment.year, assignment.created_by) == (
        contract,
        tariff,
        2025,
        treasurer,
    )

    replacement = make_tariff(treasurer, full="95.00", name="Alternative tariff")
    for payload in (
        assign_post(tariff),
        assign_post(replacement),
        {"action": "assign", "tariff": ""},
        {"action": "assign", "tariff": str(max(tariff.pk, replacement.pk) + 1)},
    ):
        assert_invalid(treasurer_client, path, payload)

    next_year = make_tariff(treasurer, 2026, full="100.00")
    assert treasurer_client.post(path, assign_post(next_year)).status_code == 302
    assert list(
        FeeAssignment.objects.filter(contract=contract)
        .order_by("year")
        .values_list("year", "tariff_id", "created_by_id")
    ) == [(2025, tariff.pk, treasurer.pk), (2026, next_year.pk, treasurer.pk)]


@pytest.mark.parametrize("kind", ["waiver", "honorary", "reduction", "deferral"])
def test_records_dated_exception_and_actor(
    treasurer_client: Client, treasurer: User, contract: Contract, kind: str
) -> None:
    payload = EXCEPTION_POST | {"kind": kind}
    if kind == "reduction":
        payload["amount"] = "12.35"
    assert treasurer_client.post(contract_fees(contract), payload).status_code == 302
    exception = FeeException.objects.get()
    assert exception.contract == contract
    assert (exception.start, exception.end) == (date(2025, 3, 1), date(2025, 3, 31))
    assert exception.kind == kind
    assert exception.amount == (Decimal("12.35") if kind == "reduction" else None)
    assert exception.reason == EXCEPTION_POST["reason"]
    assert exception.created_by == treasurer


@pytest.mark.parametrize(
    "changes",
    [
        {"end": "2025-02-28"},
        {"start": "2025-02-30"},
        {"kind": "unknown"},
        {"kind": "reduction", "amount": ""},
        {"kind": "reduction", "amount": "-1.00"},
        {"reason": ""},
    ],
)
def test_rejects_invalid_exceptions_without_writes(
    treasurer_client: Client, contract: Contract, changes: dict[str, str]
) -> None:
    assert_invalid(treasurer_client, contract_fees(contract), EXCEPTION_POST | changes)


def test_missing_contract_at_exception_lock_returns_not_found(
    treasurer_client: Client, contract: Contract
) -> None:
    with patch.object(Contract.objects, "select_for_update", return_value=Contract.objects.none()):
        response = treasurer_client.post(contract_fees(contract), EXCEPTION_POST)
    assert response.status_code == 404
    assert not FeeException.objects.exists()


def test_exception_end_is_inclusive_and_following_day_does_not_overlap(
    treasurer_client: Client, contract: Contract
) -> None:
    path = contract_fees(contract)
    assert treasurer_client.post(path, EXCEPTION_POST).status_code == 302
    original = FeeException.objects.get()
    following = EXCEPTION_POST | {"end": "2025-04-30"}
    assert_invalid(treasurer_client, path, following | {"start": "2025-03-31"})
    assert treasurer_client.post(path, following | {"start": "2025-04-01"}).status_code == 302
    original.refresh_from_db()
    assert original.end == date(2025, 3, 31)
    assert FeeException.objects.filter(contract=contract, start=date(2025, 4, 1)).count() == 1


@pytest.mark.parametrize(
    ("entry", "amount"), [("", "83.40"), ("2025-07-31", "83.40"), ("2025-08-01", "27.15")]
)
def test_calculation_uses_configured_late_boundary_without_writes(
    treasurer_client: Client, contract: Contract, tariff: TariffVersion, entry: str, amount: str
) -> None:
    if entry:
        ContractMember.objects.filter(contract=contract).update(start=date.fromisoformat(entry))
    path = contract_fees(contract)
    assert treasurer_client.post(path, assign_post(tariff)).status_code == 302
    before = state()
    response = treasurer_client.post(path, CALCULATE_POST | {"entry": entry})
    assert response.status_code == 200
    result = response.context["result"]
    assert result.status == "due"
    assert isinstance(result.amount, Decimal)
    assert result.amount == Decimal(amount)
    assert state() == before


@pytest.mark.parametrize(
    ("unchecked", "covered_until"),
    [
        ("coverage_confirmed", "2025-12-31"),
        ("coverage_confirmed", ""),
        ("transitions_confirmed", ""),
    ],
)
def test_unconfirmed_calculation_requires_review_without_writes(
    treasurer_client: Client,
    contract: Contract,
    tariff: TariffVersion,
    unchecked: str,
    covered_until: str,
) -> None:
    path = contract_fees(contract)
    assert treasurer_client.post(path, assign_post(tariff)).status_code == 302
    before = state()
    payload = CALCULATE_POST | {"covered_until": covered_until}
    del payload[unchecked]
    response = treasurer_client.post(path, payload)
    assert response.status_code == 200
    assert response.context["result"].status == "review"
    assert state() == before


def test_existing_contract_cannot_claim_late_rate_by_changing_entry(
    treasurer_client: Client, contract: Contract, tariff: TariffVersion
) -> None:
    path = contract_fees(contract)
    assert treasurer_client.post(path, assign_post(tariff)).status_code == 302
    before = state()
    response = treasurer_client.post(path, CALCULATE_POST | {"entry": "2025-08-01"})
    result = response.context["result"]
    assert result.status == "review" and result.amount is None
    assert state() == before


@pytest.mark.parametrize("field", ["year", "entry", "covered_until"])
def test_rejects_invalid_calculation_inputs_without_writes(
    treasurer_client: Client, contract: Contract, tariff: TariffVersion, field: str
) -> None:
    path = contract_fees(contract)
    assert treasurer_client.post(path, assign_post(tariff)).status_code == 302
    assert_invalid(treasurer_client, path, CALCULATE_POST | {field: "invalid"})
