"""Reference club identity and its immutable synthetic demo snapshot."""

from datetime import date
from pathlib import Path

from sandbox.demo_types import Account, Affiliation, DemoPackage, Department, Member, Membership

__all__ = ["CLUB_IDENTIFIER", "CREST_PATH", "PACKAGE", "RESOURCE_PREFIX"]

CLUB_IDENTIFIER = "Aschach"
RESOURCE_PREFIX = "tsv"
CREST_PATH = Path(__file__).with_name("reference_crest.png")


PACKAGE = DemoPackage(
    key=f"{RESOURCE_PREFIX}-{CLUB_IDENTIFIER.lower()}",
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
