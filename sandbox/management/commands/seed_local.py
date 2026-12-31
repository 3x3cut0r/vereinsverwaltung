from argparse import ArgumentParser
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from sandbox.models import Sample

SAMPLES = {"demo-1": "Fußball", "demo-2": "Tischtennis", "demo-3": "Volleyball"}


class Command(BaseCommand):
    help = "Add missing local samples without changing existing records."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("--reset", action="store_true", help="Restore the three sample labels.")

    def handle(self, *args: Any, **options: Any) -> None:
        if settings.ENVIRONMENT != "local" or connection.settings_dict["NAME"] not in {
            "club_local",
            "test_club_local",
        }:
            raise CommandError("Only the local sandbox can be seeded.")
        with transaction.atomic():
            for code, label in SAMPLES.items():
                if options["reset"]:
                    Sample.objects.update_or_create(code=code, defaults={"label": label})
                else:
                    Sample.objects.get_or_create(code=code, defaults={"label": label})
