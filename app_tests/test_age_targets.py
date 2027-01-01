"""Exercise explicit age-change tariff targets and read-only review."""

import re
from datetime import date
from urllib.parse import parse_qs, urlsplit

import pytest
from django.apps import apps
from django.conf import settings
from django.contrib.auth.models import Group, User
from django.db import IntegrityError, transaction
from django.test import Client
from django.urls import reverse

from app_tests.test_age_review import AGE_REVIEW, CHILD_NAME, add_member, review_state
from app_tests.test_contracts import START, sign_in
from app_tests.test_fee_views import make_tariff
from app_tests.test_fee_views import treasurer as treasurer
from app_tests.test_fee_views import treasurer_client as treasurer_client
from config.access import ROLES
from config.club.models import (
    Contract,
    ContractPolicy,
    FeeAssignment,
    PayerAssignment,
    Person,
    TariffVersion,
)

pytestmark = pytest.mark.django_db

AGE_TARGETS = "/fees/age-targets/"
CUTOFF = date(2026, 12, 31)
MISSING_TARGET = "Zieltarif fehlt"


def classified_tariff(
    treasurer: User, classification: str, year: int = 2026, *, name: str | None = None
) -> TariffVersion:
    tariff = make_tariff(treasurer, year=year, name=name or f"Testtarif {classification} {year}")
    tariff.classification = classification
    tariff.save(update_fields=["classification"])
    return tariff


def selection(tariff: TariffVersion, age: int) -> dict[str, str]:
    return {"year": str(tariff.year), "age": str(age), "tariff": str(tariff.pk)}


def target_rows() -> set[tuple[int, int, int, int]]:
    return set(
        apps.get_model("club", "AgeTarget").objects.values_list(
            "year", "age", "tariff_id", "created_by_id"
        )
    )


def test_age_targets_url_is_named() -> None:
    assert reverse("age-targets") == AGE_TARGETS


def test_age_target_rendering_offers_only_matching_tariffs_until_saved(
    treasurer_client: Client, treasurer: User
) -> None:
    active = classified_tariff(treasurer, "active")
    alternative = classified_tariff(treasurer, "active", name="Alternativer Aktivtarif")
    passive = classified_tariff(treasurer, "passive")
    next_active = classified_tariff(treasurer, "active", 2027)
    next_passive = classified_tariff(treasurer, "passive", 2027)
    for classification in ("family", "other", "unknown"):
        classified_tariff(treasurer, classification)

    response = treasurer_client.get(AGE_TARGETS)

    assert response.status_code == 200
    for year, age, tariffs in (
        (2026, 18, (active, alternative)),
        (2026, 65, (passive,)),
        (2027, 18, (next_active,)),
        (2027, 65, (next_passive,)),
    ):
        select = re.search(
            rf'<select\b[^>]*id="tariff-{year}-{age}"[^>]*>(.*?)</select>',
            response.text,
            re.DOTALL,
        )
        assert select is not None, (year, age)
        options = re.findall(r"<option\b\s*([^>]*)>", select[1])
        assert sorted(options) == sorted(
            ['value="" selected', *(f'value="{tariff.pk}"' for tariff in tariffs)]
        )
    assert target_rows() == set()

    assert treasurer_client.post(AGE_TARGETS, selection(active, 18)).status_code == 302
    response = treasurer_client.get(AGE_TARGETS)

    assert response.status_code == 200
    _, heading, rule = response.text.partition('id="rule-2026-18"')
    assert heading
    saved_rule = rule.split("</section>", 1)[0]
    assert f"Festgelegt: <strong>{active.name}</strong>" in saved_rule
    assert "<form" not in saved_rule
    assert 'id="tariff-2026-18"' not in response.text
    assert 'id="tariff-2026-65"' in response.text
    assert target_rows() == {(2026, 18, active.pk, treasurer.pk)}


def test_treasurer_selects_targets_for_each_age_and_year(
    treasurer_client: Client, treasurer: User
) -> None:
    choices = [
        (18, classified_tariff(treasurer, "active")),
        (65, classified_tariff(treasurer, "passive")),
        (18, classified_tariff(treasurer, "active", 2027)),
    ]
    before = review_state()

    assert treasurer_client.get(AGE_TARGETS).status_code == 200
    assert target_rows() == set()
    for age, tariff in choices:
        assert treasurer_client.post(AGE_TARGETS, selection(tariff, age)).status_code == 302

    assert target_rows() == {(tariff.year, age, tariff.pk, treasurer.pk) for age, tariff in choices}
    assert review_state() == before


@pytest.mark.parametrize("role", [None, "", *(role for role in ROLES if role != "treasurer")])
def test_age_targets_requires_treasury_for_get_and_post(role: str | None, treasurer: User) -> None:
    client = Client()
    if role is not None:
        sign_in(client, role)
    tariff = classified_tariff(treasurer, "active")
    before = review_state()

    for response in (client.get(AGE_TARGETS), client.post(AGE_TARGETS, selection(tariff, 18))):
        if role is None:
            assert response.status_code == 302
            redirect = urlsplit(response["Location"])
            assert redirect.path == reverse("login")
            assert parse_qs(redirect.query)["next"] == [AGE_TARGETS]
        else:
            assert response.status_code == 403
    assert target_rows() == set()
    assert review_state() == before


def test_treasurer_post_requires_csrf(treasurer: User) -> None:
    client = Client(enforce_csrf_checks=True)
    client.force_login(treasurer)
    tariff = classified_tariff(treasurer, "active")
    payload = selection(tariff, 18)
    before = review_state()

    assert client.get(AGE_TARGETS).status_code == 200
    assert client.post(AGE_TARGETS, payload).status_code == 403
    assert target_rows() == set()
    csrf = client.cookies[settings.CSRF_COOKIE_NAME].value
    assert client.post(AGE_TARGETS, payload | {"csrfmiddlewaretoken": csrf}).status_code == 302
    assert target_rows() == {(tariff.year, 18, tariff.pk, treasurer.pk)}
    assert review_state() == before


