"""Maintain inclusive contract, payer, and mandate periods."""

from datetime import date, datetime, timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import CharField, Model, Q

from .models import (
    Contract,
    ContractMember,
    ContractPolicy,
    Department,
    Mandate,
    Member,
    PayerAssignment,
    Person,
)

_ROLES: dict[str, tuple[str, ...]] = {
    Contract.Kind.INDIVIDUAL: (ContractMember.Role.INDIVIDUAL,),
    Contract.Kind.FAMILY: (
        ContractMember.Role.CHILD,
        ContractMember.Role.PARTNER,
        ContractMember.Role.PARENT,
        ContractMember.Role.UNKNOWN,
    ),
}
_DAY = timedelta(days=1)


def _lock_policy() -> ContractPolicy:
    """Serialize history changes, including writes to a scope with no rows yet."""
    policy, _ = ContractPolicy.objects.select_for_update().get_or_create(
        pk=1, defaults={"enabled": False}
    )
    return policy


def _saved[T: Model](model: type[T], instance: T, error: str) -> T:
    if not isinstance(instance, model) or instance.pk is None:
        raise ValidationError(error)
    try:
        return model._default_manager.get(pk=instance.pk)
    except model.DoesNotExist as exc:
        raise ValidationError(error) from exc


def _contract(contract: Contract) -> Contract:
    return _saved(Contract, contract, "Der Vertrag wurde nicht gefunden.")


def _check_date(value: date) -> None:
    if not isinstance(value, date) or isinstance(value, datetime):
        raise ValidationError("Bitte gib ein gültiges Datum an.")


def _check_period(start: date, end: date | None) -> None:
    _check_date(start)
    if end is not None:
        _check_date(end)
        if end < start:
            raise ValidationError("Das Ende darf nicht vor dem Beginn liegen.")


def _check_payer_period(assignment: PayerAssignment, start: date, end: date | None) -> None:
    if start < assignment.start or (
        assignment.end is not None and (end is None or end > assignment.end)
    ):
        raise ValidationError("Die Mandatslaufzeit muss innerhalb der Zahlerzuordnung liegen.")


def _ends_on_or_after(day: date, prefix: str = "") -> Q:
    return Q(**{f"{prefix}end__isnull": True}) | Q(**{f"{prefix}end__gte": day})


def _close_open_period(period: ContractMember | PayerAssignment, start: date) -> None:
    if period.start >= start or (period.end is not None and period.end >= start):
        raise ValidationError("Der Beginn überschneidet sich mit einem bestehenden Zeitraum.")
    if period.end is None:
        period.end = start - _DAY
        period.save(update_fields=["end"])


def _close_mandate(evidence: Mandate, start: date) -> None:
    if evidence.start >= start:
        raise ValidationError("Der Wechsel liegt nicht nach dem Beginn eines bestehenden Mandats.")
    if evidence.end is None or evidence.end >= start:
        if evidence.revoked:
            raise ValidationError(
                "Die Laufzeit eines widerrufenen Mandats kann nicht geändert werden."
            )
        evidence.end = start - _DAY
        evidence.save(update_fields=["end"])


@transaction.atomic
def change_policy(enabled: bool) -> None:
    policy = _lock_policy()
    if not isinstance(enabled, bool):
        raise ValidationError("Bitte gib an, ob Abteilungsverträge zugelassen sind.")
    if not enabled and Contract.objects.filter(department__isnull=False).exists():
        raise ValidationError(
            "Abteilungsverträge können nach dem Anlegen nicht deaktiviert werden."
        )
    if policy.enabled != enabled:
        policy.enabled = enabled
        policy.save(update_fields=["enabled"])


@transaction.atomic
def create_contract(kind: str, department: Department | None) -> Contract:
    policy = _lock_policy()
    if not isinstance(kind, str) or kind not in _ROLES:
        raise ValidationError("Die Vertragsart ist ungültig.")
    if department is not None:
        if not policy.enabled:
            raise ValidationError("Abteilungsverträge sind nicht aktiviert.")
        department = _saved(Department, department, "Die Abteilung wurde nicht gefunden.")
    return Contract.objects.create(kind=kind, department=department)


@transaction.atomic
def assign(contract: Contract, member: Member, role: str, start: date) -> None:
    _lock_policy()
    contract = _contract(contract)
    member = _saved(Member, member, "Das Mitglied wurde nicht gefunden.")
    _check_date(start)
    if role not in _ROLES.get(contract.kind, ()):
        raise ValidationError("Die Rolle ist für diese Vertragsart nicht zulässig.")
    if (
        contract.kind == Contract.Kind.INDIVIDUAL
        and ContractMember.objects.filter(contract=contract).exclude(member=member).exists()
    ):
        raise ValidationError("Ein Einzelvertrag darf nur einem Mitglied zugeordnet sein.")

    previous = (
        ContractMember.objects.filter(member=member, contract__department=contract.department)
        .order_by("-start", "-pk")
        .first()
    )
    if previous is not None:
        _close_open_period(previous, start)
    ContractMember.objects.create(contract=contract, member=member, role=role, start=start)


