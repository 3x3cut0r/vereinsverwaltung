from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]


class ProjectCommandsTest(TestCase):
    def test_project_commands_match_developer_instructions(self) -> None:
        commands = ROOT / ".opencode" / "commands"
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for action in ("start", "next", "check"):
            name = f"project-{action}"
            self.assertTrue((commands / f"{name}.md").is_file(), name)
            self.assertIn(f"`/{name}`", readme)
        self.assertIn("$ARGUMENTS", (commands / "project-next.md").read_text(encoding="utf-8"))
        self.assertIn("/project-next", (ROOT / "AGENTS.md").read_text(encoding="utf-8"))
        self.assertNotRegex(readme, r"(?i)/tsv-(start|next|check)\b")
        for path in [*commands.glob("*.md"), ROOT / "AGENTS.md", ROOT / "PROMPT.md"]:
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(f"{path.name}\n{text}", r"(?i)\btsv-|aschach", str(path))
