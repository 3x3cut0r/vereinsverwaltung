"""Local-only roster for the current contribution year."""

import csv
from datetime import date
from decimal import Decimal
from pathlib import Path

from django.contrib.auth.models import User

from config.club import contract_history
from config.club.models import (
    Affiliation,
    Contract,
    ContractMember,
    Department,
    FeeAssignment,
    Member,
    Membership,
    Person,
    TariffVersion,
)
from sandbox.demo_names import NAMES


def _tariffs(year: int, admin: User) -> dict[str, TariffVersion]:
    with Path(__file__).with_name("demo_tariffs.csv").open(encoding="utf-8", newline="") as data:
        return {
            row["key"]: TariffVersion.objects.create(
                name=row["name"],
                classification=row["classification"],
                year=year,
                annual_date=date(year, 4, 15),
                late_date=date(year, 7, 1),
                full_amount=Decimal(row["full"]),
                late_amount=Decimal(row["late"]),
                source="Lokale Demo nach Referenzordnung 2025",
                created_by=admin,
            )
            for row in csv.DictReader(data)
        }


def _individual_tariff(age: int) -> str:
    if age <= 18:
        return "youth"
    if age >= 70 and age % 5 == 0:
        return "honorary"
    if age > 65:
        return "senior"
    return "passive" if age % 3 == 0 else "active"


def create_roster(departments: list[Department], admin: User, today: date) -> None:
    year = today.year
    tariffs = _tariffs(year, admin)
    role = ContractMember.Role
    families = {child: (child + 30, child + 40, child) for child in range(6)}
    relatives = {index for family in families.values() for index in family}
    ages = (*range(3, 95), 17, 18, 19, 64, 65, 66, 12, 42)
    genders = (
        "wmwwwwmwdmwwmmwmmmwwmwwmwmwmwmmmwwmmmmwwwmmmmmmwmm"
        "mmwmmmmmwdwwmmmmwwwmmwwmmwwmwwwwwdmwwmmmwwwwmwwmwd"
    )
    members: list[Member] = []
    starts: list[date] = []
    for i, ((first, last), age, gender) in enumerate(zip(NAMES, ages, genders, strict=True)):
        birthday = date(year - age, i % 12 + 1, i * 11 % 28 + 1)
        person = Person.objects.create(
            first_name=first, last_name=last, birth_date=birthday, gender=gender
        )
        member = Member.objects.create(number=f"{i + 1:03}", person=person)
        members.append(member)
        start = date(year - min(age - 2, 1 + i % 20), i % 12 + 1, 1)
        if i % 10 == 7:
            start = date(year, 7, 1) if today.month >= 7 else date(year, 1, 1)
        starts.append(start)
        if i == 22:
            Membership.objects.create(
                member=member, start=date(year - 8, 1, 1), end=date(year - 5, 12, 31)
            )
        end = date(year - 1, 12, 31) if i == len(NAMES) - 1 else None
        period = Membership.objects.create(member=member, start=start, end=end)
        for offset in range(2 if i % 4 == 0 else 1):
            Affiliation.objects.create(
                membership=period,
                department=departments[(i + offset) % len(departments)],
                start=start,
                end=end,
                end_at_club_exit=end is not None,
            )

    for i, member in enumerate(members[:-1]):
        if i in families:
            contract = contract_history.create_contract(Contract.Kind.FAMILY, None)
            parent, partner, child = families[i]
            for index, relation in (
                (parent, role.PARENT),
                (partner, role.PARTNER),
                (child, role.CHILD),
            ):
                contract_history.assign(contract, members[index], relation, starts[index])
            contract_history.payer(
                contract, members[parent].person, min(starts[j] for j in families[i])
            )
            tariff = tariffs["family"]
        elif i in relatives:
            continue
        else:
            contract = contract_history.create_contract(Contract.Kind.INDIVIDUAL, None)
            contract_history.assign(contract, member, role.INDIVIDUAL, starts[i])
            payer = members[30 + i % 6] if ages[i] <= 18 else member
            contract_history.payer(contract, payer.person, starts[i])
            tariff = tariffs[_individual_tariff(ages[i])]
        FeeAssignment.objects.create(contract=contract, year=year, tariff=tariff, created_by=admin)
