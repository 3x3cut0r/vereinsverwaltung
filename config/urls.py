from django.conf import settings
from django.urls import path
from django.urls.resolvers import URLPattern

urlpatterns: list[URLPattern] = []
if settings.ENVIRONMENT != "prod":
    from sandbox.views import home

    urlpatterns.append(path("", home, name="home"))
