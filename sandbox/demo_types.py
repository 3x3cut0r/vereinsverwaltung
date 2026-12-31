"""Immutable record types for synthetic demo snapshots."""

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
