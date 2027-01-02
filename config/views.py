import base64
from functools import cache

from django.conf import settings
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils.functional import SimpleLazyObject
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from config.access import allows, roles_for
from config.club.member_list import can_view as can_view_members
from config.club.models import ClubProfile, InstallationState, installation_state
from config.club.registration_policy import active_registration_domain
from config.club.rosters import can_view


def club_branding(profile: ClubProfile | None) -> dict[str, str | bool]:
    if profile is None or profile.fresh_marker:
        return {}

    branding: dict[str, str | bool] = {
        "name": profile.name,
        "short_name": profile.short_name,
        "is_demo": bool(profile.demo_key),
    }
    if profile.logo_png:
        encoded = base64.b64encode(profile.logo_png).decode("ascii")
        branding["logo_url"] = f"data:image/png;base64,{encoded}"
    return branding


def _environment_context() -> dict[str, object]:
    return {"environment": settings.ENVIRONMENT, "dev_revision": settings.DEV_REVISION}


def environment(request: HttpRequest) -> dict[str, object]:
    @cache
    def profile() -> ClubProfile | None:
        return ClubProfile.objects.filter(pk=1).first()

    def fresh_installation() -> bool:
        current = profile()
        return (
            current is not None
            and current.fresh_marker
            and installation_state() == InstallationState.FRESH
        )

    branding = SimpleLazyObject(lambda: club_branding(profile()))

    def navigation() -> dict[str, bool]:
        roles = roles_for(request.user)
        return {
            "samples": allows(roles, "view_samples"),
            "accounts": allows(roles, "manage_accounts"),
            "profile_admin": "administrator" in roles and bool(branding),
            "members": can_view_members(roles),
            "member_import": allows(roles, "upload_import"),
            "birthdays": allows(roles, "view_birthdays"),
            "blsv_report": allows(roles, "export"),
            "rosters": can_view(roles),
            "contracts": any(
                role in roles for role in ("membership", "treasurer", "administrator")
            ),
        }

    return {
        **_environment_context(),
        "club_branding": branding,
        "fresh_installation": SimpleLazyObject(fresh_installation),
        "signup_open": SimpleLazyObject(lambda: bool(active_registration_domain(profile()))),
        "navigation": SimpleLazyObject(navigation),
    }


def bad_request(request: HttpRequest, exception: Exception) -> HttpResponse:
    return render(None, "400.html", _environment_context(), status=400)


def server_error(request: HttpRequest) -> HttpResponse:
    return render(None, "500.html", _environment_context(), status=500)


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
