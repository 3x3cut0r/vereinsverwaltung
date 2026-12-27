from django.conf import settings
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils.functional import SimpleLazyObject
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from config.access import allows, roles_for
from config.club.member_list import can_view as can_view_members
from config.club.rosters import can_view


def environment(request: HttpRequest) -> dict[str, object]:
    def navigation() -> dict[str, bool]:
        roles = roles_for(request.user)
        return {
            "samples": allows(roles, "view_samples"),
            "accounts": allows(roles, "manage_accounts"),
            "members": can_view_members(roles),
            "rosters": can_view(roles),
        }

    return {
        "environment": settings.ENVIRONMENT,
        "dev_revision": settings.DEV_REVISION,
        "navigation": SimpleLazyObject(navigation),
    }


def bad_request(request: HttpRequest, exception: Exception) -> HttpResponse:
    return render(request, "400.html", status=400)


def server_error(request: HttpRequest) -> HttpResponse:
    return render(request, "500.html", status=500)


def csrf_failure(request: HttpRequest, reason: str = "") -> HttpResponse:
    return render(request, "csrf.html", status=403)


@never_cache
@require_safe
def overview(request: HttpRequest) -> HttpResponse:
    roles = roles_for(request.user)
    query = request.GET.get("q", "").strip()[:80]
    matches = {k: v for k, v in roles.items() if query.casefold() in v.label.casefold()}
    return render(
        request,
        "overview.html",
        {
            "roles": matches,
            "has_roles": bool(roles),
            "query": query,
        },
    )


@never_cache
@require_safe
def role_detail(request: HttpRequest, name: str) -> HttpResponse:
    roles = roles_for(request.user)
    if name not in roles:
        raise Http404
    return render(
        request,
        "role.html",
        {
            "role": roles[name],
            "query": request.GET.get("q", "").strip()[:80],
        },
    )
