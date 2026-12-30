"""Exercise collection scheduling and planning with synthetic contracts."""

import re
from datetime import date
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse
from django.utils.html import escape

from app_tests.test_contracts import sign_in
from app_tests.test_fee_views import state as fee_state
from config.access import ROLES
from config.club.collections import CalendarRow
from config.club.models import (
    CollectionPlan,
    CollectionSchedule,
    Contract,
    ContractMember,
    FeeAssignment,
    FeeException,
    Mandate,
    Member,
    Membership,
    PayerAssignment,
    Person,
    TariffVersion,
)

pytestmark = pytest.mark.django_db

COLLECTIONS = "/fees/collections/"
YEAR = 2025
SECOND_DATE = date(YEAR, 12, 1)
ENTRY_DATE = date(YEAR, 8, 1)
SCHEDULE_POST = {"year": str(YEAR), "second_date": SECOND_DATE.isoformat()}
CONFIRMED_SEPA = {
    "method": "sepa",
    "coverage_confirmed": "on",
    "transitions_confirmed": "on",
}


def detail(assignment: FeeAssignment) -> str:
    return f"{COLLECTIONS}{assignment.pk}/"


@pytest.fixture
def treasurer_client(client: Client) -> Client:
    sign_in(client, "treasurer")
    return client


@pytest.fixture
def treasurer(treasurer_client: Client) -> User:
    return User.objects.get(pk=treasurer_client.session["_auth_user_id"])


def make_assignment(
    tariff: TariffVersion, actor: User, *, number: str, start: date
) -> FeeAssignment:
    contract = Contract.objects.create(kind="individual")
    person = Person.objects.create(first_name="Synthetic", last_name=f"Member {number}")
    member = Member.objects.create(number=number, person=person)
    Membership.objects.create(member=member, start=start)
    ContractMember.objects.create(contract=contract, member=member, role="individual", start=start)
    PayerAssignment.objects.create(contract=contract, person=person, start=start)
    return FeeAssignment.objects.create(
        contract=contract, tariff=tariff, year=tariff.year, created_by=actor
    )


@pytest.fixture
def assignment(treasurer: User) -> FeeAssignment:
    tariff = TariffVersion.objects.create(
        name="Synthetic collection tariff",
        year=YEAR,
        annual_date=date(YEAR, 4, 15),
        late_date=date(YEAR, 7, 1),
        full_amount=Decimal("83.40"),
        late_amount=Decimal("27.15"),
        source="Synthetic club resolution",
        created_by=treasurer,
    )
    return make_assignment(tariff, treasurer, number="0041", start=ENTRY_DATE)


def make_mandate(assignment: FeeAssignment, *, end: date | None = None) -> Mandate:
    payer = PayerAssignment.objects.get(contract=assignment.contract)
    return Mandate.objects.create(
        payer=payer,
        payer_name="Synthetic Test Payer",
        reference=f"TEST-COLLECTION-{assignment.pk}",
        signed=payer.start,
        start=payer.start,
        end=end,
    )


@pytest.fixture
def schedule(treasurer: User) -> CollectionSchedule:
    return CollectionSchedule.objects.create(
        year=YEAR, second_date=SECOND_DATE, updated_by=treasurer
    )


def state() -> tuple[list[dict[str, object]], ...]:
    return fee_state() + tuple(
        list(model.objects.order_by("pk").values())
        for model in (CollectionSchedule, CollectionPlan, PayerAssignment, Mandate)
    )


@pytest.mark.parametrize("role", [None, "", *(role for role in ROLES if role != "treasurer")])
def test_collection_pages_and_actions_require_treasurer(
    assignment: FeeAssignment, schedule: CollectionSchedule, role: str | None
) -> None:
    client = Client()
    if role is not None:
        sign_in(client, role)
    make_mandate(assignment)
    before = state()
    path = detail(assignment)
    for url, payload in (
        (COLLECTIONS, None),
        (path, None),
        (COLLECTIONS, SCHEDULE_POST | {"allow_other": "on"}),
        (path, CONFIRMED_SEPA | {"action": "check"}),
        (path, CONFIRMED_SEPA | {"action": "save"}),
    ):
        response = client.get(url) if payload is None else client.post(url, payload)
        assert response.status_code == (302 if role is None else 403)
        if role is None:
            redirect = urlsplit(response["Location"])
            assert redirect.path == reverse("login")
            assert parse_qs(redirect.query)["next"] == [url]
        assert state() == before


