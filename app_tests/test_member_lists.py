"""Exercise member lists, detail navigation, and access through workspace URLs."""

from __future__ import annotations

import re
from datetime import date
from html.parser import HTMLParser
from typing import cast
from urllib.parse import parse_qs, urljoin, urlsplit

import pytest
from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.paginator import Page
from django.test import Client

from config.club.models import (
    Affiliation,
    Contract,
    ContractMember,
    Department,
    Member,
    Membership,
    PayerAssignment,
    Person,
)

pytestmark = pytest.mark.django_db

LIST_URL = "/members/"
NEW_URL = "/members/new/"
FIELDS_URL = "/members/fields/"
JOINED = date(2024, 1, 1)
CUTOFF = date(2024, 12, 31)
AS_OF = date(2025, 6, 15)
SEARCH_LIMIT = 16


def sign_in(client: Client, *roles: str) -> User:
    user = User.objects.create_user(username="test-member-reader")
    user.groups.add(*(Group.objects.create(name=role) for role in roles))
    client.force_login(user)
    return user


def detail_url(member: Member) -> str:
    return f"{LIST_URL}{member.pk}/"


def member_urls(member: Member) -> tuple[str, ...]:
    detail = detail_url(member)
    return LIST_URL, detail, NEW_URL, f"{detail}edit/", f"{detail}history/"


def create_membership(
    number: str, last_name: str, *, start: date = JOINED, end: date | None = None
) -> Membership:
    person = Person.objects.create(first_name="Alex", last_name=last_name)
    member = Member.objects.create(number=number, person=person)
    return Membership.objects.create(member=member, start=start, end=end)


def get_page(client: Client, **params: str | int) -> Page[Member]:
    response = client.get(LIST_URL, params)
    assert response.status_code == 200
    return cast("Page[Member]", response.context["page_obj"])


def submit_search(client: Client, **fields: str | int) -> str:
    response = client.post(LIST_URL, fields)
    assert response.status_code == 302
    location = response["Location"]
    assert urlsplit(location).path == LIST_URL
    return location


class Links(HTMLParser):
    def __init__(self, html: str, base: str) -> None:
        super().__init__()
        self.urls: list[str] = []
        self.base = base
        self.feed(html)
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            self.urls.extend(
                urljoin(self.base, value) for name, value in attrs if name == "href" and value
            )


@pytest.fixture
def member() -> Member:
    return create_membership("0007", "Muster").member


@pytest.fixture
def large_roster() -> tuple[list[Member], Department]:
    numbers = range(650, 0, -1)
    people = Person.objects.bulk_create(
        Person(first_name="Alex", last_name={1: "Zimmer", 650: "Alber"}.get(n, "Müller"))
        for n in numbers
    )
    members = Member.objects.bulk_create(
        Member(number=f"{n:04d}", person=person) for n, person in zip(numbers, people, strict=True)
    )
    memberships = Membership.objects.bulk_create(
        Membership(member=member, start=JOINED) for member in members
    )
    department = Department.objects.create(name="Turnen")
    Affiliation.objects.bulk_create(
        Affiliation(membership=membership, department=department, start=JOINED)
        for membership in memberships
    )
    return members, department


def test_paginates_650_members_in_stable_number_and_name_order(
    client: Client, large_roster: tuple[list[Member], Department]
) -> None:
    sign_in(client, "membership")
    members, _ = large_roster

    def read_page(sort: str, page_number: int) -> list[str]:
        page = get_page(client, sort=sort, page=page_number)
        assert page.number == page_number
        assert page.paginator.count == 650
        assert page.paginator.num_pages == 13
        assert len(page.object_list) == 50
        return [member.number for member in page]

    number_order = [value for n in range(1, 14) for value in read_page("number", n)]
    assert number_order == sorted(member.number for member in members)

    name_pages = {n: read_page("name", n) for n in range(1, 14)}
    name_order = [value for values in name_pages.values() for value in values]
    assert sorted(name_order) == number_order
    assert name_order[0] == "0650"
    assert name_order[-1] == "0001"
    for n in range(13, 0, -1):
        assert read_page("name", n) == name_pages[n]


