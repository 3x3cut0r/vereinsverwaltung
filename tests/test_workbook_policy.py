import os
import re
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

from tools import check_commits

WORKBOOK = Path("examples/blsv-export.xls")


class WorkbookPolicyTests(unittest.TestCase):
    def test_reviewed_workbook_is_accepted_but_changed_copy_is_rejected(self) -> None:
        reviewed = (Path(__file__).resolve().parents[1] / WORKBOOK).read_bytes()
        repo = self.enterContext(tempfile.TemporaryDirectory())
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env.update(
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_CONFIG_NOSYSTEM="1",
            GIT_AUTHOR_NAME="Workbook Policy Test",
            GIT_COMMITTER_NAME="Workbook Policy Test",
            GIT_AUTHOR_EMAIL="test@example.invalid",
            GIT_COMMITTER_EMAIL="test@example.invalid",
        )
        self.enterContext(patch.dict(os.environ, env, clear=True))
        self.enterContext(chdir(repo))

        git = check_commits.git
        git("init", "--quiet", "--template=", "--initial-branch=workbook-policy")
        git("commit", "--quiet", "--allow-empty", "-m", "test: establish workbook history")
        base = git("rev-parse", "HEAD").strip()

        WORKBOOK.parent.mkdir()
        WORKBOOK.write_bytes(reviewed)
        git("add", "--", WORKBOOK.as_posix())
        git("commit", "--quiet", "-m", "test: add reviewed workbook")
        approved = git("rev-parse", "HEAD").strip()

        with self.subTest(check="range", workbook="reviewed"):
            check_commits.check_range(base, approved)
        with self.subTest(check="checkout", workbook="reviewed"):
            check_commits.check_checkout()

        WORKBOOK.write_bytes(reviewed + b"\x00")
        git("add", "--", WORKBOOK.as_posix())
        git("commit", "--quiet", "-m", "test: change workbook bytes")
        changed = git("rev-parse", "HEAD").strip()

        path_pattern = re.escape(WORKBOOK.as_posix())
        with (
            self.subTest(check="range", workbook="changed"),
            self.assertRaisesRegex(ValueError, path_pattern),
        ):
            check_commits.check_range(approved, changed)
        with (
            self.subTest(check="checkout", workbook="changed"),
            self.assertRaisesRegex(ValueError, path_pattern),
        ):
            check_commits.check_checkout()