def test_collection_posts_require_csrf(
    treasurer: User, assignment: FeeAssignment, schedule: CollectionSchedule
) -> None:
    make_mandate(assignment)
    client = Client(enforce_csrf_checks=True)
    client.force_login(treasurer)
    before = state()
    for path in (COLLECTIONS, detail(assignment)):
        assert client.get(path).status_code == 200
    assert state() == before
    requests = (
        (COLLECTIONS, SCHEDULE_POST, 302),
        (detail(assignment), CONFIRMED_SEPA | {"action": "check"}, 200),
        (detail(assignment), CONFIRMED_SEPA | {"action": "save"}, 302),
    )
    for path, payload, _ in requests:
        assert client.post(path, payload).status_code == 403
        assert state() == before
    csrf = client.cookies[settings.CSRF_COOKIE_NAME].value
    for path, payload, expected in requests:
        assert client.post(path, payload | {"csrfmiddlewaretoken": csrf}).status_code == expected
    plan = CollectionPlan.objects.get()
    assert (plan.assignment, plan.method, plan.manual_date) == (assignment, "sepa", None)


def test_schedule_post_creates_and_updates_one_year(
    treasurer_client: Client, treasurer: User
) -> None:
    assert treasurer_client.get(COLLECTIONS).status_code == 200
    assert not CollectionSchedule.objects.exists()
    assert treasurer_client.post(COLLECTIONS, SCHEDULE_POST).status_code == 302
    schedule = CollectionSchedule.objects.get()
    assert (schedule.year, schedule.second_date, schedule.allow_other) == (YEAR, SECOND_DATE, False)
    assert schedule.updated_by == treasurer

    changed = SCHEDULE_POST | {"second_date": "2025-11-20", "allow_other": "on"}
    assert treasurer_client.post(COLLECTIONS, changed).status_code == 302
    updated = CollectionSchedule.objects.get()
    assert updated.pk == schedule.pk
    assert updated.year == YEAR
    assert updated.second_date == date(YEAR, 11, 20)
    assert updated.allow_other is True
    assert updated.updated_by == treasurer

    assert treasurer_client.post(COLLECTIONS, SCHEDULE_POST).status_code == 302
    assert CollectionSchedule.objects.get().allow_other is False


def test_schedule_uses_december_first_when_checked_with_blank_date(
    treasurer_client: Client, treasurer: User
) -> None:
    payload = {"year": str(YEAR), "second_date": "", "use_december": "on"}
    assert treasurer_client.post(COLLECTIONS, payload).status_code == 302
    schedule = CollectionSchedule.objects.get(year=YEAR)
    assert schedule.second_date == SECOND_DATE
    assert schedule.updated_by == treasurer


def test_schedule_rejects_december_choice_with_explicit_date(
    treasurer_client: Client, schedule: CollectionSchedule
) -> None:
    before = state()
    payload = SCHEDULE_POST | {
        "second_date": date(YEAR, 11, 20).isoformat(),
        "use_december": "on",
        "allow_other": "on",
    }
    response = treasurer_client.post(COLLECTIONS, payload)
    assert response.status_code == 200
    assert response.context["form"].non_field_errors()
    assert state() == before


@pytest.mark.parametrize(
    "invalid",
    [
        {"year": "not-a-year"},
        {"second_date": ""},
        {"second_date": "2025-02-30"},
        {"second_date": "2026-12-01"},
    ],
)
def test_invalid_schedule_does_not_change_data(
    treasurer_client: Client, schedule: CollectionSchedule, invalid: dict[str, str]
) -> None:
    before = state()
    response = treasurer_client.post(COLLECTIONS, SCHEDULE_POST | {"allow_other": "on"} | invalid)
    assert response.status_code == 200
    assert state() == before


@pytest.mark.parametrize(
    ("overrides", "mandate_end", "has_mandate", "status"),
    [
        pytest.param({}, None, True, "planned", id="scheduled-sepa"),
        pytest.param({}, None, False, "review", id="missing-mandate"),
        pytest.param({"coverage_confirmed": ""}, None, True, "review", id="unconfirmed-coverage"),
        pytest.param(
            {"transitions_confirmed": ""}, None, True, "review", id="unconfirmed-transitions"
        ),
        pytest.param({"covered_until": "2025-12-31"}, None, True, "excluded", id="covered"),
        pytest.param({"manual_date": "2025-07-31"}, None, True, "review", id="before-effective"),
        pytest.param(
            {"manual_date": "2026-01-15"}, SECOND_DATE, True, "review", id="expired-at-manual-date"
        ),
    ],
)
def test_sepa_check_is_read_only_and_non_planned_save_is_blocked(
    treasurer_client: Client,
    assignment: FeeAssignment,
    schedule: CollectionSchedule,
    overrides: dict[str, str],
    mandate_end: date | None,
    has_mandate: bool,
    status: str,
) -> None:
    if has_mandate:
        make_mandate(assignment, end=mandate_end)
    payload = {field: value for field, value in (CONFIRMED_SEPA | overrides).items() if value}
    before = state()
    path = detail(assignment)
    response = treasurer_client.post(path, payload | {"action": "check"})
    assert response.status_code == 200
    assert response.context["result"].status == status
    assert state() == before
    if status != "planned":
        assert treasurer_client.post(path, payload | {"action": "save"}).status_code == 200
        assert state() == before


