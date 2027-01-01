"""Exercise the treasurer's read-only family age review (F05)."""

from datetime import UTC, date, datetime
from urllib.parse import parse_qs, urlsplit

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from app_tests.test_contracts import START, sign_in
from app_tests.test_fee_views import make_tariff, state
from config.access import ROLES
from config.club.models import (
    CollectionPlan,
    Contract,
    ContractMember,
    ContractPolicy,
    Department,
    FeeAssignment,
    Mandate,
    Member,
    Membership,
    PayerAssignment,
    Person,
)

pytestmark = pytest.mark.django_db

AGE_REVIEW = "/fees/age-review/"
REVIEW_DATE = date(2026, 1, 1)
ADULT_BIRTH = date(2007, 12, 31)
CHILD_NAME = "Jule Musterkind"


@pytest.fixture
def treasurer_client(client: Client) -> Client:
    sign_in(client, "treasurer")
    return client


@pytest.fixture
def family() -> Contract:
    return Contract.objects.create(kind="family")


def add_member(
    contract: Contract,
    first_name: str,
    *,
    birth: date | None = ADULT_BIRTH,
    role: str = "child",
    start: date = START,
    end: date | None = None,
    has_membership: bool = True,
) -> None:
    person = Person.objects.create(first_name=first_name, last_name="Musterkind", birth_date=birth)
    member = Member.objects.create(number=str(person.pk), person=person)
    if has_membership:
        Membership.objects.create(member=member, start=START)
    ContractMember.objects.create(contract=contract, member=member, role=role, start=start, end=end)


def review_state() -> tuple[list[dict[str, object]], ...]:
    return state() + tuple(
        list(model.objects.order_by("pk").values())
        for model in (ContractPolicy, PayerAssignment, Mandate, CollectionPlan)
    )


def test_age_review_url_is_named() -> None:
    assert reverse("age-review") == AGE_REVIEW


@pytest.mark.parametrize("policy_enabled", [False, True])
def test_overdue_adult_child_shows_payer_tariff_and_dates_without_writes(
    treasurer_client: Client, family: Contract, policy_enabled: bool
) -> None:
    ContractPolicy.objects.create(enabled=policy_enabled)
    add_member(family, "Jule")
    add_member(family, "Toni", role="partner")
    former_payer = Person.objects.create(first_name="Kim", last_name="Altzahler")
    payer = Person.objects.create(first_name="Romy", last_name="Musterzahler")
    PayerAssignment.objects.create(
        contract=family, person=former_payer, start=START, end=date(2025, 12, 31)
    )
    PayerAssignment.objects.create(contract=family, person=payer, start=REVIEW_DATE)
    treasurer = User.objects.get(pk=treasurer_client.session["_auth_user_id"])
    tariff = make_tariff(treasurer, year=2026, name="Familientarif Muster")
    FeeAssignment.objects.create(contract=family, tariff=tariff, year=2026, created_by=treasurer)

    before = review_state()
    for as_of in (REVIEW_DATE, date(2026, 2, 1)):
        response = treasurer_client.get(AGE_REVIEW, {"as_of": as_of.isoformat()})
        assert response.status_code == 200
        for text in (CHILD_NAME, "31.12.2007", "01.01.2026", "Romy Musterzahler", tariff.name):
            assert text in response.text
        for text in ("Toni Musterkind", "Kim Altzahler", "Tarif fehlt", "Zahler ungeklärt"):
            assert text not in response.text
        assert review_state() == before


