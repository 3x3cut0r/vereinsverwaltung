import re
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_COMMANDS = ("project-start", "project-next", "project-check")
COMMAND_NAME = re.compile(r"project-[a-z0-9]+(?:-[a-z0-9]+)*")
# Standalone slash tokens are commands; exclude path components, link targets, and closing tags.
COMMAND_REFERENCE = re.compile(
    r"(?<![\w./~@%:+<\\-])(?<!\]\()/([\w-]+)(?![\w/~@%:+\\-]|\.\w|[?#][\w%])"
)


class ProjectCommandsTest(TestCase):
    def test_project_commands_match_developer_instructions(self) -> None:
        self._check_project_commands(ROOT)

    def test_rejects_stale_references_in_each_command_document(self) -> None:
        for document, reference in (
            ("README.md", "`/other-next G02`"),
            ("AGENTS.md", "/other-next."),
            ("PROMPT.md", "(/other-next)"),
            (".opencode/commands/project-check.md", "```\n/other-next\n```"),
        ):
            with self.subTest(document=document), TemporaryDirectory() as directory:
                root = self._make_fixture(directory)
                path = root / document
                path.write_text(
                    f"{path.read_text(encoding='utf-8')}\n{reference}\n", encoding="utf-8"
                )
                with self.assertRaisesRegex(AssertionError, r"/other-next"):
                    self._check_project_commands(root)

    def test_rejects_invalid_installed_command_names(self) -> None:
        for name in ("other-next", "project-", "project-Fix", "project-fix_now", "project--fix"):
            with self.subTest(name=name), TemporaryDirectory() as directory:
                root = self._make_fixture(directory)
                (root / ".opencode" / "commands" / f"{name}.md").write_text(
                    "Review.\n", encoding="utf-8"
                )
                with self.assertRaisesRegex(AssertionError, rf"{name}\.md"):
                    self._check_project_commands(root)

    def test_rejects_reference_to_uninstalled_project_command(self) -> None:
        with TemporaryDirectory() as directory:
            root = self._make_fixture(directory)
            (root / "PROMPT.md").write_text("Run `/project-review`.\n", encoding="utf-8")
            with self.assertRaisesRegex(AssertionError, r"/project-review"):
                self._check_project_commands(root)

    def test_accepts_valid_command_references_and_ignores_paths(self) -> None:
        with TemporaryDirectory() as directory:
            root = self._make_fixture(directory)
            (root / ".opencode" / "commands" / "project-review-2.md").write_text(
                "Review.\n", encoding="utf-8"
            )
            (root / "PROMPT.md").write_text(
                "Run `/project-review-2` or /project-next.\n"
                "See `/setup/`, `/member-list/export/`, `/member-list.md`, `docs/member-list`, "
                "`/tmp/member-list`, [members](/member-list), and https://example.test/member-list.\n",
                encoding="utf-8",
            )
            self._check_project_commands(root)

    def _make_fixture(self, directory: str) -> Path:
        root = Path(directory)
        commands = root / ".opencode" / "commands"
        commands.mkdir(parents=True)
        for name in EXPECTED_COMMANDS:
            (commands / f"{name}.md").write_text("Input arguments: $ARGUMENTS\n", encoding="utf-8")
        (root / "README.md").write_text(
            "`/project-start`, `/project-next`, `/project-check`\n", encoding="utf-8"
        )
        (root / "AGENTS.md").write_text("Run `/project-next`.\n", encoding="utf-8")
        (root / "PROMPT.md").write_text("Read AGENTS.md.\n", encoding="utf-8")
        return root

    def _check_project_commands(self, root: Path) -> None:
        commands = root / ".opencode" / "commands"
        installed: dict[str, Path] = {}
        for path in sorted(commands.rglob("*.md")):
            if path.is_file():
                name = path.relative_to(commands).with_suffix("").as_posix()
                self.assertIsNotNone(
                    COMMAND_NAME.fullmatch(name), f"Invalid command file: {path.relative_to(root)}"
                )
                installed[name] = path

        readme = root / "README.md"
        agents = root / "AGENTS.md"
        documents = {
            path: path.read_text(encoding="utf-8")
            for path in (readme, agents, root / "PROMPT.md", *installed.values())
        }
        for name in EXPECTED_COMMANDS:
            self.assertIn(name, installed, f"Missing command file: {name}.md")
            self.assertIn(f"`/{name}`", documents[readme])
        self.assertIn("$ARGUMENTS", documents[installed["project-next"]])
        self.assertIn("project-next", COMMAND_REFERENCE.findall(documents[agents]))

        for path, text in documents.items():
            for name in COMMAND_REFERENCE.findall(text):
                self.assertIn(name, installed, f"{path.relative_to(root)}: unknown command /{name}")
