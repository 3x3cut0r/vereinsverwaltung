"""V01–V02 treasury lifecycle and access checks using synthetic vouchers."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlsplit

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.core.mail import EmailMessage
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from app_tests.test_contracts import sign_in
from app_tests.test_fee_calculation import YEAR, assign_tariff, preview
from app_tests.test_fee_calculation import assignment as assignment
from app_tests.test_fee_calculation import membership as membership
from app_tests.test_fee_views import treasurer as treasurer
from app_tests.test_fee_views import treasurer_client as treasurer_client
from config.access import ROLES
from config.club.models import (
    Contract,
    ContractMember,
    FeeAssignment,
    Member,
    Person,
    Voucher,
    VoucherProgram,
)

if TYPE_CHECKING:
    from django.test.client import _MonkeyPatchedWSGIResponse

pytestmark = pytest.mark.django_db

LIST = "/fees/vouchers/"
DAY = timedelta(days=1)
NOW = datetime(YEAR, 4, 15, 12, tzinfo=UTC)
TODAY = NOW.date()
CODE = "Synthetic-Code-Ab42"
REFERENCE = "Synthetic-Receipt-Xy17"
PROGRAM = {
    "name": "Synthetic sports programme",
    "issuer": "Example Sports Office",
    "eligibility": "Synthetic club members only.",
    "instructions": "File the voucher manually.",
    "submission_route": "Manual filing",
    "value": "40.00",
    "expires_on": TODAY.isoformat(),
    "deadline": TODAY.isoformat(),
}
CONFIRM = {"action": "confirm", "verified": "on"}


@pytest.fixture(autouse=True)
def freeze_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(timezone, "now", lambda: NOW)


@pytest.fixture
def fee(assignment: ContractMember, treasurer: User) -> FeeAssignment:
    tariff = assign_tariff(assignment.contract, treasurer)
    return FeeAssignment.objects.get(tariff=tariff)


@pytest.fixture
def program(treasurer: User) -> VoucherProgram:
    return make_verified_program(treasurer, PROGRAM["name"])


def make_verified_program(treasurer: User, name: str) -> VoucherProgram:
    return VoucherProgram.objects.create(
        created_by=treasurer,
        verified_at=NOW,
        verified_by=treasurer,
        **(PROGRAM | {"name": name, "expires_on": TODAY, "deadline": TODAY}),
    )


@pytest.fixture
def voucher(program: VoucherProgram, fee: FeeAssignment, assignment: ContractMember) -> Voucher:
    return Voucher.objects.create(
        program=program,
        assignment=fee,
        member=assignment.member,
        fingerprint="ab" * 32,
        created_by=program.created_by,
    )


def detail(voucher: Voucher) -> str:
    return reverse("voucher_detail", args=[voucher.pk])


def register(program: VoucherProgram, fee: FeeAssignment, member: Member) -> dict[str, str]:
    return {
        "action": "register",
        "program": str(program.pk),
        "assignment": str(fee.pk),
        "member": str(member.pk),
        "code": CODE,
    }


def activate(program: VoucherProgram) -> dict[str, str]:
    return {"action": "activate", "program": str(program.pk), "verified": "on"}


def submit(day: date = TODAY, reference: str = REFERENCE) -> dict[str, str]:
    return {"action": "submit", "date": day.isoformat(), "reference": reference}


def state() -> tuple[list[dict[str, object]], ...]:
    return tuple(list(model.objects.order_by("pk").values()) for model in (VoucherProgram, Voucher))


def assert_private(response: _MonkeyPatchedWSGIResponse) -> None:
    for plaintext in (CODE, CODE.lower(), REFERENCE):
        assert plaintext not in response.get("Location", "")
        assert plaintext.encode() not in response.content


def assert_invalid(client: Client, path: str, payload: dict[str, str]) -> None:
    before = state()
    response = client.post(path, payload)
    assert response.status_code == 200
    if path == LIST:
        error = response.context["activation_error"] or response.context["register_form"].errors
    else:
        error = response.context["error"]
    assert error
    assert_private(response)
    assert state() == before


def assert_redirect(response: _MonkeyPatchedWSGIResponse, path: str) -> None:
    assert response.status_code == 302
    assert response["Location"] == path
    assert_private(response)


def assert_listed(client: Client, voucher: Voucher) -> None:
    before = state()
    response = client.get(LIST)
    assert response.status_code == 200
    assert f'href="{detail(voucher)}"'.encode() in response.content
    if voucher.rejected_on:
        assert b"Abgelehnt" in response.content
    elif voucher.reimbursed_on:
        assert b"Erstattet" in response.content
    elif voucher.submitted_on:
        assert b"Erstattung offen" in response.content
    elif voucher.confirmed_at:
        assert b"Einreichung offen" in response.content
    assert_private(response)
    response = client.get(detail(voucher))
    assert response.status_code == 200
    assert response.context["voucher"] == voucher
    assert_private(response)
    assert state() == before


@pytest.mark.parametrize("outcome", ["reject", "reimburse"])
def test_v01_v02_manual_lifecycle_keeps_credit_and_sends_no_mail(
    treasurer_client: Client,
    treasurer: User,
    fee: FeeAssignment,
    assignment: ContractMember,
    mailoutbox: list[EmailMessage],
    outcome: str,
) -> None:
    assert not VoucherProgram.objects.exists()
    assert_redirect(treasurer_client.post(LIST, PROGRAM | {"action": "program"}), LIST)
    program = VoucherProgram.objects.get()
    assert (program.value, program.expires_on, program.deadline) == (Decimal("40.00"), TODAY, TODAY)
    assert program.created_by == treasurer
    assert program.verified_at is None
    assert program.verified_by is None
    registration = register(program, fee, assignment.member)
    assert_invalid(treasurer_client, LIST, registration)
    assert_invalid(treasurer_client, LIST, activate(program) | {"verified": ""})
    assert_redirect(treasurer_client.post(LIST, activate(program)), LIST)
    program = VoucherProgram.objects.get(pk=program.pk)
    assert (program.verified_at, program.verified_by) == (NOW, treasurer)

    response = treasurer_client.post(LIST, registration)
    assert response.status_code == 302
    voucher = Voucher.objects.get()
    path = detail(voucher)
    assert_redirect(response, path)
    assert (voucher.program, voucher.assignment, voucher.member, voucher.created_by) == (
        program,
        fee,
        assignment.member,
        treasurer,
    )
    assert voucher.confirmed_at is None
    assert preview(fee.contract, fee.year).amount == Decimal("70.00")
    assert_invalid(treasurer_client, path, submit())
    assert_invalid(treasurer_client, path, {"action": "confirm"})
    assert_redirect(treasurer_client.post(path, CONFIRM), path)
    voucher = Voucher.objects.get(pk=voucher.pk)
    assert (voucher.confirmed_at, voucher.confirmed_by) == (NOW, treasurer)
    assert voucher.submitted_on is None
    assert voucher.submission_reference == ""
    assert_listed(treasurer_client, voucher)
    result = preview(fee.contract, fee.year)
    assert (result.credit, result.amount) == (Decimal("40.00"), Decimal("30.00"))

    resolution = {"action": outcome, "date": TODAY.isoformat()}
    assert_invalid(treasurer_client, path, resolution)
    assert_invalid(treasurer_client, path, submit(reference=""))
    assert_invalid(treasurer_client, path, submit(reference=f"  {CODE}  "))
    assert_redirect(treasurer_client.post(path, submit(reference=f"  {REFERENCE}  ")), path)
    voucher = Voucher.objects.get(pk=voucher.pk)
    assert (voucher.submitted_on, voucher.submitted_by) == (TODAY, treasurer)
    assert re.fullmatch(r"[0-9a-f]{64}", voucher.submission_reference)
    assert voucher.submission_reference != voucher.fingerprint
    assert voucher.reimbursed_on is voucher.rejected_on is None
    assert_listed(treasurer_client, voucher)
    assert_invalid(treasurer_client, path, submit(reference="Synthetic-Replacement"))

    assert_redirect(treasurer_client.post(path, resolution), path)
    voucher = Voucher.objects.get(pk=voucher.pk)
    expected = (TODAY, None) if outcome == "reimburse" else (None, TODAY)
    assert (voucher.reimbursed_on, voucher.rejected_on) == expected
    assert voucher.resolved_by == treasurer
    other = "reimburse" if outcome == "reject" else "reject"
    assert_invalid(treasurer_client, path, resolution | {"action": other})
    assert_listed(treasurer_client, voucher)
    result = preview(fee.contract, fee.year)
    assert (result.credit, result.amount) == (Decimal("40.00"), Decimal("30.00"))
    for plaintext in (CODE, REFERENCE):
        assert plaintext not in str(state())
    assert not mailoutbox


def test_v01_rejects_case_insensitive_duplicate_programme_name_for_same_issuer(
    treasurer_client: Client,
) -> None:
    payload = PROGRAM | {"action": "program"}
    assert_redirect(treasurer_client.post(LIST, payload), LIST)
    before = state()

    response = treasurer_client.post(LIST, payload | {"name": PROGRAM["name"].upper()})

    assert response.status_code == 200
    assert response.context["program_form"].errors["name"] == [
        "Dieses Programm des Ausstellers besteht bereits."
    ]
    assert_private(response)
    assert state() == before


def test_v01_v02_fingerprints_are_program_scoped_and_codes_are_case_sensitive(
    treasurer_client: Client,
    treasurer: User,
    program: VoucherProgram,
    fee: FeeAssignment,
    assignment: ContractMember,
) -> None:
    second = make_verified_program(treasurer, "Another synthetic programme")
    registration = register(program, fee, assignment.member)
    response = treasurer_client.post(LIST, registration | {"code": f"  {CODE}  "})
    assert response.status_code == 302
    first = Voucher.objects.get(program=program)
    assert_redirect(response, detail(first))
    assert_invalid(treasurer_client, LIST, registration)

    response = treasurer_client.post(LIST, registration | {"code": CODE.lower()})
    assert response.status_code == 302
    variant = Voucher.objects.exclude(pk=first.pk).get()
    assert_redirect(response, detail(variant))
    response = treasurer_client.post(LIST, register(second, fee, assignment.member))
    assert response.status_code == 302
    second_voucher = Voucher.objects.get(program=second)
    assert_redirect(response, detail(second_voucher))

    fingerprints = {first.fingerprint, variant.fingerprint, second_voucher.fingerprint}
    assert len(fingerprints) == 3
    assert all(re.fullmatch(r"[0-9a-f]{64}", fingerprint) for fingerprint in fingerprints)
    for voucher in (first, second_voucher):
        path = detail(voucher)
        assert_redirect(treasurer_client.post(path, CONFIRM), path)
        assert_redirect(treasurer_client.post(path, submit()), path)
        voucher.refresh_from_db()
        assert re.fullmatch(r"[0-9a-f]{64}", voucher.submission_reference)
    assert first.submission_reference != second_voucher.submission_reference
    for plaintext in (CODE, CODE.lower(), REFERENCE):
        assert plaintext not in str(state())


@pytest.mark.parametrize("field", ["expires_on", "deadline"])
def test_v01_past_acceptance_or_filing_limit_blocks_activation_registration_and_confirmation(
    treasurer_client: Client, voucher: Voucher, field: str
) -> None:
    program = voucher.program
    VoucherProgram.objects.filter(pk=program.pk).update(
        **{field: TODAY - DAY, "verified_at": None, "verified_by": None}
    )
    assert_invalid(treasurer_client, LIST, activate(program))
    VoucherProgram.objects.filter(pk=program.pk).update(
        verified_at=NOW, verified_by=program.created_by
    )
    assert_invalid(treasurer_client, LIST, register(program, voucher.assignment, voucher.member))
    assert_invalid(treasurer_client, detail(voucher), CONFIRM)


@pytest.mark.parametrize("scope", ["other-contract", "ended-before-year", "unknown-role"])
def test_v01_rejects_member_outside_known_contract_year_assignment(
    treasurer_client: Client, voucher: Voucher, assignment: ContractMember, scope: str
) -> None:
    member = assignment.member
    if scope == "other-contract":
        person = Person.objects.create(first_name="Robin", last_name="Synthetic")
        member = Member.objects.create(number="TEST-OUTSIDE", person=person)
        other_contract = Contract.objects.create(kind=Contract.Kind.INDIVIDUAL)
        ContractMember.objects.create(
            contract=other_contract, member=member, role=assignment.role, start=assignment.start
        )
        Voucher.objects.filter(pk=voucher.pk).update(member=member)
    elif scope == "ended-before-year":
        assignment.start = date(YEAR - 1, 1, 1)
        assignment.end = date(YEAR, 1, 1) - DAY
        assignment.save(update_fields=["start", "end"])
    else:
        assignment.role = ContractMember.Role.UNKNOWN
        assignment.save(update_fields=["role"])
    assert_invalid(treasurer_client, LIST, register(voucher.program, voucher.assignment, member))
    assert_invalid(treasurer_client, detail(voucher), CONFIRM)


def test_v02_submission_date_must_be_between_confirmation_and_deadline_and_not_future(
    treasurer_client: Client, voucher: Voucher, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = detail(voucher)
    assert_redirect(treasurer_client.post(path, CONFIRM), path)
    assert_invalid(treasurer_client, path, submit(TODAY - DAY))
    assert_invalid(treasurer_client, path, submit(TODAY + DAY))
    monkeypatch.setattr(timezone, "now", lambda: NOW + DAY)
    assert_invalid(treasurer_client, path, submit(TODAY + DAY))
    assert_redirect(treasurer_client.post(path, submit(TODAY)), path)
    voucher.refresh_from_db()
    assert voucher.submitted_on == TODAY


@pytest.mark.parametrize("role", [None, "", *(role for role in ROLES if role != "treasurer")])
def test_voucher_pages_and_actions_are_treasury_only(voucher: Voucher, role: str | None) -> None:
    client = Client()
    if role is not None:
        sign_in(client, role)
    before = state()
    path = detail(voucher)
    for url, payload in (
        (LIST, None),
        (path, None),
        (LIST, PROGRAM | {"action": "program"}),
        (LIST, activate(voucher.program)),
        (LIST, register(voucher.program, voucher.assignment, voucher.member)),
        (path, CONFIRM),
        (path, submit()),
        (path, {"action": "reimburse", "date": TODAY.isoformat()}),
        (path, {"action": "reject", "date": TODAY.isoformat()}),
    ):
        response = client.get(url) if payload is None else client.post(url, payload)
        if role is None:
            assert response.status_code == 302
            redirect = urlsplit(response["Location"])
            assert redirect.path == reverse("login")
            assert parse_qs(redirect.query)["next"] == [url]
        else:
            assert response.status_code == 403
        assert_private(response)
        assert voucher.program.name.encode() not in response.content
        assert state() == before


def test_voucher_posts_require_csrf_even_for_treasury(treasurer: User, voucher: Voucher) -> None:
    client = Client(enforce_csrf_checks=True)
    client.force_login(treasurer)
    new_program = PROGRAM | {"action": "program", "name": "Synthetic CSRF programme"}
    for path, payload in ((LIST, new_program), (detail(voucher), CONFIRM)):
        before = state()
        assert client.get(path).status_code == 200
        assert client.post(path, payload).status_code == 403
        assert state() == before
        csrf = client.cookies[settings.CSRF_COOKIE_NAME].value
        assert_redirect(client.post(path, payload | {"csrfmiddlewaretoken": csrf}), path)
