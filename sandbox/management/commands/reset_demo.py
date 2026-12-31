"""Restore the local demo package through the guarded reset operation."""

from argparse import ArgumentParser
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError

from sandbox.demo_operations import DemoError, reset_demo


class Command(BaseCommand):
    help = "Setzt die lokalen Demodaten zurück, ohne Passwörter zu ändern."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("--confirm", default="", help="Bestätigung für den Reset: club_local.")

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            reset_demo(options["confirm"])
        except DemoError as exc:
            raise CommandError(str(exc)) from None
        except IntegrityError:
            raise CommandError("Demo-Reset wegen eines Datenbankkonflikts abgebrochen.") from None

        self.stdout.write("Lokale Demodaten zurückgesetzt.")
