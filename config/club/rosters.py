"""Read-only department lists scoped to the current user's club roles."""

from django.db.models import Q, QuerySet
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from config.access import Role, allows, roles_for
from config.club.models import Department, RosterPerson


def _can_view_all(roles: dict[str, Role]) -> bool:
    return "administrator" in roles or allows(roles, "view_members")


def can_view(roles: dict[str, Role]) -> bool:
    return (
        _can_view_all(roles)
        or allows(roles, "view_released_lists")
        or allows(roles, "view_assigned_roster")
    )


def _visible_departments(request: HttpRequest, roles: dict[str, Role]) -> QuerySet[Department]:
    if _can_view_all(roles):
        return Department.objects.all()

    scope = Q(pk__in=[])
    if allows(roles, "view_released_lists"):
        scope |= Q(released_to_board=True)
    if allows(roles, "view_assigned_roster"):
        scope |= Q(heads=request.user.pk)
    return Department.objects.filter(scope).distinct()


def _search_query(request: HttpRequest) -> str:
    return request.GET.get("q", "").replace("\x00", "").strip()[:80]


@never_cache
@require_safe
def index(request: HttpRequest) -> HttpResponse:
    roles = roles_for(request.user)
    if not can_view(roles):
        return render(request, "403.html", status=403)

    departments = _visible_departments(request, roles).order_by("name").values("pk", "name")
    query = _search_query(request)
    if query:
        departments = departments.filter(name__icontains=query)
    return render(request, "rosters/index.html", {"departments": list(departments), "query": query})


@never_cache
@require_safe
def detail(request: HttpRequest, pk: int) -> HttpResponse:
    roles = roles_for(request.user)
    if not can_view(roles):
        return render(request, "403.html", status=403)

    visible_department = _visible_departments(request, roles).filter(pk=pk)
    department = visible_department.values("pk", "name").first()
    if department is None:
        return render(request, "404.html", status=404)

    names = (
        RosterPerson.objects.filter(departments__in=visible_department.values("pk"))
        .order_by("display_name")
        .values_list("display_name", flat=True)
    )
    query = _search_query(request)
    if query:
        names = names.filter(display_name__icontains=query)
    return render(
        request,
        "rosters/detail.html",
        {"department": department, "names": list(names), "query": query},
    )
