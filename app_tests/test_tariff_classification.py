"""Exercise explicit tariff classification and its effect on family age review."""

from urllib.parse import parse_qs, urlsplit

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import Client
from django.urls import reverse

from app_tests.test_age_review import AGE_REVIEW, CHILD_NAME, REVIEW_DATE, add_member, review_state
from app_tests.test_contracts import START, sign_in
from app_tests.test_fee_views import FEES, TARIFF_POST, make_tariff, state
from app_tests.test_fee_views import treasurer as treasurer
from app_tests.test_fee_views import treasurer_client as treasurer_client
from config.access import ROLES
from config.club.models import Contract, FeeAssignment, PayerAssignment, Person, TariffVersion

pytestmark = pytest.mark.django_db

EXPLICIT_CLASSES = ("active", "passive", "family", "other")
FAMILY_TARIFF_NAME = "Familientarif aktiv und passiv"
UNKNOWN_ISSUE = "Tarifklasse ungeklärt"
NON_FAMILY_ISSUE = "Kein Familientarif"


@pytest.fixture
def tariff(treasurer: User) -> TariffVersion:
    return make_tariff(treasurer, year=REVIEW_DATE.year, name=FAMILY_TARIFF_NAME)


def classify_post(tariff: TariffVersion, classification: str) -> dict[str, str]:
    return {"action": "classify", "tariff_id": str(tariff.pk), "classification": classification}


def test_unclassified_tariff_defaults_to_unknown_without_inference(tariff: TariffVersion) -> None:
    assert TariffVersion.objects.values_list("classification", flat=True).get(pk=tariff.pk) == (
        "unknown"
    )


@pytest.mark.parametrize("classification", EXPLICIT_CLASSES)
def test_new_tariff_stores_explicit_classification(
    treasurer_client: Client, classification: str
) -> None:
    response = treasurer_client.post(
        FEES, TARIFF_POST | {"name": FAMILY_TARIFF_NAME, "classification": classification}
    )

    assert response.status_code == 302
    assert TariffVersion.objects.values_list("classification", flat=True).get() == classification


@pytest.mark.parametrize("classification", [None, "", "unknown", "invalid"])
def test_new_tariff_requires_explicit_classification(
    treasurer_client: Client, classification: str | None
) -> None:
    payload = TARIFF_POST.copy()
    if classification is None:
        del payload["classification"]
    else:
        payload["classification"] = classification

    response = treasurer_client.post(FEES, payload)

    assert response.status_code in (200, 400)
    assert not TariffVersion.objects.exists()


def test_fees_displays_one_time_classification_form_only_for_unknown_tariff(
    treasurer_client: Client, tariff: TariffVersion
) -> None:
    classify_action = 'name="action" value="classify"'
    before = state()

    response = treasurer_client.get(FEES)
    assert response.status_code == 200
    assert tariff.name in response.text
    assert "ungeklärt" in response.text.lower()
    assert classify_action in response.text
    assert state() == before

    assert treasurer_client.post(FEES, classify_post(tariff, "passive")).status_code == 302
    after = state()

    response = treasurer_client.get(FEES)
    assert response.status_code == 200
    _, _, tariff_list = response.text.partition('id="existing-tariffs"')
    existing_tariffs, _, _ = tariff_list.partition("</section>")
    assert tariff.name in existing_tariffs
    assert "Einzel passiv" in existing_tariffs
    assert "ungeklärt" not in existing_tariffs.lower()
    assert classify_action not in response.text
    assert state() == after


def test_classification_post_requires_csrf_even_for_treasurer(
    treasurer: User, tariff: TariffVersion
) -> None:
    client = Client(enforce_csrf_checks=True)
    client.force_login(treasurer)
    payload = classify_post(tariff, "passive")
    before = state()

    assert client.get(FEES).status_code == 200
    assert client.post(FEES, payload).status_code == 403
    assert state() == before

    csrf = client.cookies[settings.CSRF_COOKIE_NAME].value
    assert client.post(FEES, payload | {"csrfmiddlewaretoken": csrf}).status_code == 302