@transaction.atomic
def leave(contract: Contract, assignment: ContractMember, end: date) -> None:
    _lock_policy()
    contract = _contract(contract)
    _check_date(end)
    error = "Die offene Mitgliedszuordnung ist ungültig oder wurde inzwischen geändert."
    if not isinstance(assignment, ContractMember) or assignment._state.adding:
        raise ValidationError(error)
    period = ContractMember.objects.filter(
        pk=assignment.pk,
        contract=assignment.contract,
        member=assignment.member,
        role=assignment.role,
        start=assignment.start,
        end__isnull=True,
    ).first()
    if period is None or period.contract != contract or assignment.end is not None:
        raise ValidationError(error)
    _check_period(period.start, end)
    period.end = end
    period.save(update_fields=["end"])


@transaction.atomic
def payer(contract: Contract, person: Person, start: date) -> None:
    _lock_policy()
    contract = _contract(contract)
    person = _saved(Person, person, "Die Person wurde nicht gefunden.")
    _check_date(start)
    previous = PayerAssignment.objects.filter(contract=contract).order_by("-start", "-pk").first()
    if previous is not None:
        was_open = previous.end is None
        _close_open_period(previous, start)
        if was_open:
            overlapping = Mandate.objects.filter(
                payer=previous, start__lt=start, revoked=False
            ).filter(_ends_on_or_after(start))
            for evidence in overlapping:
                _close_mandate(evidence, start)
    PayerAssignment.objects.create(contract=contract, person=person, start=start)


@transaction.atomic
def mandate(
    contract: Contract,
    payer: PayerAssignment,
    reference: str,
    signed: date,
    start: date,
    end: date | None,
) -> None:
    _lock_policy()
    contract = _contract(contract)
    payer = _saved(PayerAssignment, payer, "Die Zahlerzuordnung wurde nicht gefunden.")
    if payer.contract != contract:
        raise ValidationError("Die Zahlerzuordnung gehört nicht zu diesem Vertrag.")
    _check_period(start, end)
    _check_date(signed)
    if signed > start:
        raise ValidationError("Das Mandat darf nicht vor seiner Unterzeichnung beginnen.")
    _check_payer_period(payer, start, end)
    if not isinstance(reference, str) or not reference.strip() or "\x00" in reference:
        raise ValidationError("Bitte gib eine gültige Mandatsreferenz an.")
    reference = reference.strip()
    field = Mandate._meta.get_field("reference")
    assert isinstance(field, CharField)
    limit = field.max_length
    if limit is not None and len(reference) > limit:
        raise ValidationError("Die Mandatsreferenz ist zu lang.")
    if Mandate.objects.filter(reference=reference).exists():
        raise ValidationError("Diese Mandatsreferenz wird bereits verwendet.")

    previous = Mandate.objects.filter(payer=payer).order_by("-start", "-pk").first()
    if previous is not None:
        _close_mandate(previous, start)
    person = payer.person
    Mandate.objects.create(
        payer=payer,
        payer_name=f"{person.first_name} {person.last_name}",
        reference=reference,
        signed=signed,
        start=start,
        end=end,
    )


@transaction.atomic
def revoke(contract: Contract, mandate: Mandate, end: date) -> None:
    _lock_policy()
    contract = _contract(contract)
    mandate = _saved(Mandate, mandate, "Das Mandat wurde nicht gefunden.")
    if mandate.payer.contract != contract:
        raise ValidationError("Das Mandat gehört nicht zu diesem Vertrag.")
    _check_date(end)
    _check_period(mandate.start, end)
    _check_payer_period(mandate.payer, mandate.start, end)
    if mandate.revoked:
        raise ValidationError("Das Mandat wurde bereits widerrufen.")
    if mandate.end is not None and end > mandate.end:
        raise ValidationError("Ein Widerruf darf die Mandatslaufzeit nicht verlängern.")
    mandate.end = end
    mandate.revoked = True
    mandate.save(update_fields=["end", "revoked"])


def current_mandate(contract: Contract, day: date) -> Mandate | None:
    """Return evidence valid on the day, including the last day of a revocation."""
    contract = _contract(contract)
    _check_date(day)
    return (
        Mandate.objects.filter(payer__contract=contract, payer__start__lte=day, start__lte=day)
        .filter(_ends_on_or_after(day), _ends_on_or_after(day, "payer__"))
        .order_by("-start", "-pk")
        .first()
    )
