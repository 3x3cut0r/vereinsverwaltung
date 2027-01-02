"""Import a versioned demo package with an interactive password."""

from argparse import ArgumentParser
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError
from django.views.decorators.debug import sensitive_variables

from sandbox.demo_operations import (
    DemoError,
    import_demo,
    package_for,
    require_fresh_target,
    require_local_accounts_target,
)
from sandbox.management.commands.demo_accounts import read_password


@sensitive_variables("password", "confirmation")
def confirmed_password(*, local_accounts: bool = False) -> str:
    prompt = (
        "Gemeinsames Passwort für alle lokalen Demo-Konten (nicht wiederverwenden): "
        if local_accounts
        else "Neues Passwort nur für das Demo-Administratorkonto: "
    )
    try:
        password = read_password(prompt)
        confirmation = read_password("Passwort wiederholen: ")
    except CommandError, KeyboardInterrupt:
        raise CommandError(
            "Passworteingabe abgebrochen oder nicht verfügbar. Verwende ein interaktives Terminal."
        ) from None

    if not password.strip() or password != confirmation:
        raise CommandError("Das Passwort ist leer oder die Eingaben stimmen nicht überein.")
    return password


class Command(BaseCommand):
    help = "Importiert ein synthetisches Demopaket. Standardmäßig erhält nur die Administration ein Passwort."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("version", help="Version des Demopakets.")
        parser.add_argument(
            "--extended",
            action="store_true",
            help="Lokaler Bestand mit 100 Mitgliedern und Tarifen.",
        )
        parser.add_argument(
            "--local-accounts",
            action="store_true",
            help="Vergibt nur in LOCAL ein gemeinsames Passwort für alle neun Demo-Konten.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        version = options["version"]
        local_accounts = options["local_accounts"]
        if options["extended"] and not local_accounts:
            raise CommandError("--extended erfordert --local-accounts.")
        try:
            if local_accounts:
                require_local_accounts_target()
            package_for(version)
            require_fresh_target()
            if local_accounts:
                import_demo(
                    version,
                    confirmed_password(local_accounts=True),
                    local_accounts=True,
                    extended=options["extended"],
                )
            else:
                import_demo(version, confirmed_password())
        except DemoError as exc:
            raise CommandError(str(exc)) from None
        except IntegrityError:
            raise CommandError("Demoimport wegen eines Datenbankkonflikts abgebrochen.") from None

        self.stdout.write("Demopaket importiert.")
