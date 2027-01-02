"""Read-only member search and detail views."""

from datetime import date
from secrets import token_urlsafe

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Exists, OuterRef, Q
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect, QueryDict
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.timezone import localdate
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods, require_safe

from config.access import Role, allows, roles_for
from config.club.history import disputed_deadline
from config.club.models import Contract, Department, Member, MemberNote, Membership

FILTER_PARAMS = ("status", "department", "date", "sort")
LIST_PARAMS = ("search", *FILTER_PARAMS, "page")
SEARCH_SESSION_KEY = "member_searches"
SEARCH_LIMIT = 16
SEARCH_TERM_LIMIT = 80
ORDERING = {
    "number": ("number", "pk"),
    "name": ("person__last_name", "person__first_name", "number", "pk"),
}
PAGE_SIZE = 50


def can_view(roles: dict[str, Role]) -> bool:
    return "administrator" in roles or allows(roles, "view_members")


def _selected_params(source: QueryDict, keys: tuple[str, ...]) -> QueryDict:
    params = QueryDict(mutable=True)
    for key in keys:
        value = source.get(key, "")
        if value:
            params[key] = value
    return params


def _encode_suffix(params: QueryDict) -> str:
    encoded = params.urlencode()
    return f"?{encoded}" if encoded else ""


def query_suffix(request: HttpRequest) -> str:
    """Encode list parameters, dropping unusable search handles on writes."""
    params = _selected_params(request.GET, LIST_PARAMS)
    if request.method == "POST" and "search" in params:
        try:
            _search_terms(request)
        except Http404:
            del params["search"]
    return _encode_suffix(params)


def _submit_search(request: HttpRequest) -> HttpResponseRedirect:
    def term(key: str) -> str:
        return request.POST.get(key, "").replace("\x00", "").strip()[:SEARCH_TERM_LIMIT]

    query, number = term("q"), term("number")
    params = _selected_params(request.POST, FILTER_PARAMS)
    if query or number:
        searches: dict[str, list[str]] = request.session.get(SEARCH_SESSION_KEY, {})
        handle = token_urlsafe(32)
        searches[handle] = [query, number]
        request.session[SEARCH_SESSION_KEY] = dict(list(searches.items())[-SEARCH_LIMIT:])
        params["search"] = handle
    return HttpResponseRedirect(reverse("member-list") + _encode_suffix(params))


def _search_terms(request: HttpRequest) -> tuple[str, str]:
    handles = request.GET.getlist("search")
    if not handles:
        return "", ""
    searches: dict[str, list[str]] = request.session.get(SEARCH_SESSION_KEY, {})
    if len(handles) != 1 or handles[0] not in searches:
        raise Http404
    query, number = searches[handles[0]]
    return query, number


def _as_of(value: str) -> date:
    if value:
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    return localdate()


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@login_required
@csrf_protect
def index(request: HttpRequest) -> HttpResponse:
    roles = roles_for(request.user)
    if not can_view(roles):
        return render(request, "403.html", status=403)

    if request.method == "POST":
        return _submit_search(request)

    query, number = _search_terms(request)
    params = _selected_params(request.GET, LIST_PARAMS)
    status = params.get("status", "")
    department = params.get("department", "")
    as_of = _as_of(params.get("date", ""))
    sort = params.get("sort", "number")
    if sort not in ORDERING:
        sort = "number"

    periods = Membership.objects.filter(member=OuterRef("pk"), start__lte=as_of).filter(
        Q(end__isnull=True) | Q(end__gte=as_of)
    )
    members = Member.objects.select_related("person").annotate(list_active=Exists(periods))
    for term in query.split():
        members = members.filter(
            Q(person__first_name__icontains=term) | Q(person__last_name__icontains=term)
        )
    if number:
        members = members.filter(number=number)
    if status in {"active", "inactive"}:
        members = members.filter(list_active=status == "active")
    if department:
        if department.isascii() and department.isdecimal() and len(department) <= 19:
            # A department match must belong to the same active membership period.
            members = members.filter(
                Exists(
                    periods.filter(
                        Q(affiliations__end__isnull=True) | Q(affiliations__end__gte=as_of),
                        affiliations__start__lte=as_of,
                        affiliations__department_id=int(department),
                    )
                )
            )
        else:
            members = members.none()

    page = Paginator(members.order_by(*ORDERING[sort]), PAGE_SIZE).get_page(params.get("page"))
    return render(
        request,
        "members/index.html",
        {
            "page_obj": page,
            "list_params": params,
            "list_query_suffix": _encode_suffix(params),
            "query": query,
            "number": number,
            "status": status,
            "department": department,
            "date": as_of.isoformat(),
            "sort": sort,
            "departments": Department.objects.order_by("name", "pk"),
            "can_edit": "membership" in roles,
            "can_manage_fields": "administrator" in roles,
        },
    )


@never_cache
@require_safe
@login_required
def detail(request: HttpRequest, pk: int) -> HttpResponse:
    roles = roles_for(request.user)
    if not can_view(roles):
        return render(request, "403.html", status=403)

    _search_terms(request)
    can_edit = "membership" in roles
    member = get_object_or_404(Member.objects.select_related("person"), pk=pk)
    periods = list(
        Membership.objects.filter(member=member)
        .order_by("start", "pk")
        .prefetch_related("affiliations__department")
    )
    notes = MemberNote.objects.filter(member=member)
    if not (can_edit and "treasurer" in roles):
        notes = notes.filter(field__restricted=False)
    contracts = Contract.objects.none()
    if can_edit or "treasurer" in roles:
        contracts = (
            Contract.objects.filter(contractmember__member=member)
            .select_related("department")
            .distinct()
            .order_by("-pk")
        )
    return render(
        request,
        "members/detail.html",
        {
            "member": member,
            "suffix": query_suffix(request),
            "can_edit": can_edit,
            "periods": periods,
            "contracts": contracts,
            "warnings": {period.pk for period in periods if disputed_deadline(period)},
            "notes": notes.order_by("field__label").values_list("field__label", "text"),
        },
    )
