from django.urls import path

from config.club import member_list, members

urlpatterns = [
    path("", member_list.index, name="member-list"),
    path("new/", members.edit, name="member-new"),
    path("<int:pk>/", member_list.detail, name="member-detail"),
    path("<int:pk>/edit/", members.edit, name="member-edit"),
    path("fields/", members.fields, name="member-fields"),
    path("<int:pk>/history/", members.history, name="member-history"),
]
