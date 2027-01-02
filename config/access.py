"""Explicit club roles, independent of Django staff and superuser flags."""

from typing import NamedTuple

from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import AnonymousUser, User
from django.utils.translation import gettext_noop as _


class Role(NamedTuple):
    label: str
    actions: dict[str, str]


ROLES = {
    "administrator": Role(
        _("Administration"),
        {"manage_accounts": _("Konten verwalten"), "view_samples": _("Testdaten ansehen")},
    ),
    "membership": Role(
        _("Mitgliederverwaltung"),
        {
            "view_members": _("Mitglieder ansehen"),
            "edit_members": _("Mitglieder bearbeiten"),
            "view_birthdays": _("Runde Geburtstage ansehen"),
            "export_birthdays": _("Runde Geburtstage herunterladen"),
        },
    ),
    "treasurer": Role(_("Kassenwart"), {"view_fees": _("Beiträge ansehen")}),
    "board": Role(_("Vorstand"), {"view_released_lists": _("Freigegebene Listen ansehen")}),
    "department": Role(
        _("Abteilungsleitung"), {"view_assigned_roster": _("Zugewiesene Abteilung ansehen")}
    ),
    "preview": Role(_("Beitragsvorschau"), {"preview_fees": _("Beitragsvorschau ansehen")}),
    "importer": Role(_("Import"), {"upload_import": _("Importdatei hochladen")}),
    "exporter": Role(_("Export"), {"export": _("Freigegebene Daten exportieren")}),
}


def roles_for(user: AbstractBaseUser | AnonymousUser) -> dict[str, Role]:
    if not isinstance(user, User) or not user.is_active:
        return {}
    assigned = set(user.groups.values_list("name", flat=True))
    return {name: role for name, role in ROLES.items() if name in assigned}


def allows(roles: dict[str, Role], action: str) -> bool:
    return any(action in role.actions for role in roles.values())
