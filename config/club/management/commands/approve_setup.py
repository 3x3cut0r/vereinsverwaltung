from argparse import ArgumentParser
from typing import Any
from uuid import UUID

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone

from config.club.models import ClubProfile, InstallationState, SetupDraft, installation_state
from config.club.setup import is_demo_draft, verify_demo_draft
from sandbox.demo_operations import DemoError

_INVALID_DRAFT = "Die Einrichtung konnte nicht freigegeben werden."


class Command(BaseCommand):
    help = "Gibt einen Entwurf für die Ersteinrichtung frei."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("uuid")
        parser.add_argument("--demo-version", help="Bestätigt die geprüfte Demo-Paketversion.")

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            draft_id = UUID(options["uuid"])
        except ValueError:
            raise CommandError(_INVALID_DRAFT) from None

        with transaction.atomic():
            profile = ClubProfile.objects.select_for_update().filter(pk=1).first()
            if profile is None or installation_state() != InstallationState.FRESH:
                raise CommandError(_INVALID_DRAFT)

            draft = SetupDraft.objects.select_for_update().filter(pk=draft_id).first()
            if (
                draft is None
                or draft.approved
                or draft.actor_id is not None
                or draft.expires_at <= timezone.now()
            ):
                raise CommandError(_INVALID_DRAFT)

            try:
                version = options["demo_version"]
                if is_demo_draft(draft):
                    if version != draft.demo_version:
                        raise CommandError(_INVALID_DRAFT)
                    verify_demo_draft(draft)
                else:
                    if version is not None:
                        raise CommandError(_INVALID_DRAFT)
                    validate_email(draft.email)
            except DemoError, ValidationError:
                raise CommandError(_INVALID_DRAFT) from None

            draft.approved = True
            draft.save(update_fields=["approved"])
