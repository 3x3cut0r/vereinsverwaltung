"""Import a versioned demo package with an interactive administrator password."""

from argparse import ArgumentParser
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError

from sandbox.demo_operations import DemoError, import_demo, package_for, require_fresh_target
from sandbox.management.commands.demo_accounts import read_password


def confirmed_password() -> str:
    try:
        password = read_password("Neues Passwort nur für das Demo-Administratorkonto: ")
        confirmation = read_password("Passwort wiederholen: ")
    except CommandError, KeyboardInterrupt:
        raise CommandError(
            "Passworteingabe abgebrochen oder nicht verfügbar. Verwende ein interaktives Terminal."
        ) from None

    if not password.strip() or password != confirmation:
        raise CommandError("Das Passwort ist leer oder die Eingaben stimmen nicht überein.")
    return password


class Command(BaseCommand):
    help = "Importiert ein synthetisches Demopaket. Nur das Administratorkonto erhält ein Passwort."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("version", help="Version des Demopakets.")

    def handle(self, *args: Any, **options: Any) -> None:
        version = options["version"]
        try:
            package_for(version)
            require_fresh_target()
            import_demo(version, confirmed_password())
        except DemoError as exc:
            raise CommandError(str(exc)) from None
        except IntegrityError:
            raise CommandError("Demoimport wegen eines Datenbankkonflikts abgebrochen.") from None

        self.stdout.write("Demopaket importiert.")
