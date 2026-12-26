from django.conf import settings
from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path
from django.urls.resolvers import URLPattern

from config import views
from config.club import accounts, registration, rosters

handler400 = views.bad_request
handler500 = views.server_error

urlpatterns: list[URLPattern] = [
    path("", LoginView.as_view(template_name="login.html"), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("overview/", views.overview, name="overview"),
    path("roles/<slug:name>/", views.role_detail, name="role"),
    path("register/", registration.register, name="register"),
    path("register/confirm/", registration.confirm, name="confirm"),
    path("accounts/", accounts.index, name="accounts"),
    path("accounts/new/", accounts.create, name="account_create"),
    path("accounts/<int:pk>/", accounts.edit, name="account_edit"),
    path("accounts/<int:pk>/password/", accounts.password, name="account_password"),
    path("rosters/", rosters.index, name="rosters"),
    path("rosters/<int:pk>/", rosters.detail, name="roster"),
]
if settings.ENVIRONMENT != "prod":
    from sandbox.views import samples

    urlpatterns.append(path("samples/", samples, name="samples"))
