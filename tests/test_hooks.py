"""Exercise installed Git hooks without creating commits or touching the working tree."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class HookTests(unittest.TestCase):
    def setUp(self) -> None:
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.repo = Path(workspace.name)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        self.run_tool("git", "init", "-q", "-b", "develop")
        shutil.copy(ROOT / ".pre-commit-config.yaml", self.repo)
        (self.repo / ".venv-tools").symlink_to(ROOT / ".venv-tools", target_is_directory=True)
        (self.repo / "tools").mkdir()
        shutil.copy(ROOT / "tools/check_commits.py", self.repo / "tools")
        self.run_tool(".venv-tools/bin/pre-commit", "install")

    def run_tool(self, *args: str, expected: int = 0) -> None:
        result = subprocess.run(
            args, cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=30
        )
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)

    def test_main_blocks_direct_commits_even_with_valid_message(self) -> None:
        self.run_tool("git", "symbolic-ref", "HEAD", "refs/heads/main")
        (self.repo / "message").write_text("docs: explain release checks\n")
        self.run_tool("git", "hook", "run", "pre-commit", expected=1)
        self.run_tool("git", "hook", "run", "commit-msg", "--", "message", expected=1)

    def test_develop_checks_the_message_and_staged_files(self) -> None:
        self.run_tool("git", "hook", "run", "pre-commit")
        message = self.repo / "message"
        message.write_text("docs: explain release checks\n\n# Template hint\n")
        self.run_tool("git", "hook", "run", "commit-msg", "--", "message")
        message.write_text("wip\n")
        self.run_tool("git", "hook", "run", "commit-msg", "--", "message", expected=1)
        (self.repo / "broken.json").write_text("{invalid}")
        self.run_tool("git", "add", "--", "broken.json")
        self.run_tool("git", "hook", "run", "pre-commit", expected=1)

    def test_unreviewed_example_is_blocked_by_path(self) -> None:
        (self.repo / "examples").mkdir()
        (self.repo / "examples/unreviewed.txt").write_text("synthetic\n")
        self.run_tool("git", "add", "--", "examples/unreviewed.txt")
        self.run_tool("git", "hook", "run", "pre-commit", expected=1)

    def test_only_reviewed_workbook_bytes_at_the_reviewed_path_pass(self) -> None:
        path = Path("examples/blsv-export.xls")
        (self.repo / path.parent).mkdir()
        workbook = self.repo / path
        shutil.copy(ROOT / path, workbook)
        self.run_tool("git", "add", "--", str(path))
        self.run_tool("git", "hook", "run", "pre-commit")
        workbook.write_bytes(workbook.read_bytes() + b"\x00")
        self.run_tool("git", "add", "--", str(path))
        self.run_tool("git", "hook", "run", "pre-commit", expected=1)
        shutil.copy(ROOT / path, workbook)
        shutil.copy(workbook, workbook.with_name("other.xls"))
        self.run_tool("git", "add", "--", "examples")
        self.run_tool("git", "hook", "run", "pre-commit", expected=1)