def test_number_filter_is_exact_text_including_leading_zeros(
    client: Client, member: Member
) -> None:
    sign_in(client, "membership")
    unpadded = create_membership("7", "Beispiel").member
    create_membership("00070", "Andere")

    padded_page = client.get(submit_search(client, number="0007")).context["page_obj"]
    unpadded_page = client.get(submit_search(client, number="7")).context["page_obj"]
    assert list(padded_page.object_list) == [member]
    assert list(unpadded_page.object_list) == [unpadded]


def test_search_post_requires_csrf_and_redirects_without_name_or_number(member: Member) -> None:
    client = Client(enforce_csrf_checks=True)
    sign_in(client, "membership")
    listing = client.get(LIST_URL)
    assert b'method="post"' in listing.content
    assert b'name="csrfmiddlewaretoken"' in listing.content
    fields = {"q": "Muster", "number": "0007"}
    assert client.post(LIST_URL, fields).status_code == 403

    location = submit_search(
        client, **fields, csrfmiddlewaretoken=client.cookies[settings.CSRF_COOKIE_NAME].value
    )
    query = parse_qs(urlsplit(location).query)
    assert set(query) == {"search"}
    assert len(query["search"]) == 1
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", query["search"][0])
    result = client.get(location)
    assert result.status_code == 200
    assert list(result.context["page_obj"].object_list) == [member]
    assert result.context["query"] == fields["q"]
    assert result.context["number"] == fields["number"]
    assert all(
        set(parse_qs(urlsplit(url).query)) <= {"search"}
        for url in Links(result.content.decode(), LIST_URL).urls
    )


def test_search_handle_is_session_bound_even_for_the_same_user(
    client: Client, member: Member
) -> None:
    user = sign_in(client, "membership")
    location = submit_search(client, q="Muster")
    other_session = Client()
    other_session.force_login(user)

    assert client.get(location).status_code == 200
    assert other_session.get(location).status_code == 404
    assert other_session.get(f"{detail_url(member)}?{urlsplit(location).query}").status_code == 404
    assert client.get(LIST_URL, {"search": "unknown"}).status_code == 404
    assert client.get(f"{LIST_URL}?search=").status_code == 404
    assert client.get(f"{location}&search=unknown").status_code == 404


def test_session_keeps_only_recent_searches(client: Client) -> None:
    sign_in(client, "membership")
    searches = [submit_search(client, q=f"Name {i}") for i in range(SEARCH_LIMIT + 1)]

    assert len(set(searches)) == SEARCH_LIMIT + 1
    assert client.get(searches[0]).status_code == 404
    for location in searches[1:]:
        assert client.get(location).status_code == 200


@pytest.mark.parametrize("evicted", [False, True])
def test_admission_from_search_redirects_to_saved_member(client: Client, evicted: bool) -> None:
    sign_in(client, "membership")
    location = submit_search(client, q="Muster", sort="name")
    listing = client.get(location)
    assert listing.status_code == 200
    admission_url = next(
        url
        for url in Links(listing.content.decode(), location).urls
        if urlsplit(url).path == NEW_URL
    )
    original_query = parse_qs(urlsplit(location).query)
    assert parse_qs(urlsplit(admission_url).query) == original_query
    assert client.get(admission_url).status_code == 200

    if evicted:
        for i in range(SEARCH_LIMIT):
            submit_search(client, q=f"Name {i}")
        assert client.get(location).status_code == 404

    response = client.post(
        admission_url,
        {"first_name": "Mara", "last_name": "Beispiel", "start": JOINED.isoformat()},
        follow=True,
    )
    saved = Member.objects.get(person__first_name="Mara", person__last_name="Beispiel")
    assert response.status_code == 200
    [(redirect_url, status)] = response.redirect_chain
    assert status == 302
    assert urlsplit(redirect_url).path == detail_url(saved)
    expected_query = {"sort": ["name"]} if evicted else original_query
    assert parse_qs(urlsplit(redirect_url).query) == expected_query
    assert Membership.objects.get(member=saved).start == JOINED
    if evicted:
        assert client.get(f"{detail_url(saved)}?{urlsplit(location).query}").status_code == 404


