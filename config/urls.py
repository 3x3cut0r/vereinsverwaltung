from django.urls import path

from sandbox.views import home

urlpatterns = [path("", home, name="home")]
