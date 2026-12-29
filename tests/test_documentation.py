import re
import tomllib
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]


class DocumentationTest(TestCase):
    def test_feature_handoff_covers_backlog_and_known_cases(self) -> None:
        backlog = (ROOT / "TASKS.md").read_text(encoding="utf-8")
        features = backlog.split("### Membership features after G15", 1)[1].split("\n##", 1)[0]
        tasks = [
            line.split("**")[1].split()[0]
            for line in features.splitlines()
            if line.startswith("- [")
        ]
        self.assertIn("T04", tasks)
        self.assertIn("T10", tasks)
        plan = (ROOT / "docs/TESTS.md").read_text(encoding="utf-8")
        required = {
            "T04": {"A03", "F03"},
            "T05": {"B06"},
            "T06": {"A03", "I04", "I05"},
            "T07": {"A03"},
            "T09": {"A03", "X07"},
        }
        for task, section in zip(tasks, features.split("\n- [")[1:], strict=True):
            pattern = r"\b(?![GT]\d)([A-Z]+)(\d{2})(?:[\u2013-]\1(\d{2}))?\b"
            for prefix, start, end in re.findall(pattern, section):
                numbers = range(int(start), int(end or start) + 1)
                required.setdefault(task, set()).update(f"{prefix}{n:02}" for n in numbers)
        handoff = plan.split("## Feature handoff (G15)", 1)[1].split("\n##", 1)[0]
        cases = {
            line.split("|")[1].strip()
            for line in plan.replace(handoff, "").splitlines()
            if line.startswith("| ")
        }
        rows = [line for line in handoff.splitlines() if line.startswith(("| T0", "| T1"))]
        self.assertCountEqual([row.split("|")[1].strip() for row in rows], tasks)
        for row in rows:
            task, policy, reference, checks = (cell.strip() for cell in row.strip("|").split("|"))
            with self.subTest(task=task):
                self.assertTrue(policy and reference and checks)
                mapped = checks.split(", ")
                self.assertFalse(required[task].difference(mapped))
                for case in mapped:
                    self.assertIn(case, cases)

    def test_reference_pages_are_separate_and_reachable(self) -> None:
        docs = ROOT / "docs"
        index = (docs / "index.md").read_text(encoding="utf-8")
        with (ROOT / "zensical.toml").open("rb") as config:
            nav = tomllib.load(config)["project"]["nav"]
        self.assertIn("index.md", nav)
        sections = {}
        for item in nav:
            if isinstance(item, dict):
                sections.update(item)
        references = {"RULES.md", "DEMO.md"}
        self.assertIn("MEMBERS.md", sections["Anleitungen"])
        self.assertTrue(references.issubset(sections["Praxisbeispiele"]))
        self.assertTrue(references.isdisjoint(sections["Anleitungen"]))
        technical = {"ARCHITECTURE.md", "DEVELOPMENT.md", "GUIDELINES.md", "TESTS.md"}
        self.assertTrue(technical.issubset(sections["Entwicklung"]))
        for page in references | technical | {"MEMBERS.md"}:
            self.assertTrue((docs / page).is_file(), page)
            self.assertIn(f"]({page})", index)
