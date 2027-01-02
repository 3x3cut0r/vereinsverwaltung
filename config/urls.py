from pathlib import Path

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.views import LoginView, LogoutView
from django.http import FileResponse, HttpRequest
from django.urls import include, path
from django.urls.resolvers import URLPattern, URLResolver
from django.views.decorators.http import require_safe

from config import views
from config.club import (
    accounts,
    birthdays,
    blsv,
    collections,
    contracts,
    fees,
    imports,
    profile_admin,
    registration,
    rosters,
    setup,
    vouchers,
)

handler400 = views.bad_request
handler500 = views.server_error


@login_not_required
@require_safe
def dirty_form_script(request: HttpRequest) -> FileResponse:
    script = Path(__file__).with_name("static") / "dirty-form.js"
    return FileResponse(script.open("rb"), content_type="text/javascript")


urlpatterns: list[URLPattern | URLResolver] = [
    path("static/dirty-form.js", dirty_form_script, name="dirty-form-script"),
    path("", LoginView.as_view(template_name="login.html"), name="login"),
    path("setup/", setup.setup, name="setup"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("overview/", views.overview, name="overview"),
    path("club/profile/", profile_admin.edit, name="profile_admin"),
    path("roles/<slug:name>/", views.role_detail, name="role"),
    path("register/", registration.register, name="register"),
    path("register/confirm/", registration.confirm, name="confirm"),
    path("accounts/", accounts.index, name="accounts"),
    path("accounts/new/", accounts.create, name="account_create"),
    path("accounts/<int:pk>/", accounts.edit, name="account_edit"),
    path("accounts/<int:pk>/password/", accounts.password, name="account_password"),
    path("rosters/", rosters.index, name="rosters"),
    path("rosters/<int:pk>/", rosters.detail, name="roster"),
    path("members/", include("config.club.member_urls")),
    path("imports/", imports.member_import, name="member_import"),
    path("reports/birthdays/", birthdays.report, name="birthdays"),
    path("reports/blsv/", blsv.blsv_report, name="blsv_report"),
    path("contracts/", contracts.contract_list, name="contracts"),
    path("contracts/<int:pk>/", contracts.contract_detail, name="contract_detail"),
    path("contracts/<int:pk>/fees/", fees.contract_fees, name="contract_fees"),
    path("fees/", fees.tariffs, name="tariffs"),
    path("fees/age-review/", fees.age_review, name="age-review"),
    path("fees/age-settings/", fees.age_settings, name="age-settings"),
    path("fees/age-targets/", fees.age_targets, name="age-targets"),
    path("fees/vouchers/", vouchers.vouchers, name="vouchers"),
    path("fees/vouchers/<int:pk>/", vouchers.voucher_detail, name="voucher_detail"),
    path("fees/collections/", collections.collection_list, name="collection_list"),
    path("fees/collections/<int:pk>/", collections.collection_detail, name="collection_detail"),
]
if settings.ENVIRONMENT != "prod":
    from sandbox.views import samples

    urlpatterns.append(path("samples/", samples, name="samples"))