def test_filter_only_post_needs_no_handle_and_get_ignores_raw_search(
    client: Client, member: Member
) -> None:
    sign_in(client, "membership")
    location = submit_search(client, q=" ", number="", status="active", page=2)
    assert location == f"{LIST_URL}?status=active"
    response = client.get(LIST_URL, {"q": "Nichtvorhanden", "number": "123456"})
    assert response.status_code == 200
    assert list(response.context["page_obj"].object_list) == [member]
    assert {"q", "number"}.isdisjoint(
        key
        for url in Links(response.content.decode(), LIST_URL).urls
        for key in parse_qs(urlsplit(url).query)
    )


def test_combines_name_status_and_department_filters_at_requested_date(client: Client) -> None:
    sign_in(client, "membership")
    target = Department.objects.create(name="Turnen")
    other = Department.objects.create(name="Tennis")

    match = create_membership("0001", "Müller", start=date(2025, 1, 1))
    wrong_name = create_membership("0002", "Maier", start=date(2025, 1, 1))
    expired = create_membership("0003", "Müller")
    ended = create_membership("0004", "Müller", end=CUTOFF)
    wrong_department = create_membership("0005", "Müller")
    future = create_membership("0006", "Müller", start=date(2025, 7, 1))
    for membership in (match, wrong_name, future):
        Affiliation.objects.create(membership=membership, department=target, start=membership.start)
    for membership in (expired, ended):
        Affiliation.objects.create(
            membership=membership, department=target, start=JOINED, end=CUTOFF
        )
    Affiliation.objects.create(membership=wrong_department, department=other, start=JOINED)

    filters = {"status": "active", "department": target.pk}
    location = submit_search(client, q="üll")
    search = parse_qs(urlsplit(location).query)["search"][0]
    current = get_page(client, search=search, **filters, date=AS_OF.isoformat())
    assert current.paginator.count == 1
    assert list(current.object_list) == [match.member]

    historical = get_page(client, search=search, **filters, date="2024-06-15")
    assert {member.pk for member in historical} == {expired.member.pk, ended.member.pk}

    location = submit_search(client, number=ended.member.number)
    search = parse_qs(urlsplit(location).query)["search"][0]
    inactive = get_page(client, search=search, status="inactive", date=AS_OF.isoformat())
    assert list(inactive.object_list) == [ended.member]
    active = get_page(client, search=search, status="active", date=AS_OF.isoformat())
    assert not active.object_list


def test_department_filter_includes_end_dates_and_uses_the_same_period(client: Client) -> None:
    sign_in(client, "membership")
    target = Department.objects.create(name="Turnen")
    old_period = create_membership("0001", "Müller", end=CUTOFF)
    Affiliation.objects.create(membership=old_period, department=target, start=JOINED, end=CUTOFF)
    Membership.objects.create(member=old_period.member, start=date(2025, 1, 1))

    filters = {"status": "active", "department": str(target.pk)}
    assert list(get_page(client, **filters, date=CUTOFF.isoformat())) == [old_period.member]
    assert not list(get_page(client, **filters, date=AS_OF.isoformat()))


def test_no_matches_renders_empty_state(client: Client, member: Member) -> None:
    sign_in(client, "membership")
    response = client.get(submit_search(client, q="Nichtvorhanden"))
    assert response.status_code == 200
    assert response.context["page_obj"].paginator.count == 0
    assert b"Keine Treffer" in response.content
    assert detail_url(member).encode() not in response.content


