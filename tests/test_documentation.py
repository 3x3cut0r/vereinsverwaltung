import tomllib
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]


class DocumentationTest(TestCase):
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
