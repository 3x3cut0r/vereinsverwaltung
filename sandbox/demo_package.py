"""Synthetic reference data, independent of application defaults and local seeding."""

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Department:
    name: str
    released_to_board: bool = False


@dataclass(frozen=True)
class Account:
    role: str
    head_of: str | None = None

    @property
    def email(self) -> str:
        return f"{self.role}@example.invalid"


@dataclass(frozen=True)
class Affiliation:
    department: str
    start: date
    end: date | None = None
    end_at_club_exit: bool = False


@dataclass(frozen=True)
class Membership:
    start: date
    affiliations: tuple[Affiliation, ...]
    notice: date | None = None
    end: date | None = None


@dataclass(frozen=True)
class Member:
    number: str
    first_name: str
    last_name: str
    periods: tuple[Membership, ...]


@dataclass(frozen=True)
class DemoPackage:
    key: str
    version: str
    name: str
    short_name: str
    departments: tuple[Department, ...]
    accounts: tuple[Account, ...]
    members: tuple[Member, ...]


_REFERENCE_V1 = DemoPackage(
    key="tsv-aschach",
    version="1",
    name="TSV Aschach 1946 e. V.",
    short_name="TSV Aschach",
    departments=(
        Department("Fußball"),
        Department("Tischtennis"),
        Department("Volleyball", released_to_board=True),
        Department("Gymnastik"),
        Department("Mountainbike"),
        Department("Kickboxen"),
        Department("Walking"),
    ),
    accounts=(
        Account("administrator"),
        Account("membership"),
        Account("treasurer"),
        Account("board"),
        Account("department", head_of="Volleyball"),
        Account("preview"),
        Account("importer"),
        Account("exporter"),
    ),
    members=(
        Member(
            "001",
            "Mika",
            "Beispiel",
            periods=(
                Membership(
                    start=date(2023, 3, 1),
                    affiliations=(
                        Affiliation("Volleyball", date(2023, 3, 1)),
                        Affiliation("Tischtennis", date(2025, 6, 1)),
                    ),
                ),
            ),
        ),
        Member(
            "002",
            "Kim",
            "Beispiel",
            periods=(
                Membership(
                    start=date(2021, 5, 1),
                    notice=date(2024, 11, 1),
                    end=date(2024, 12, 31),
                    affiliations=(
                        Affiliation(
                            "Fußball", date(2021, 5, 1), date(2024, 12, 31), end_at_club_exit=True
                        ),
                    ),
                ),
            ),
        ),
        Member(
            "003",
            "Lou",
            "Beispiel",
            periods=(
                Membership(
                    start=date(2020, 9, 1),
                    notice=date(2022, 10, 1),
                    end=date(2022, 12, 31),
                    affiliations=(Affiliation("Kickboxen", date(2020, 9, 1), date(2022, 6, 30)),),
                ),
                Membership(
                    start=date(2024, 1, 1),
                    affiliations=(Affiliation("Mountainbike", date(2024, 1, 1)),),
                ),
            ),
        ),
        Member(
            "004",
            "Robin",
            "Beispiel",
            periods=(
                Membership(
                    start=date(2024, 2, 1),
                    affiliations=(
                        Affiliation("Gymnastik", date(2024, 2, 1), date(2025, 3, 31)),
                        Affiliation("Walking", date(2025, 4, 1)),
                    ),
                ),
            ),
        ),
    ),
)


def reference_package(version: str) -> DemoPackage:
    if version != _REFERENCE_V1.version:
        raise ValueError("Unsupported demo package version")
    return _REFERENCE_V1
