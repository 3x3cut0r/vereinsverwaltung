"""Create the interactive local demo without taking over existing accounts."""

import sys
import warnings
from getpass import GetPassWarning, getpass
from typing import Any

from django.conf import settings
from django.contrib.auth.models import Group, User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import Q

from config.access import ROLES
from config.club.models import Department, RosterPerson

DEPARTMENT = "Demo Volleyball"
SETUP_MARKER = "sandbox:demo-accounts:v1"


def read_password(prompt: str) -> str:
    if not sys.stdin.isatty():
        raise CommandError("Run make dev in an interactive terminal to set the demo password.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        try:
            return getpass(prompt)
        except (GetPassWarning, EOFError) as exc:
            raise CommandError("Secure password input unavailable. Retry in a terminal.") from exc


class Command(BaseCommand):
    help = "Create one local demo login per club role on first start."

    def handle(self, *args: Any, **options: Any) -> None:
        if settings.ENVIRONMENT != "local" or connection.settings_dict["NAME"] not in {
            "tsv_local",
            "test_tsv_local",
        }:
            raise CommandError("Demo accounts require the local sandbox.")

        addresses = {role: f"{role}@example.invalid" for role in ROLES}
        matches = Q()
        for address in addresses.values():
            matches |= Q(username__iexact=address) | Q(email__iexact=address)
        existing = list(User.objects.filter(matches).values_list("username", "email"))
        initialized = Group.objects.filter(name=SETUP_MARKER).exists()
        if existing or initialized:
            expected = sorted((email, email) for email in addresses.values())
            if not initialized or sorted(existing) != expected:
                raise CommandError("Conflicting or incomplete demo logins. No accounts changed.")
        else:
            if Department.objects.filter(name__iexact=DEPARTMENT).exists():
                raise CommandError("Demo department name already in use. No accounts changed.")
            self.create_accounts(addresses)

        self.stdout.write("Local demo logins (initial roles):")
        for role, address in addresses.items():
            self.stdout.write(f"  {address}  ({ROLES[role].label})")

    def create_accounts(self, addresses: dict[str, str]) -> None:
        password = read_password("New shared local demo password (do not reuse): ")
        if not password.strip() or password != read_password("Confirm demo password: "):
            raise CommandError("Empty or mismatched password. Run make dev again.")
        with transaction.atomic():
            Group.objects.create(name=SETUP_MARKER)
            department = Department.objects.create(name=DEPARTMENT, released_to_board=True)
            person = RosterPerson.objects.create(display_name="Alex Example")
            person.departments.add(department)
            for role, address in addresses.items():
                user = User(username=address, email=address)
                try:
                    validate_password(password, user)
                except ValidationError as exc:
                    raise CommandError(" ".join(exc.messages)) from exc
                user.set_password(password)
                user.save()
                group, _ = Group.objects.get_or_create(name=role)
                user.groups.add(group)
                if role == "department":
                    department.heads.add(user)
