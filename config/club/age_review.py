from collections import Counter
from dataclasses import dataclass
from datetime import date

from django.db.models import F, Q

from config.club.models import (
    AgeTarget,
    Contract,
    ContractMember,
    FeeAssignment,
    Member,
    Membership,
    PayerAssignment,
    Person,
    TariffVersion,
)


@dataclass
class ChildReview:
    member: Member
    payer: Person | None
    tariff: str | None
    effective: date | None
    target_tariff: str | None
    issues: list[str]


def _target_tariffs(years: set[int]) -> dict[int, str]:
    targets = AgeTarget.objects.filter(
        year__in=years,
        age=18,
        tariff__year=F("year"),
        tariff__classification=TariffVersion.Classification.ACTIVE,
    )
    return dict(targets.values_list("year", "tariff__name"))


def review_children(as_of: date) -> list[ChildReview]:
    active = Q(start__lte=as_of) & (Q(end=None) | Q(end__gte=as_of))
    assignments = ContractMember.objects.filter(active, contract__department__isnull=True)
    if as_of.year <= 18:
        return []
    try:
        cutoff = as_of.replace(year=as_of.year - 18)
    except ValueError:
        cutoff = date(as_of.year - 18, 2, 28)
    children = (
        assignments.filter(
            contract__kind=Contract.Kind.FAMILY,
            role=ContractMember.Role.CHILD,
            member__person__birth_date__lte=cutoff,
        )
        .select_related("member__person", "contract")
        .only(
            "contract__id",
            "member__number",
            "member__person__birth_date",
            "member__person__first_name",
            "member__person__last_name",
        )
    )
    candidates = []
    for child in children.order_by("member__person__birth_date", "member__number", "pk"):
        birth = child.member.person.birth_date
        if birth:
            effective = None
            if (birth.month, birth.day) != (2, 29) and birth.year + 19 <= date.max.year:
                effective = date(birth.year + 19, 1, 1)
            candidates.append((child, birth, effective))

    target_tariffs = _target_tariffs(
        {effective.year for _, _, effective in candidates if effective is not None}
    )
    contracts = {child.contract.pk for child, _, _ in candidates}
    members = {child.member.pk for child, _, _ in candidates}
    periods = Membership.objects.filter(active, member_id__in=members)
    memberships = Counter(periods.values_list("member_id", flat=True))
    fees = FeeAssignment.objects.filter(
        contract_id__in=contracts, year=as_of.year, tariff__year=as_of.year
    )
    tariffs = {
        key: (name, classification)
        for key, name, classification in fees.values_list(
            "contract_id", "tariff__name", "tariff__classification"
        )
    }
    payers: dict[int, Person | None] = {}
    current = PayerAssignment.objects.filter(active, contract_id__in=contracts)
    for payer in current.select_related("person", "contract").only(
        "contract__id", "person__first_name", "person__last_name"
    ):
        key = payer.contract.pk
        payers[key] = None if key in payers else payer.person

    rows = []
    for child, birth, effective in candidates:
        issues = []
        name, classification = tariffs.get(child.contract.pk, (None, None))
        if classification == TariffVersion.Classification.UNKNOWN:
            issues.append("Tarifklasse ungeklärt.")
        elif classification and classification != TariffVersion.Classification.FAMILY:
            issues.append("Kein Familientarif. Bitte prüfe die Zuordnung.")
        if memberships[child.member.pk] != 1:
            issues.append("Mitgliedschaft fehlt oder ist nicht eindeutig.")
        if (birth.month, birth.day) == (2, 29):
            issues.append("Schalttag: Wechseltermin manuell prüfen.")
        rows.append(
            ChildReview(
                child.member,
                payers.get(child.contract.pk),
                name,
                effective,
                target_tariffs.get(effective.year) if effective is not None else None,
                issues,
            )
        )
    return rows
