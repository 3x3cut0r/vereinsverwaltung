"""Exercise Treasury age timing and its read-only effect on age review."""

from datetime import date
from importlib import import_module
from urllib.parse import parse_qs, urlsplit

import pytest
from django.apps import apps
from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from app_tests.test_age_review import AGE_REVIEW, CHILD_NAME, add_member, review_state
from app_tests.test_age_targets import classified_tariff
from app_tests.test_age_targets import review_family as review_family
from app_tests.test_contracts import sign_in
from app_tests.test_fee_views import treasurer as treasurer
from app_tests.test_fee_views import treasurer_client as treasurer_client
from config.access import ROLES
from config.club.models import Contract

SETTINGS_URL = "/fees/age-settings/"


def timing_rows() -> list[tuple[int, str, bool]]:
    model = apps.get_model("club", "AgeTiming")
    return list(model.objects.values_list("pk", "timing", "child_switch"))


def fee_state() -> tuple[list[dict[str, object]], ...]:
    targets = apps.get_model("club", "AgeTarget")
    return (*review_state(), list(targets.objects.order_by("pk").values()))


@pytest.mark.parametrize("age", [18, 65])
@pytest.mark.parametrize(("month", "day"), [(1, 1), (6, 15), (12, 31)])
@pytest.mark.parametrize("timing", ["next_year", "birthday"])
def test_effective_date_for_each_threshold(age: int, month: int, day: int, timing: str) -> None:
    effective_date = import_module("config.club.age_timing").effective_date
    expected = date(2027, 1, 1) if timing == "next_year" else date(2026, month, day)

    assert effective_date(date(2026 - age, month, day), age, timing) == expected


@pytest.mark.parametrize("age", [18, 65])
@pytest.mark.parametrize("timing", ["next_year", "birthday"])
def test_leap_day_has_no_effective_date(age: int, timing: str) -> None:
    effective_date = import_module("config.club.age_timing").effective_date

    assert effective_date(date(2004, 2, 29), age, timing) is None


@pytest.mark.django_db
def test_named_settings_get_is_read_only_and_post_updates_one_row(treasurer_client: Client) -> None:
    assert reverse("age-settings") == SETTINGS_URL
    before = fee_state()
    initial = timing_rows()
    response = treasurer_client.get(SETTINGS_URL)
    assert response.status_code == 200
    assert 'name="timing"' in response.text
    assert timing_rows() == initial
    assert fee_state() == before

    for timing in ("birthday", "birthday", "next_year"):
        assert treasurer_client.post(SETTINGS_URL, {"timing": timing}).status_code == 302
        saved = timing_rows()
        [(_, saved_timing, enabled)] = saved
        assert not enabled
        assert saved_timing == timing
        assert fee_state() == before
        assert treasurer_client.get(SETTINGS_URL).status_code == 200
        assert timing_rows() == saved
        assert fee_state() == before


@pytest.mark.django_db
@pytest.mark.parametrize("payload", [{}, {"timing": ""}, {"timing": "unknown"}])
def test_invalid_timing_returns_bad_request_without_writes(
    treasurer_client: Client, payload: dict[str, str]
) -> None:
    assert treasurer_client.post(SETTINGS_URL, {"timing": "birthday"}).status_code == 302
    before = timing_rows(), fee_state()

    assert treasurer_client.post(SETTINGS_URL, payload).status_code == 400
    assert (timing_rows(), fee_state()) == before


@pytest.mark.django_db
@pytest.mark.parametrize("role", [None, "", *(role for role in ROLES if role != "treasurer")])
def test_only_treasury_can_read_or_change_timing(role: str | None) -> None:
    client = Client()
    if role is not None:
        sign_in(client, role)
    before = timing_rows(), fee_state()

    payload = {"timing": "birthday", "child_switch": "on"}
    for response in (client.get(SETTINGS_URL), client.post(SETTINGS_URL, payload)):
        if role is None:
            assert response.status_code == 302
            redirect = urlsplit(response["Location"])
            assert redirect.path == reverse("login")
            assert parse_qs(redirect.query)["next"] == [SETTINGS_URL]
        else:
            assert response.status_code == 403
    assert (timing_rows(), fee_state()) == before


@pytest.mark.django_db
def test_treasury_timing_post_requires_csrf(treasurer: User) -> None:
    client = Client(enforce_csrf_checks=True)
    client.force_login(treasurer)
    assert client.get(SETTINGS_URL).status_code == 200
    before = timing_rows(), fee_state()
    payload = {"timing": "birthday", "child_switch": "on"}

    assert client.post(SETTINGS_URL, payload).status_code == 403
    assert (timing_rows(), fee_state()) == before

    csrf = client.cookies[settings.CSRF_COOKIE_NAME].value
    assert client.post(SETTINGS_URL, payload | {"csrfmiddlewaretoken": csrf}).status_code == 302
    [(_, saved_timing, enabled)] = timing_rows()
    assert enabled
    assert saved_timing == "birthday"
    assert fee_state() == before[1]


@pytest.mark.django_db
def test_child_switch_only_changes_settings(
    treasurer_client: Client, review_family: Contract
) -> None:
    add_member(review_family, "Jule", birth=date(2008, 6, 15))
    before = fee_state()
    query = {"as_of": "2026-12-31"}
    assert "Kinderwechsel: aus" in treasurer_client.get(AGE_REVIEW, query).text
    assert not timing_rows()
    for value, label in (("on", "ein"), ("off", "aus")):
        payload = {"timing": "birthday", "child_switch": value}
        assert treasurer_client.post(SETTINGS_URL, payload).status_code == 302
        for invalid in ("", "bad", ["on", "off"]):
            data = {"timing": "next_year", "child_switch": invalid}
            assert treasurer_client.post(SETTINGS_URL, data).status_code == 400
        response = treasurer_client.get(SETTINGS_URL)
        assert 'name="child_switch"' in response.text
        form = response.context["form"]
        assert form["child_switch"].value() == value
        review = treasurer_client.get(AGE_REVIEW, query).text
        assert f"Kinderwechsel: {label}" in review
        assert CHILD_NAME in review
        assert "15.06.2026" in review
        assert fee_state() == before


@pytest.mark.django_db
def test_review_switches_effective_date_and_target_year_and_back_without_applying_changes(
    treasurer_client: Client, treasurer: User, review_family: Contract
) -> None:
    add_member(review_family, "Jule", birth=date(2008, 6, 15))
    targets = apps.get_model("club", "AgeTarget")
    current = classified_tariff(treasurer, "active", 2026, name="Aktivtarif Geburtstagsjahr")
    following = classified_tariff(treasurer, "active", 2027, name="Aktivtarif Folgejahr")
    for tariff in (current, following):
        targets.objects.create(year=tariff.year, age=18, tariff=tariff, created_by=treasurer)
    before = fee_state()

    for timing, expected_date, expected, other in (
        (None, "01.01.2027", following, current),
        ("birthday", "15.06.2026", current, following),
        ("next_year", "01.01.2027", following, current),
    ):
        if timing is not None:
            assert treasurer_client.post(SETTINGS_URL, {"timing": timing}).status_code == 302
            assert fee_state() == before
        saved = timing_rows()

        response = treasurer_client.get(AGE_REVIEW, {"as_of": "2026-12-31"})

        assert response.status_code == 200
        for text in (CHILD_NAME, expected_date, expected.name):
            assert text in response.text
        assert other.name not in response.text
        assert fee_state() == before
        assert timing_rows() == saved
