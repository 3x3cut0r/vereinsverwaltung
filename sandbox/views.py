from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from config.access import allows, roles_for
from sandbox.models import Sample


@never_cache
@require_safe
def samples(request: HttpRequest) -> HttpResponse:
    if not allows(roles_for(request.user), "view_samples"):
        raise PermissionDenied
    return render(
        request,
        "sandbox/home.html",
        {"samples": Sample.objects.order_by("code"), "show_samples": True},
    )
