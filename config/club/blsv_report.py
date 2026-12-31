"""Validate and collect the text rows for a BLSV return at a given cutoff."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from django.utils.translation import gettext as _

from .models import Affiliation, Member, Membership, Person


@dataclass
class Report:
    rows: list[tuple[str, ...]]
    issues: list[str]
    members: int
    walking: bool


def _person_fields(person: Person, cutoff: date, issues: list[str]) -> tuple[str, ...]:
    last_name = person.last_name.strip()
    first_name = person.first_name.strip()
    gender = person.gender
    birth = person.birth_date
    birth_text = ""
    if not last_name:
        issues.append(_("Nachname fehlt."))
    if not first_name:
        issues.append(_("Vorname fehlt."))
    if gender not in ("m", "w", "d"):
        issues.append(_("Geschlecht muss m, w oder d sein."))
    if birth is None or birth > cutoff:
        issues.append(_("Geburtsdatum fehlt oder liegt nach dem Stichtag."))
    else:
        birth_text = f"{birth.day:02d}.{birth.month:02d}.{birth.year:04d}"
    return (
        person.title,
        last_name,
        first_name,
        person.name_suffix,
        gender,
        birth_text,
    )


def _active_periods(periods: list[Membership], cutoff: date, issues: list[str]) -> list[Membership]:
    if not periods:
        issues.append(_("Mitgliedschaftszeitraum fehlt."))
    active = []
    for period in periods:
        if period.start > cutoff:
            continue
        if period.end is not None and period.end < period.start:
            issues.append(_("Mitgliedschaft endet vor ihrem Beginn."))
        elif period.end is None or cutoff <= period.end:
            active.append(period)
    if len(active) > 1:
        issues.append(_("Mitgliedschaften überschneiden sich am Stichtag."))
    return active


def _sports(
    period: Membership, affiliations: list[Affiliation], cutoff: date, issues: list[str]
) -> tuple[set[str], bool]:
    codes: set[str] = set()
    departments: set[int] = set()
    walking = False
    for affiliation in affiliations:
        start, end = affiliation.start, affiliation.end
        if start > cutoff:
            continue
        valid_end = end is None or start <= end
        if end is not None and valid_end and end < cutoff:
            continue
        department = affiliation.department
        if (
            not valid_end
            or start < period.start
            or (period.end is not None and end is not None and end > period.end)
        ):
            issues.append(
                _("Ungültiger Abteilungszeitraum in %(department)s für diese Mitgliedschaft.")
                % {"department": department.name}
            )
            continue
        if department.pk in departments:
            issues.append(
                _("Abteilungszuordnungen in %(department)s überschneiden sich am Stichtag.")
                % {"department": department.name}
            )
        departments.add(department.pk)
        code = department.blsv_code
        if not code.strip():
            issues.append(
                _("Bestätigtes Spartenkennzeichen für %(department)s fehlt.")
                % {"department": department.name}
            )
            continue
        codes.add(code)
        walking |= department.name.strip().casefold() == "walking" and code == "34"
    if not departments:
        issues.append(_("Abteilungszuordnung am Stichtag fehlt."))
    return codes, walking


def report(cutoff: date) -> Report:
    """Count cutoff members even when validation prevents exporting any rows."""
    result = Report(rows=[], issues=[], members=0, walking=False)
    periods_by_member: defaultdict[int, list[Membership]] = defaultdict(list)
    for period in Membership.objects.order_by("start", "pk").iterator():
        periods_by_member[period.member_id].append(period)  # type: ignore[attr-defined]
    affiliations_by_period: defaultdict[int, list[Affiliation]] = defaultdict(list)
    for affiliation in (
        Affiliation.objects.filter(start__lte=cutoff)
        .select_related("department")
        .order_by("pk")
        .iterator()
    ):
        affiliations_by_period[affiliation.membership_id].append(  # type: ignore[attr-defined]
            affiliation
        )

    for member in Member.objects.select_related("person").order_by("number").iterator():
        issues: list[str] = []
        periods = _active_periods(periods_by_member[member.pk], cutoff, issues)
        if periods:
            result.members += 1
            person = _person_fields(member.person, cutoff, issues)
            codes: set[str] = set()
            for period in periods:
                period_codes, walking = _sports(
                    period, affiliations_by_period[period.pk], cutoff, issues
                )
                codes.update(period_codes)
                result.walking |= walking
            if not issues:
                result.rows.extend((*person, code) for code in sorted(codes))
        result.issues.extend(
            _("Mitglied %(number)s: %(issue)s") % {"number": member.number, "issue": issue}
            for issue in issues
        )
    if result.issues:
        result.rows.clear()
    return result
