import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _

from config.club.models import ClubProfile

_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_TLD = re.compile(r"[a-z]{2,63}")
_MAX_REGISTRATION_DOMAIN_LENGTH = 150 - len("a@")


def _valid_label(label: str) -> bool:
    if not _LABEL.fullmatch(label):
        return False
    if label.startswith("xn--"):
        try:
            # The standard IDNA codec checks the A-label's round trip.
            label.encode("ascii").decode("idna")
        except UnicodeError:
            return False
    return True


def normalize_registration_domain(value: str) -> str:
    value = value.strip()
    if not value:
        return ""

    domain = value.lower()
    labels = domain.split(".")
    if (
        not value.isascii()
        or len(domain) > _MAX_REGISTRATION_DOMAIN_LENGTH
        or len(labels) < 2
        or not (_TLD.fullmatch(labels[-1]) or labels[-1].startswith("xn--"))
        or not all(_valid_label(label) for label in labels)
    ):
        raise ValidationError(_("Gib eine gültige E-Mail-Domain ein."), code="invalid")
    return domain


def signup_environment_allowed() -> bool:
    return settings.ENVIRONMENT in {"local", "ci", "dev"}


def active_registration_domain(profile: ClubProfile | None) -> str:
    if not signup_environment_allowed() or profile is None or profile.fresh_marker:
        return ""
    try:
        return normalize_registration_domain(profile.registration_domain)
    except ValidationError:
        return ""