def test_same_year_tariffs_can_share_a_classification(treasurer_client: Client) -> None:
    for name in ("Family A", "Family B"):
        payload = TARIFF_POST | {"name": name, "classification": "family"}
        assert treasurer_client.post(FEES, payload).status_code == 302
    assert TariffVersion.objects.filter(classification="family").count() == 2


def test_first_classification_wins_without_changing_tariff_metadata_or_assignment(
    treasurer_client: Client, treasurer: User, tariff: TariffVersion
) -> None:
    family = Contract.objects.create(kind="family")
    FeeAssignment.objects.create(
        contract=family, tariff=tariff, year=tariff.year, created_by=treasurer
    )
    tariffs_before, *rest_before = state()

    assert treasurer_client.post(FEES, classify_post(tariff, "passive")).status_code == 302
    after_first_write = state()
    tariffs_after, *rest_after = after_first_write
    assert tariffs_after == [tariffs_before[0] | {"classification": "passive"}]
    assert rest_after == rest_before

    assert treasurer_client.post(FEES, classify_post(tariff, "family")).status_code == 409
    assert state() == after_first_write


@pytest.mark.parametrize("classification", [None, "", "unknown", "invalid"])
def test_classification_post_rejects_non_explicit_values_without_writes(
    treasurer_client: Client, tariff: TariffVersion, classification: str | None
) -> None:
    payload = classify_post(tariff, classification or "")
    if classification is None:
        del payload["classification"]
    before = state()

    assert treasurer_client.post(FEES, payload).status_code == 400
    assert state() == before


@pytest.mark.parametrize("tariff_id", [None, "not-an-id"])
def test_classification_post_rejects_invalid_tariff_id_without_writes(
    treasurer_client: Client, tariff: TariffVersion, tariff_id: str | None
) -> None:
    payload = classify_post(tariff, "family")
    if tariff_id is None:
        del payload["tariff_id"]
    else:
        payload["tariff_id"] = tariff_id
    before = state()

    assert treasurer_client.post(FEES, payload).status_code == 400
    assert state() == before


@pytest.mark.parametrize("role", [None, "", *(role for role in ROLES if role != "treasurer")])
def test_classification_post_is_treasurer_only(tariff: TariffVersion, role: str | None) -> None:
    client = Client()
    if role is not None:
        sign_in(client, role)
    before = state()

    response = client.post(FEES, classify_post(tariff, "family"))

    if role is None:
        assert response.status_code == 302
        redirect = urlsplit(response["Location"])
        assert redirect.path == reverse("login")
        assert parse_qs(redirect.query)["next"] == [FEES]
    else:
        assert response.status_code == 403
    assert state() == before


def test_database_rejects_invalid_tariff_classification(tariff: TariffVersion) -> None:
    before = state()

    with pytest.raises(IntegrityError), transaction.atomic():
        TariffVersion.objects.filter(pk=tariff.pk).update(classification="invalid")

    assert state() == before


@pytest.mark.parametrize(
    ("classification", "expected_issue"),
    [(None, UNKNOWN_ISSUE), ("family", None)]
    + [(value, NON_FAMILY_ISSUE) for value in ("active", "passive", "other")],
)
def test_age_review_uses_explicit_tariff_classification_without_inference_or_writes(
    treasurer_client: Client,
    treasurer: User,
    tariff: TariffVersion,
    classification: str | None,
    expected_issue: str | None,
) -> None:
    family = Contract.objects.create(kind="family")
    add_member(family, "Jule")
    payer = Person.objects.create(first_name="Romy", last_name="Musterzahler")
    PayerAssignment.objects.create(contract=family, person=payer, start=START)
    if classification is not None:
        TariffVersion.objects.filter(pk=tariff.pk).update(classification=classification)
    FeeAssignment.objects.create(
        contract=family, tariff=tariff, year=tariff.year, created_by=treasurer
    )
    before = review_state()

    response = treasurer_client.get(AGE_REVIEW, {"as_of": REVIEW_DATE.isoformat()})

    assert response.status_code == 200
    assert CHILD_NAME in response.text
    assert tariff.name in response.text
    assert "Tarif fehlt" not in response.text
    assert {issue for issue in (UNKNOWN_ISSUE, NON_FAMILY_ISSUE) if issue in response.text} == (
        {expected_issue} if expected_issue else set()
    )
    assert review_state() == before