def test_detail_return_preserves_filters_sort_and_page(
    client: Client, large_roster: tuple[list[Member], Department]
) -> None:
    sign_in(client, "membership")
    _, department = large_roster
    filters = {
        "status": "active",
        "department": str(department.pk),
        "date": AS_OF.isoformat(),
        "sort": "name",
    }
    location = submit_search(client, q="üll", **filters, next="//example.invalid/")
    search = parse_qs(urlsplit(location).query)["search"][0]
    first_page = client.get(location)
    params = {"search": search, **filters, "page": "2"}
    expected_query = {key: [value] for key, value in params.items()}
    next_page_links = [
        url
        for url in Links(first_page.content.decode(), LIST_URL).urls
        if urlsplit(url).path == LIST_URL and parse_qs(urlsplit(url).query) == expected_query
    ]
    assert next_page_links
    listing = client.get(f"{next_page_links[0]}&next=//example.invalid/")
    assert listing.status_code == 200
    page = listing.context["page_obj"]
    assert page.number == 2
    assert page.paginator.count == 648
    before = list(page.object_list)
    assert len(before) == 50

    detail_links = [
        url
        for url in Links(listing.content.decode(), LIST_URL).urls
        if urlsplit(url).path == detail_url(before[0]) and url.startswith(LIST_URL)
    ]
    assert detail_links, "Member row has no detail link"
    detail_link = detail_links[0]
    assert parse_qs(urlsplit(detail_link).query) == expected_query
    assert any(
        urlsplit(url).path == LIST_URL
        and parse_qs(urlsplit(url).query) == {**expected_query, "page": ["3"]}
        for url in Links(listing.content.decode(), LIST_URL).urls
    )
    detail = client.get(detail_link)
    assert detail.status_code == 200
    return_links = [
        url
        for url in Links(detail.content.decode(), detail_link).urls
        if urlsplit(url).path == LIST_URL
        and url.startswith(LIST_URL)
        and parse_qs(urlsplit(url).query, keep_blank_values=True) == expected_query
    ]
    assert return_links, "Detail has no return link with the original list state"
    anchor = f"member-{before[0].pk}"
    assert urlsplit(return_links[0]).fragment == anchor
    returned = client.get(return_links[0])
    assert returned.status_code == 200
    assert f'id="{anchor}"' in returned.content.decode()
    restored_page = returned.context["page_obj"]
    assert restored_page.number == 2
    assert list(restored_page.object_list) == before


def test_workspace_groups_identity_and_periods_without_empty_contracts(
    client: Client, member: Member
) -> None:
    sign_in(client, "membership")
    Person.objects.filter(pk=member.person.pk).update(
        title="Dr.", name_suffix="jun.", birth_date=date(1990, 3, 5), gender="d"
    )
    body = client.get(detail_url(member)).content.decode()
    for value in ("Dr.", "Alex Muster", "jun.", "0007", "05.03.1990", "Divers", "01.01.2024"):
        assert value in body
    assert 'id="member-contracts"' not in body
    assert 'href="#member-contracts"' not in body