def test_manual_sepa_checks_and_saves_at_effective_date_or_in_next_year(
    treasurer_client: Client,
    treasurer: User,
    assignment: FeeAssignment,
    schedule: CollectionSchedule,
) -> None:
    make_mandate(assignment)
    path = detail(assignment)
    plan_pk = None
    for manual_date in (ENTRY_DATE, date(YEAR + 1, 1, 15), date(YEAR + 1, 1, 15)):
        payload = CONFIRMED_SEPA | {"manual_date": manual_date.isoformat()}
        before = state()
        response = treasurer_client.post(path, payload | {"action": "check"})
        assert response.status_code == 200
        assert response.context["result"].status == "planned"
        assert state() == before
        assert treasurer_client.post(path, payload | {"action": "save"}).status_code == 302
        plan = CollectionPlan.objects.get()
        assert plan.assignment == assignment
        assert (plan.method, plan.manual_date, plan.updated_by) == ("sepa", manual_date, treasurer)
        if plan_pk is None:
            plan_pk = plan.pk
        assert plan.pk == plan_pk

    before = state()
    invalid = CONFIRMED_SEPA | {"action": "save", "manual_date": "2025-07-31"}
    assert treasurer_client.post(path, invalid).status_code == 200
    assert state() == before


def test_other_requires_opt_in_and_blank_manual_date(
    treasurer_client: Client,
    treasurer: User,
    assignment: FeeAssignment,
    schedule: CollectionSchedule,
) -> None:
    path = detail(assignment)
    payload = CONFIRMED_SEPA | {"method": "other", "manual_date": ""}
    before = state()
    assert treasurer_client.post(path, payload | {"action": "save"}).status_code == 200
    assert state() == before

    enabled = SCHEDULE_POST | {"allow_other": "on"}
    assert treasurer_client.post(COLLECTIONS, enabled).status_code == 302
    before = state()
    invalid = payload | {"manual_date": ENTRY_DATE.isoformat()}
    assert treasurer_client.post(path, invalid | {"action": "save"}).status_code == 200
    assert state() == before
    assert treasurer_client.post(path, payload | {"action": "check"}).status_code == 200
    assert state() == before
    assert treasurer_client.post(path, payload | {"action": "save"}).status_code == 302
    plan = CollectionPlan.objects.get()
    assert plan.assignment == assignment
    assert (plan.method, plan.manual_date, plan.updated_by) == ("other", None, treasurer)


def test_listing_keeps_saved_other_plan_excluded_after_opt_in_is_disabled(
    treasurer_client: Client, assignment: FeeAssignment, schedule: CollectionSchedule
) -> None:
    make_mandate(assignment)
    enabled = SCHEDULE_POST | {"allow_other": "on"}
    assert treasurer_client.post(COLLECTIONS, enabled).status_code == 302
    payload = CONFIRMED_SEPA | {"method": "other", "action": "save"}
    assert treasurer_client.post(detail(assignment), payload).status_code == 302
    plan = CollectionPlan.objects.get(assignment=assignment)
    assert plan.method == "other"

    assert treasurer_client.post(COLLECTIONS, SCHEDULE_POST).status_code == 302
    schedule.refresh_from_db()
    assert schedule.allow_other is False
    before = state()

    response = treasurer_client.get(COLLECTIONS)
    assert response.status_code == 200
    other = response.context["other"]
    assert isinstance(other, list)
    (row,) = other
    assert isinstance(row, CalendarRow)
    assert row.assignment == assignment
    assert row.plan == plan
    assert row.needs_review is True
    assert row.target is None
    assert response.context["regular"] == []
    assert response.context["follow_up"] == []
    assert state() == before


@pytest.mark.parametrize("has_expired_mandate", [False, True], ids=["missing", "expired"])
def test_listing_marks_regular_row_without_valid_mandate_for_review(
    treasurer_client: Client,
    assignment: FeeAssignment,
    schedule: CollectionSchedule,
    has_expired_mandate: bool,
) -> None:
    if has_expired_mandate:
        make_mandate(assignment, end=date(YEAR, 11, 30))
    response = treasurer_client.get(COLLECTIONS)
    assert response.status_code == 200
    (row,) = response.context["regular"]
    assert row.assignment == assignment
    assert row.target is None
    assert row.needs_review is True
    assert response.context["follow_up"] == []


