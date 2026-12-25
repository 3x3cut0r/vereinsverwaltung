"""Exercise the shared check entry point and cleanup without starting real services."""

import signal
import subprocess
import unittest
from unittest.mock import patch

from tools import test_environments
from tools.test_environments import CheckError, Project


class PipelineTests(unittest.TestCase):
    def test_termination_unwinds_the_disposable_project(self) -> None:
        project = Project("ci", {})
        with patch.object(project, "run") as run:
            with self.assertRaises(SystemExit) as stopped, project.cleanup_on_exit():
                test_environments.terminate(signal.SIGTERM, None)
            self.assertEqual(stopped.exception.code, 143)
            run.assert_called_once_with("down", "--volumes", "--rmi", "local")

    def test_cleanup_error_preserves_primary_failure(self) -> None:
        project = Project("ci", {})
        with patch.object(project, "run", side_effect=CheckError("cleanup")):
            with (
                patch("sys.stderr"),
                self.assertRaisesRegex(CheckError, "primary"),
                project.cleanup_on_exit(),
            ):
                raise CheckError("primary")
            with self.assertRaisesRegex(CheckError, "cleanup"), project.cleanup_on_exit():
                pass

    def test_check_runs_both_disposable_suites(self) -> None:
        plan = subprocess.check_output(["make", "-n", "check"], text=True)
        for command in ("tools/test_local_stack.sh", "tools/test_environments.py"):
            self.assertIn(command, plan)

    def test_failed_migration_or_check_still_removes_only_the_disposable_stack(self) -> None:
        for variant in ("dev", "ci"):
            project = Project(variant, {})
            with self.subTest(variant=variant), patch.object(project, "run") as run:
                run.side_effect = [CheckError("synthetic failure"), None]
                with self.assertRaisesRegex(CheckError, "synthetic failure"), project.probe():
                    self.fail("No test can proceed after a failed startup")
                self.assertEqual(run.call_args.args, ("down", "--volumes", "--rmi", "local"))

    def test_ci_checks_migrations_types_and_reports_branch_coverage(self) -> None:
        project = Project("ci", {})
        with patch.object(project, "run") as run:
            project.check_application()
        commands = [" ".join(item.args) for item in run.call_args_list]
        for command in (
            "manage.py check",
            "makemigrations --check --dry-run",
            "migrate --check",
            "-m mypy",
            "-m pytest",
        ):
            self.assertTrue(any(command in line for line in commands), command)
        self.assertTrue(run.call_args.kwargs.get("report"))

    def test_failed_tests_propagate_after_successful_start_and_cleanup(self) -> None:
        project = Project("ci", {})
        rejected = subprocess.CompletedProcess([], 1, stderr=b"CommandError: local only")
        with (
            patch.object(project, "run", return_value=rejected) as run,
            patch.object(project, "check_application", side_effect=CheckError("test failed")),
        ):
            with self.assertRaisesRegex(CheckError, "test failed"), project.probe():
                self.fail("The failed test run must not continue")
            self.assertEqual(run.call_args.args, ("down", "--volumes", "--rmi", "local"))