@pytest.mark.parametrize("roles", [("membership",), ("administrator", "treasurer")])
def test_workspace_links_only_assigned_contracts_and_rechecks_access(
    client: Client, member: Member, roles: tuple[str, ...]
) -> None:
    user = sign_in(client, *roles)
    family = Contract.objects.create(kind="family")
    other = Contract.objects.create(kind="individual")
    outsider = create_membership("0008", "Andere").member
    ContractMember.objects.create(contract=other, member=outsider, start=JOINED, role="individual")
    PayerAssignment.objects.create(contract=other, person=member.person, start=JOINED)
    ContractMember.objects.create(
        contract=family, member=member, start=JOINED, end=CUTOFF, role="child"
    )
    ContractMember.objects.create(
        contract=family, member=member, start=date(2025, 1, 1), end=AS_OF, role="partner"
    )
    current = Contract.objects.create(kind="individual")
    ContractMember.objects.create(
        contract=current, member=member, start=date(2025, 6, 16), role="individual"
    )
    path = detail_url(member)
    contract_path = f"/contracts/{family.pk}/"
    listing = client.get(submit_search(client, q="Muster"))
    links = Links(listing.content.decode(), LIST_URL).urls
    workspace = next(url for url in links if url.startswith(path))
    html = client.get(workspace).content.decode()
    assert 'href="#member-contracts"' in html and 'id="member-contracts"' in html
    assert f"Familienvertrag Nr. {family.pk}" in html
    links = Links(html, workspace).urls
    assert links.count(contract_path) == 1
    assert f"/contracts/{current.pk}/" in links
    assert not any(url.startswith(f"/contracts/{other.pk}/") for url in links)
    assert client.get(contract_path).status_code == 200

    user.groups.set([Group.objects.get_or_create(name="administrator")[0]])
    html = client.get(workspace).content.decode()
    assert "Alex Muster" in html
    assert "member-contracts" not in html and "Familienvertrag" not in html
    assert contract_path not in html
    assert client.get(contract_path).status_code == 403
    assert client.post(contract_path, {"action": "leave"}).status_code == 403
    assert ContractMember.objects.filter(member=member, end=None).count() == 1


def test_anonymous_member_paths_redirect_to_login(client: Client, member: Member) -> None:
    for path in (*member_urls(member), FIELDS_URL):
        response = client.get(path)
        assert response.status_code == 302, path
        assert response["Location"] == f"/?next={path}"
    assert client.post(LIST_URL, {"q": "Muster"})["Location"] == f"/?next={LIST_URL}"


@pytest.mark.parametrize(
    "roles", [("administrator",), ("membership",), ("administrator", "membership")]
)
def test_member_access_by_role(client: Client, member: Member, roles: tuple[str, ...]) -> None:
    sign_in(client, *roles)
    can_edit = "membership" in roles
    can_manage_fields = "administrator" in roles
    _, detail_path, new_path, edit_path, history_path = member_urls(member)
    overview = client.get("/overview/")
    assert LIST_URL in Links(overview.content.decode(), "/overview/").urls
    listing = client.get(LIST_URL)
    assert listing.status_code == 200
    assert listing.context["can_edit"] is can_edit
    list_links = Links(listing.content.decode(), LIST_URL).urls
    assert (FIELDS_URL in list_links) == can_manage_fields
    assert (new_path in list_links) == can_edit
    assert detail_path in list_links
    detail = client.get(detail_path)
    assert detail.status_code == 200
    assert detail.context["can_edit"] is can_edit
    detail_links = Links(detail.content.decode(), detail_path).urls
    assert (edit_path in detail_links) == can_edit
    assert (history_path in detail_links) == can_edit
    for path in (new_path, edit_path, history_path):
        assert client.get(path).status_code == (200 if can_edit else 403), path
        if not can_edit:
            assert client.post(path).status_code == 403, path
    assert client.get(FIELDS_URL).status_code == (200 if can_manage_fields else 403)


@pytest.mark.parametrize("roles", [(), ("board", "department"), ("treasurer", "exporter")])
def test_unrelated_roles_cannot_open_member_paths(
    client: Client, member: Member, roles: tuple[str, ...]
) -> None:
    sign_in(client, *roles)
    for path in (*member_urls(member), FIELDS_URL):
        assert client.get(path).status_code == 403, path
    assert client.post(LIST_URL, {"q": "Muster"}).status_code == 403


def test_revoking_roles_takes_effect_in_the_existing_session(
    client: Client, member: Member
) -> None:
    user = sign_in(client, "administrator", "membership")
    assert client.get(FIELDS_URL).status_code == 200
    assert client.get(detail_url(member)).status_code == 200

    user.groups.remove(Group.objects.get(name="administrator"))
    assert client.get(FIELDS_URL).status_code == 403
    assert client.get(detail_url(member)).status_code == 200

    user.groups.clear()
    for path in (*member_urls(member), FIELDS_URL):
        assert client.get(path).status_code == 403, path