@pytest.mark.parametrize(
    "kind",
    [
        FeeException.Kind.WAIVER,
        FeeException.Kind.HONORARY,
        FeeException.Kind.DEFERRAL,
        pytest.param(FeeException.Kind.REDUCTION, id="reduction-to-zero"),
        pytest.param(None, id="zero-tariff"),
    ],
)
def test_listing_suppresses_target_for_non_collectible_fees_with_valid_mandate(
    treasurer_client: Client,
    assignment: FeeAssignment,
    schedule: CollectionSchedule,
    kind: FeeException.Kind | None,
) -> None:
    make_mandate(assignment)
    baseline = treasurer_client.get(COLLECTIONS)
    assert baseline.status_code == 200
    (row,) = baseline.context["regular"]
    assert row.target == schedule.second_date
    assert row.needs_review is False

    if kind is None:
        tariff = assignment.tariff
        tariff.full_amount = tariff.late_amount = Decimal("0.00")
        tariff.save(update_fields=["full_amount", "late_amount"])
    else:
        FeeException.objects.create(
            contract=assignment.contract,
            start=assignment.tariff.annual_date,
            end=date(YEAR, 12, 31),
            kind=kind,
            amount=Decimal("0.00") if kind == FeeException.Kind.REDUCTION else None,
            reason="Synthetic fee exception",
            created_by=assignment.created_by,
        )

    response = treasurer_client.get(COLLECTIONS)
    assert response.status_code == 200
    (row,) = response.context["regular"]
    assert row.assignment == assignment
    assert row.target is None
    assert row.needs_review is True
    assert row.reason.strip()
    assert escape(row.reason) in response.content.decode(response.charset)


@pytest.mark.parametrize("annual_day", [1, 2], ids=["equal", "later"])
def test_listing_warns_when_second_date_is_stale(
    treasurer_client: Client,
    assignment: FeeAssignment,
    schedule: CollectionSchedule,
    annual_day: int,
) -> None:
    tariff = assignment.tariff
    tariff.annual_date = schedule.second_date.replace(day=annual_day)
    tariff.late_date = date(YEAR, 12, 31)
    tariff.save(update_fields=["annual_date", "late_date"])

    response = treasurer_client.get(COLLECTIONS)
    assert response.status_code == 200
    assert YEAR in response.context["stale_years"]
    assert (
        "Der zweite Termin muss im Beitragsjahr nach dem Jahreslauf liegen."
        in response.content.decode(response.charset)
    )


def test_listing_keeps_late_follow_up_visible_before_any_plan_is_saved(
    treasurer_client: Client,
    treasurer: User,
    assignment: FeeAssignment,
    schedule: CollectionSchedule,
) -> None:
    late = make_assignment(assignment.tariff, treasurer, number="0042", start=date(YEAR, 12, 2))
    make_mandate(assignment)
    make_mandate(late)
    before = state()
    response = treasurer_client.get(COLLECTIONS)
    assert response.status_code == 200
    html = response.content.decode(response.charset)
    heading = re.search(r"<(h[1-6])\b[^>]*>[^<]*Nachlauf.*?</\1>", html, re.IGNORECASE | re.DOTALL)
    assert heading is not None
    follow_up = re.split(rf"<{heading[1]}\b", html[heading.end() :], maxsplit=1)[0]
    assert f'href="{detail(assignment)}"' in html
    assert f'href="{detail(late)}"' in follow_up
    assert treasurer_client.get(detail(late)).status_code == 200

    path = detail(late)
    response = treasurer_client.post(path, CONFIRMED_SEPA | {"action": "check"})
    assert response.status_code == 200
    assert response.context["result"].status == "follow_up"
    assert treasurer_client.post(path, CONFIRMED_SEPA | {"action": "save"}).status_code == 200
    assert state() == before


def test_listing_keeps_late_case_in_follow_up_after_manual_date_is_saved(
    treasurer_client: Client,
    treasurer: User,
    assignment: FeeAssignment,
    schedule: CollectionSchedule,
) -> None:
    late = make_assignment(assignment.tariff, treasurer, number="0042", start=date(YEAR, 12, 2))
    make_mandate(assignment)
    make_mandate(late)
    manual_date = date(YEAR + 1, 1, 15)
    payload = CONFIRMED_SEPA | {"action": "save", "manual_date": manual_date.isoformat()}
    assert treasurer_client.post(detail(late), payload).status_code == 302
    plan = CollectionPlan.objects.get(assignment=late)
    assert plan.manual_date == manual_date

    response = treasurer_client.get(COLLECTIONS)
    assert response.status_code == 200
    assert [row.assignment for row in response.context["regular"]] == [assignment]
    (row,) = response.context["follow_up"]
    assert row.assignment == late
    assert row.plan == plan
    assert row.target == manual_date
