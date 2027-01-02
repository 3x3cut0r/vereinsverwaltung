"""Clear the local sandbox while retaining its migrated schema."""

from typing import Any

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from config.club.models import ClubProfile, NoteField


def _validate_configuration() -> None:
    expected = {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": "club_local",
        "USER": "club_local",
        "HOST": "/var/run/postgresql",
        "PORT": "5432",
        "OPTIONS": {},
    }
    if (
        settings.ENVIRONMENT != "local"
        or settings.PROJECT != "club-local"
        or any(connection.settings_dict.get(key) != value for key, value in expected.items())
    ):
        raise CommandError("Das Zurücksetzen ist nur lokal für club_local erlaubt.")


def _validate_connection() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database(), current_user, inet_server_addr()")
        if cursor.fetchone() != ("club_local", "club_local", None):
            raise CommandError("Die Anwendung verbindet sich nicht mit der lokalen Datenbank.")


class Command(BaseCommand):
    help = "Löscht alle lokalen Anwendungsdaten und stellt die Grundeinrichtung wieder her."

    def handle(self, *args: Any, **options: Any) -> None:
        _validate_configuration()
        self.stdout.write(
            "Alle lokalen Daten einschließlich Konten werden unwiderruflich gelöscht."
        )
        try:
            answer = input("Zum Bestätigen club_local eingeben: ")
        except EOFError, KeyboardInterrupt:
            raise CommandError("Zurücksetzen abgebrochen.") from None
        if answer != "club_local":
            raise CommandError("Zurücksetzen abgebrochen.")
        with transaction.atomic():
            _validate_connection()
            call_command("flush", interactive=False, verbosity=0)
            ClubProfile.objects.create(pk=1, fresh_marker=True)
            NoteField.objects.bulk_create(
                [
                    NoteField(label="Allgemeine Notiz"),
                    NoteField(label="Beitrags-Notiz", restricted=True),
                    NoteField(label="zwischenzeitlich ausgetreten"),
                ]
            )
        self.stdout.write("Lokale Datenbank zurückgesetzt. Weiter mit make dev-demo oder /setup/.")