@pytest.mark.parametrize(
    ("age", "classification"),
    [(18, "passive"), (65, "active")]
    + [
        (age, classification)
        for age in (18, 65)
        for classification in ("family", "other", "unknown")
    ],
)
def test_post_rejects_ineligible_tariff_class(
    treasurer_client: Client, treasurer: User, age: int, classification: str
) -> None:
    tariff = classified_tariff(treasurer, classification)
    before = review_state()

    assert treasurer_client.post(AGE_TARGETS, selection(tariff, age)).status_code == 400
    assert target_rows() == set()
    assert review_state() == before


@pytest.mark.parametrize(
    ("field", "value"), [("year", "2027"), ("year", "not-a-year"), ("age", "19")]
)
def test_post_rejects_year_mismatch_or_invalid_year_or_age(
    treasurer_client: Client, treasurer: User, field: str, value: str
) -> None:
    tariff = classified_tariff(treasurer, "active")
    before = review_state()

    response = treasurer_client.post(AGE_TARGETS, selection(tariff, 18) | {field: value})

    assert response.status_code == 400
    assert target_rows() == set()
    assert review_state() == before


def test_repeated_and_stale_posts_keep_the_first_selection(
    treasurer_client: Client, treasurer: User
) -> None:
    first = classified_tariff(treasurer, "active", name="Erster Zieltarif")
    alternative = classified_tariff(treasurer, "active", name="Anderer Zieltarif")
    stale_client = Client()
    second_treasurer = User.objects.create_user(username="second-treasurer")
    second_treasurer.groups.add(Group.objects.get(name="treasurer"))
    stale_client.force_login(second_treasurer)
    before = review_state()

    assert stale_client.get(AGE_TARGETS).status_code == 200
    assert treasurer_client.post(AGE_TARGETS, selection(first, 18)).status_code == 302
    assert treasurer_client.post(AGE_TARGETS, selection(first, 18)).status_code == 409
    assert stale_client.post(AGE_TARGETS, selection(alternative, 18)).status_code == 409
    assert target_rows() == {(first.year, 18, first.pk, treasurer.pk)}
    assert review_state() == before


def test_database_enforces_unique_year_and_age(treasurer: User) -> None:
    first = classified_tariff(treasurer, "active", name="Erster Zieltarif")
    alternative = classified_tariff(treasurer, "active", name="Anderer Zieltarif")
    targets = apps.get_model("club", "AgeTarget").objects
    targets.create(year=first.year, age=18, tariff=first, created_by=treasurer)

    with pytest.raises(IntegrityError), transaction.atomic():
        targets.create(year=first.year, age=18, tariff=alternative, created_by=treasurer)

    assert target_rows() == {(first.year, 18, first.pk, treasurer.pk)}


@pytest.fixture
def review_family(treasurer: User) -> Contract:
    ContractPolicy.objects.create(enabled=True)
    family = Contract.objects.create(kind="family")
    payer = Person.objects.create(first_name="Romy", last_name="Musterzahler")
    PayerAssignment.objects.create(contract=family, person=payer, start=START)
    tariff = classified_tariff(treasurer, "family", CUTOFF.year)
    FeeAssignment.objects.create(
        contract=family, tariff=tariff, year=tariff.year, created_by=treasurer
    )
    return family


def test_review_does_not_infer_only_eligible_target(
    treasurer_client: Client, treasurer: User, review_family: Contract
) -> None:
    add_member(review_family, "Jule", birth=date(2008, 6, 15))
    eligible = classified_tariff(treasurer, "active", 2027)
    before = review_state()

    response = treasurer_client.get(AGE_REVIEW, {"as_of": CUTOFF.isoformat()})

    assert response.status_code == 200
    assert CHILD_NAME in response.text
    assert "01.01.2027" in response.text
    assert MISSING_TARGET in response.text
    assert eligible.name not in response.text
    assert target_rows() == set()
    assert review_state() == before


@pytest.mark.parametrize(("effective_year", "other_year"), [(2026, 2027), (2027, 2026)])
def test_review_shows_selected_target_for_effective_year_without_writes(
    treasurer_client: Client,
    treasurer: User,
    review_family: Contract,
    effective_year: int,
    other_year: int,
) -> None:
    add_member(review_family, "Jule", birth=date(effective_year - 19, 6, 15))
    correct = classified_tariff(treasurer, "active", effective_year, name="Gewählter Zieltarif")
    wrong_year = classified_tariff(treasurer, "active", other_year)
    wrong_age = classified_tariff(treasurer, "passive", effective_year)
    unselected = classified_tariff(treasurer, "active", effective_year, name="Freier Zieltarif")
    before = review_state()
    choices = [(18, wrong_year), (65, wrong_age), (18, correct)]
    for age, tariff in choices:
        assert treasurer_client.post(AGE_TARGETS, selection(tariff, age)).status_code == 302
    expected_targets = {(tariff.year, age, tariff.pk, treasurer.pk) for age, tariff in choices}
    assert target_rows() == expected_targets
    assert review_state() == before

    response = treasurer_client.get(AGE_REVIEW, {"as_of": CUTOFF.isoformat()})

    assert response.status_code == 200
    assert CHILD_NAME in response.text
    assert f"01.01.{effective_year}" in response.text
    assert correct.name in response.text
    for text in (MISSING_TARGET, wrong_year.name, wrong_age.name, unselected.name):
        assert text not in response.text
    assert target_rows() == expected_targets
    assert review_state() == before
