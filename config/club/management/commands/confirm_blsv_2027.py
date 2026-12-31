from argparse import ArgumentParser
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from config.club.models import Department
from config.club.profiles.blsv_reference import reference_codes


class Command(BaseCommand):
    help = "Übernimmt die BLSV-Importcodes 2027 des Referenzvereins für passende Abteilungen."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument(
            "--reference",
            action="store_true",
            required=True,
            help="Bestätigt die Übernahme der Zuordnungen des Referenzvereins.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        if options.get("reference") is not True:
            raise CommandError("Die Übernahme erfordert --reference.")

        codes = reference_codes()
        pending: list[Department] = []
        with transaction.atomic():
            departments = (
                Department.objects.select_for_update().filter(name__in=codes).order_by("pk")
            )
            for department in departments:
                code = codes.get(department.name)
                if code is None or department.blsv_code == code:
                    continue
                if department.blsv_code:
                    raise CommandError(
                        f"{department.name}: vorhandenes Spartenkennzeichen "
                        f"{department.blsv_code!r} weicht vom Referenzcode {code!r} ab. "
                        "Es wurden keine Änderungen gespeichert."
                    )
                department.blsv_code = code
                pending.append(department)

            for department in pending:
                department.save(update_fields=["blsv_code"])

        self.stdout.write(f"BLSV-Importcodes eingetragen: {len(pending)}.")
