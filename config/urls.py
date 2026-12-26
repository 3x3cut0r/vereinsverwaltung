from django.conf import settings
from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path
from django.urls.resolvers import URLPattern

from config import views

handler400 = views.bad_request
handler500 = views.server_error

urlpatterns: list[URLPattern] = [
    path("", LoginView.as_view(template_name="login.html"), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("overview/", views.overview, name="overview"),
    path("roles/<slug:name>/", views.role_detail, name="role"),
]
if settings.ENVIRONMENT != "prod":
    from sandbox.views import samples

    urlpatterns.append(path("samples/", samples, name="samples"))
