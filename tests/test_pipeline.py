"""Exercise the shared check entry point and cleanup without starting real services."""

import json
import signal
import subprocess
import unittest
from pathlib import Path
from unittest.mock import ANY, call, patch

from tools import test_environments
from tools.test_environments import CheckError, Project

PS = call("ps", "--all", "--quiet")
DOWN = call("down", "--rmi", "local")
UP = call("up", "--build", "--wait", "--wait-timeout", "120")
VOLUME_LS = call("volume", "ls", "--quiet")


class PipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ok = subprocess.CompletedProcess([], 0, stdout=b"", stderr=b"")
        self.compose = self.enterContext(patch.object(Project, "run", return_value=self.ok))
        self.docker = self.enterContext(patch.object(Project, "docker", return_value=b""))

    def test_termination_unwinds_the_disposable_project(self) -> None:
        project = Project("ci", {})
        name = project.volume_name("socket")
        labels = {"com.docker.compose.project": project.name, "com.docker.compose.volume": "socket"}
        self.docker.side_effect = [
            b"unrelated\n",
            b"",
            f"unrelated\n{name}\n".encode(),
            json.dumps([{"Labels": labels}]).encode(),
            b"",
        ]
        with self.assertRaises(SystemExit) as stopped, project.cleanup_on_exit():
            test_environments.terminate(signal.SIGTERM, None)
        self.assertEqual(stopped.exception.code, 143)
        self.assertEqual(self.compose.call_args_list, [PS, DOWN])
        self.assertEqual(
            self.docker.call_args_list,
            [
                VOLUME_LS,
                call("network", "ls", "--format", "{{.Name}}"),
                VOLUME_LS,
                call("volume", "inspect", name),
                call("volume", "rm", name),
            ],
        )

    def test_cleanup_error_preserves_primary_failure(self) -> None:
        project = Project("ci", {})
        self.compose.side_effect = [self.ok, CheckError("cleanup"), self.ok, CheckError("cleanup")]
        with (
            patch("sys.stderr") as stderr,
            self.assertRaisesRegex(CheckError, "primary"),
            project.cleanup_on_exit(),
        ):
            raise CheckError("primary")
        stderr.write.assert_any_call(f"Cleanup also failed for {project.name}.")
        with self.assertRaisesRegex(CheckError, "cleanup"), project.cleanup_on_exit():
            pass
        self.assertEqual(self.compose.call_args_list, [PS, DOWN, PS, DOWN])
        self.assertEqual(self.docker.call_args_list.count(VOLUME_LS), 4)

    def test_check_runs_both_disposable_suites(self) -> None:
        plan = subprocess.check_output(["make", "-n", "check"], text=True)
        for command in ("tools/test_local_stack.sh", "tools/test_environments.py"):
            self.assertIn(command, plan)

    def test_local_start_never_runs_provisioning_commands(self) -> None:
        plan = subprocess.check_output(["make", "-n", "dev"], text=True)
        self.assertIn("up --build --wait", plan)
        self.assertNotIn("manage.py", plan)

    def test_disposable_stack_checks_both_installations(self) -> None:
        script = Path("tools/test_local_stack.sh").read_text(encoding="utf-8")
        probe = "from app_tests.installations import check_installations; check_installations()"
        self.assertIn(f"manage shell -c '{probe}'", script.splitlines())

    def test_disposable_smoke_uses_neutral_project_and_cross_stack_guard(self) -> None:
        script = Path("tools/test_local_stack.sh").read_text(encoding="utf-8")
        self.assertIn('PROJECT="club-smoke-$$-$RANDOM"', script.splitlines())
        self.assertEqual(
            script.count('re.fullmatch(r"club-smoke-[0-9]+-[0-9]+", settings.PROJECT)'), 2
        )
        self.assertIn("-e CLUB_PROJECT=club-prod web python manage.py seed_local --reset", script)

    def test_failed_migration_or_check_still_removes_only_the_disposable_stack(self) -> None:
        for variant in ("dev", "ci"):
            project = Project(variant, {})
            with self.subTest(variant=variant), patch.object(project, "create_external_volume"):
                self.compose.reset_mock()
                expected = [PS]
                results: list[subprocess.CompletedProcess[bytes] | CheckError] = [self.ok]
                if variant == "dev":
                    error = f'external volume "{project.volume_name("database")}" not found'
                    results.append(subprocess.CompletedProcess([], 1, stderr=error.encode()))
                    expected += [
                        call("up", "--no-start", check=False),
                        call(
                            "run",
                            "--build",
                            "--rm",
                            "web",
                            "python",
                            "manage.py",
                            "migrate",
                            "--noinput",
                        ),
                    ]
                else:
                    expected.append(UP)
                self.compose.side_effect = [*results, CheckError("synthetic failure"), self.ok]
                with self.assertRaisesRegex(CheckError, "synthetic failure"), project.probe():
                    self.fail("No test can proceed after a failed startup")
                self.assertEqual(self.compose.call_args_list, [*expected, DOWN])

    def test_ci_checks_migrations_types_and_reports_branch_coverage(self) -> None:
        project = Project("ci", {})
        project.check_application()
        commands = [" ".join(item.args) for item in self.compose.call_args_list]
        for command in (
            "manage.py check",
            "makemigrations --check --dry-run",
            "migrate --check",
            "-m mypy",
            "-m pytest",
        ):
            self.assertTrue(any(command in line for line in commands), command)
        self.assertTrue(self.compose.call_args.kwargs.get("report"))

    def test_failed_tests_propagate_after_successful_start_and_cleanup(self) -> None:
        project = Project("ci", {})
        rejected = subprocess.CompletedProcess([], 1, stderr=b"CommandError: local only")
        self.compose.side_effect = [self.ok, self.ok, self.ok, rejected, self.ok]
        with (
            patch.object(
                project, "check_application", side_effect=CheckError("test failed")
            ) as check,
            self.assertRaisesRegex(CheckError, "test failed"),
            project.probe(),
        ):
            self.fail("The failed test run must not continue")
        check.assert_called_once_with()
        manage = ("exec", "-T", "web", "python", "manage.py")
        self.assertEqual(
            self.compose.call_args_list,
            [
                PS,
                UP,
                call(*manage, "shell", "-c", ANY),
                call(*manage, "seed_local", "--reset", check=False),
                DOWN,
            ],
        )
