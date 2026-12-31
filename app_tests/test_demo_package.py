import json
import subprocess
import sys
from dataclasses import FrozenInstanceError, asdict
from datetime import date
from hashlib import sha256
from pathlib import Path

from django.core import mail
from django.test import SimpleTestCase

from config.access import ROLES
from sandbox import demo_package
from sandbox.demo_package import reference_package


class DemoPackageTests(SimpleTestCase):
    def test_reference_profile_exports_the_same_v1_snapshot(self) -> None:
        from config.club.profiles import reference

        package = reference_package("1")
        self.assertIs(package, reference.PACKAGE)
        self.assertEqual(
            package.key, f"{reference.RESOURCE_PREFIX}-{reference.CLUB_IDENTIFIER.lower()}"
        )
        self.assertIn(reference.CLUB_IDENTIFIER, package.short_name)

    def test_reference_profile_import_does_not_load_django(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                "-S",
                "-c",
                "import sys; from config.club.profiles.reference import PACKAGE; "
                "assert PACKAGE.version == '1'; "
                "assert not any(name.split('.')[0] == 'django' for name in sys.modules)",
            ],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_legacy_type_imports_match_the_snapshot_types(self) -> None:
        package = reference_package("1")
        period = package.members[0].periods[0]
        for value, exported_type in (
            (package, demo_package.DemoPackage),
            (package.departments[0], demo_package.Department),
            (package.accounts[0], demo_package.Account),
            (package.members[0], demo_package.Member),
            (period, demo_package.Membership),
            (period.affiliations[0], demo_package.Affiliation),
        ):
            self.assertIs(type(value), exported_type)

    def test_v1_snapshot_content_is_stable(self) -> None:
        content = json.dumps(asdict(reference_package("1")), sort_keys=True, default=str)
        self.assertEqual(
            sha256(content.encode()).hexdigest(),
            "377227ef15424effcdc133921c9546f43bfb1a6cc34a5ae2362215f367fe68bb",
        )

    def test_exact_version_is_read_only_and_sends_no_mail(self) -> None:
        package = reference_package("1")
        self.assertEqual(package.version, "1")
        self.assertRaises(FrozenInstanceError, setattr, package, "version", "2")
        self.assertRaises(FrozenInstanceError, setattr, package.members[0], "number", "999")
        self.assertIs(reference_package("1"), package)
        self.assertEqual(mail.outbox, [])

    def test_incompatible_versions_do_not_fall_back(self) -> None:
        for version in ("", "0", "01", "2", "latest"):
            with self.subTest(version=version), self.assertRaises(ValueError):
                reference_package(version)
        self.assertEqual(mail.outbox, [])

    def test_v1_payload_allows_departments_but_no_policy_or_mapping(self) -> None:
        package = reference_package("1")
        self.assertEqual(
            set(vars(package)),
            {"key", "version", "name", "short_name", "departments", "accounts", "members"},
        )
        self.assertEqual(set(vars(package.departments[0])), {"name", "released_to_board"})
        self.assertEqual(set(vars(package.accounts[0])), {"role", "head_of"})
        member = package.members[0]
        self.assertEqual(set(vars(member)), {"number", "first_name", "last_name", "periods"})
        period = member.periods[0]
        self.assertEqual(set(vars(period)), {"start", "affiliations", "notice", "end"})
        self.assertEqual(
            set(vars(period.affiliations[0])), {"department", "start", "end", "end_at_club_exit"}
        )

    def test_departments_and_reserved_role_accounts(self) -> None:
        package = reference_package("1")
        released = [d.name for d in package.departments if d.released_to_board]
        (released_department,) = released
        roles = {
            "administrator",
            "membership",
            "treasurer",
            "board",
            "department",
            "preview",
            "importer",
            "exporter",
        }
        self.assertCountEqual([account.role for account in package.accounts], roles)
        self.assertTrue(roles.issubset(ROLES))
        for account in package.accounts:
            self.assertEqual(account.email, f"{account.role}@example.invalid")
            self.assertEqual(
                account.head_of, released_department if account.role == "department" else None
            )

    def test_member_histories_cover_departments_and_respect_inclusive_dates(self) -> None:
        package = reference_package("1")
        self.assertEqual(len({m.number for m in package.members}), len(package.members))
        departments = set()
        for member in package.members:
            self.assertTrue(member.first_name.strip())
            self.assertTrue(member.last_name.strip())
            self.assertTrue(member.periods)
            previous_end = date.min
            for period in member.periods:
                self.assertGreater(period.start, previous_end)
                previous_end = period.end or date.max
                self.assertLessEqual(period.start, previous_end)
                if period.notice is not None:
                    self.assertLessEqual(period.start, period.notice)
                    self.assertLessEqual(period.notice, previous_end)
                last_end: dict[str, date] = {}
                for row in sorted(period.affiliations, key=lambda item: item.start):
                    departments.add(row.department)
                    self.assertGreater(row.start, last_end.get(row.department, date.min))
                    last_end[row.department] = row.end or date.max
                    self.assertLessEqual(period.start, row.start)
                    self.assertLessEqual(row.start, row.end or date.max)
                    self.assertLessEqual(row.end or date.max, previous_end)
                    if row.end_at_club_exit:
                        self.assertIsNotNone(period.end)
                        self.assertEqual(row.end, period.end)
        self.assertEqual(departments, {d.name for d in package.departments})

    def test_multiple_affiliations_exit_and_reentry_are_distinct(self) -> None:
        members = {member.number: member for member in reference_package("1").members}
        active = members["001"].periods[0]
        self.assertIsNone(active.end)
        self.assertEqual(len({row.department for row in active.affiliations if row.end is None}), 2)
        (former,) = members["002"].periods
        self.assertEqual(former.notice, date(2024, 11, 1))
        self.assertEqual(former.end, date(2024, 12, 31))
        self.assertTrue(former.affiliations[0].end_at_club_exit)
        first, second = members["003"].periods
        self.assertEqual(first.end, date(2022, 12, 31))
        self.assertEqual(second.start, date(2024, 1, 1))
        self.assertIsNone(second.end)
        (continuing,) = members["004"].periods
        self.assertIsNone(continuing.end)
        old, new = continuing.affiliations
        self.assertNotEqual(old.department, new.department)
        self.assertEqual(old.end, date(2025, 3, 31))
        self.assertFalse(old.end_at_club_exit)
        self.assertEqual(new.start, date(2025, 4, 1))
        self.assertIsNone(new.end)