def test_only_adult_explicit_children_with_active_family_assignments_are_listed(
    treasurer_client: Client, family: Contract
) -> None:
    add_member(family, "Jule", birth=date(2008, 1, 1), start=REVIEW_DATE, end=REVIEW_DATE)
    add_member(family, "Nochminderjährig", birth=date(2008, 1, 2))
    add_member(family, "Ohnegeburtstag", birth=None)
    add_member(family, "Elternteil", role="parent")
    add_member(family, "Ohnerolle", role="unknown")
    add_member(family, "Ausgeschieden", end=date(2025, 12, 31))
    add_member(family, "Zukünftig", start=date(2026, 1, 2))
    add_member(Contract.objects.create(kind="individual"), "Einzeln", role="individual")
    ContractPolicy.objects.create(enabled=True)
    department = Department.objects.create(name="Turnen")
    add_member(Contract.objects.create(kind="family", department=department), "Abteilung")

    response = treasurer_client.get(AGE_REVIEW, {"as_of": "2026-01-01"})
    assert response.status_code == 200
    assert CHILD_NAME in response.text
    assert "01.01.2008" in response.text
    assert "01.01.2027" in response.text
    for name in (
        "Nochminderjährig",
        "Ohnegeburtstag",
        "Elternteil",
        "Ohnerolle",
        "Ausgeschieden",
        "Zukünftig",
        "Einzeln",
        "Abteilung",
    ):
        assert f"{name} Musterkind" not in response.text


def test_missing_membership_payer_and_tariff_are_flagged_without_hiding_leap_day_child(
    treasurer_client: Client, family: Contract
) -> None:
    add_member(family, "Jule", birth=date(2004, 2, 29), has_membership=False)
    before = review_state()

    response = treasurer_client.get(AGE_REVIEW, {"as_of": "2026-01-01"})

    assert response.status_code == 200
    for text in (
        CHILD_NAME,
        "29.02.2004",
        "Schalttag",
        "Mitgliedschaft fehlt",
        "Tarif fehlt",
        "Zahler ungeklärt",
    ):
        assert text in response.text
    assert review_state() == before


def test_conflicting_assignments_do_not_select_an_arbitrary_payer(
    treasurer_client: Client, family: Contract
) -> None:
    add_member(family, "Jule")
    for start, end in [(START, REVIEW_DATE), (REVIEW_DATE, None)]:
        person = Person.objects.create(first_name="Kim", last_name="Unklar")
        PayerAssignment.objects.create(contract=family, person=person, start=start, end=end)

    response = treasurer_client.get(AGE_REVIEW, {"as_of": REVIEW_DATE.isoformat()})
    assert "Zahler ungeklärt" in response.text
    assert "Kim Unklar" not in response.text


def test_omitted_as_of_defaults_to_today_and_explicit_date_can_exclude_child(
    treasurer_client: Client, family: Contract, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_member(family, "Jule")
    monkeypatch.setattr(timezone, "now", lambda: datetime(2025, 12, 31, 12, tzinfo=UTC))

    for query in ({}, {"as_of": "2025-12-31"}):
        response = treasurer_client.get(AGE_REVIEW, query)
        assert response.status_code == 200
        assert CHILD_NAME in response.text

    response = treasurer_client.get(AGE_REVIEW, {"as_of": "2025-12-30"})
    assert response.status_code == 200
    assert CHILD_NAME not in response.text


@pytest.mark.parametrize(
    "as_of", ["", "01.01.2026", "2026-1-1", "2026-02-29", "2026-01-01T00:00:00"]
)
def test_supplied_as_of_must_be_an_iso_calendar_date(
    treasurer_client: Client, family: Contract, as_of: str
) -> None:
    add_member(family, "Jule")
    before = review_state()

    response = treasurer_client.get(AGE_REVIEW, {"as_of": as_of})

    assert response.status_code == 400
    assert CHILD_NAME not in response.text
    assert review_state() == before


def test_post_is_not_allowed_even_for_treasurer(treasurer_client: Client, family: Contract) -> None:
    add_member(family, "Jule")
    before = review_state()

    response = treasurer_client.post(AGE_REVIEW, {"as_of": "2026-01-01"})

    assert response.status_code == 405
    assert review_state() == before


@pytest.mark.parametrize("role", [None, "", *(role for role in ROLES if role != "treasurer")])
def test_other_roles_cannot_read_age_review(
    client: Client, family: Contract, role: str | None
) -> None:
    add_member(family, "Jule")
    if role is not None:
        sign_in(client, role)
    before = review_state()

    response = client.get(AGE_REVIEW)

    if role is None:
        assert response.status_code == 302
        redirect = urlsplit(response["Location"])
        assert redirect.path == reverse("login")
        assert parse_qs(redirect.query)["next"] == [AGE_REVIEW]
    else:
        assert response.status_code == 403
    assert CHILD_NAME not in response.text
    assert review_state() == before
