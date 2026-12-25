"""Check the CI workflow contract and run its gate with synthetic inputs."""

import re
import subprocess
import unittest
from pathlib import Path
from typing import Any, ClassVar, cast

import yaml

ROOT = Path(__file__).resolve().parents[1]
BRANCHES = {"develop", "main"}


def load_config(path: str) -> dict[str, Any]:
    with (ROOT / path).open(encoding="utf-8") as config_file:
        return cast("dict[str, Any]", yaml.load(config_file, Loader=yaml.BaseLoader))


class CiGateTests(unittest.TestCase):
    workflow: ClassVar[dict[str, Any]]
    jobs: ClassVar[dict[str, dict[str, Any]]]
    gate: ClassVar[dict[str, Any]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.workflow = load_config(".github/workflows/ci.yml")
        cls.jobs = cls.workflow["jobs"]
        cls.gate = cls.jobs["ci-gate"]

    def test_ci01_triggers_and_dependabot_targets(self) -> None:
        triggers = self.workflow["on"]
        self.assertEqual(set(triggers), {"pull_request", "push"})
        self.assertEqual(set(triggers["push"]), {"branches"})
        pr = triggers["pull_request"]
        self.assertEqual(set(pr), {"branches", "types"})
        self.assertEqual(set(triggers["push"]["branches"]), BRANCHES)
        self.assertEqual(set(pr["branches"]), BRANCHES)
        self.assertTrue(
            {"opened", "synchronize", "reopened", "ready_for_review", "edited"} <= set(pr["types"])
        )
        self.assertNotRegex(
            repr(self.workflow).lower(), r"\b(?:actor|triggering_actor|dependabot)\b"
        )

        updates = load_config(".github/dependabot.yml")["updates"]
        self.assertEqual(
            {update["package-ecosystem"] for update in updates},
            {"pip", "uv", "docker", "github-actions"},
        )
        for update in updates:
            with self.subTest(ecosystem=update["package-ecosystem"]):
                self.assertEqual(update.get("target-branch"), "develop")

    def test_ci01_jobs_are_read_only_hosted_and_pinned(self) -> None:
        permissions = {"contents": "read"}
        self.assertEqual(self.workflow["permissions"], permissions)
        for name, job in self.jobs.items():
            with self.subTest(job=name):
                effective = job.get("permissions", permissions)
                self.assertIn(effective, ({}, permissions))
                self.assertEqual(job["runs-on"], "ubuntu-latest")
                self.assertEqual(job.get("continue-on-error", "false"), "false")
                for step in job["steps"]:
                    if "uses" in step:
                        self.assertRegex(step["uses"], r"^[^@\s]+@[0-9a-f]{40}\Z")
                        if step["uses"].startswith("actions/checkout@"):
                            self.assertEqual(
                                step.get("with", {}).get("persist-credentials"), "false"
                            )
                            self.assertNotIn("ref", step["with"])

    def test_ci01_jobs_have_explicit_timeouts(self) -> None:
        for name, job in self.jobs.items():
            with self.subTest(job=name):
                self.assertRegex(
                    job.get("timeout-minutes", ""),
                    r"^[1-9][0-9]*\Z",
                    "Set timeout-minutes to a positive integer.",
                )

    def test_ci01_quality_and_ci03_metadata_use_the_repository_checks(self) -> None:
        for job_name, command in (
            ("quality", "make check"),
            ("metadata", 'python3 tools/check_commits.py --event "$GITHUB_EVENT_PATH"'),
        ):
            with self.subTest(job=job_name):
                job = self.jobs[job_name]
                self.assertNotIn("if", job)
                self.assertFalse(job.get("needs"))
                steps = [step for step in job["steps"] if step.get("run", "").strip() == command]
                self.assertEqual(len(steps), 1, command)
                self.assertNotIn("if", steps[0])
                self.assertEqual(steps[0].get("continue-on-error", "false"), "false")

    def test_ci02_gate_always_checks_both_results_and_the_source_filter(self) -> None:
        self.assertEqual(set(self.gate["needs"]), {"metadata", "quality"})
        self.assertEqual(re.sub(r"\s+", "", self.gate["if"]), "${{always()}}")
        self.assertEqual(len(self.gate["steps"]), 1)
        step = self.gate["steps"][0]
        self.assertNotIn("if", step)
        self.assertEqual(step.get("continue-on-error", "false"), "false")
        self.assertEqual(step["env"]["METADATA_RESULT"], "${{ needs.metadata.result }}")
        self.assertEqual(step["env"]["QUALITY_RESULT"], "${{ needs.quality.result }}")
        expected = """${{ github.event_name == 'push' ||
            (github.event_name == 'pull_request' &&
             (github.base_ref == 'develop' ||
              (github.base_ref == 'main' && github.head_ref == 'develop' &&
               github.event.pull_request.head.repo.full_name == github.repository))) }}"""
        self.assertEqual(step["env"]["SOURCE_ALLOWED"].split(), expected.split())

    def test_ci02_shell_gate_fails_closed(self) -> None:
        script = self.gate["steps"][0]["run"]
        self.assertNotIn("${{", script)
        valid = {
            "SOURCE_ALLOWED": "true",
            "METADATA_RESULT": "success",
            "QUALITY_RESULT": "success",
        }
        invalid: dict[str, tuple[str | None, ...]] = {
            "SOURCE_ALLOWED": (None, "", "false", "unknown"),
            "METADATA_RESULT": (None, "", "failure", "skipped", "cancelled", "unknown"),
            "QUALITY_RESULT": (None, "", "failure", "skipped", "cancelled", "unknown"),
        }
        cases = [("all valid", valid, 0), ("all missing", {}, 1)]
        for key, values in invalid.items():
            for value in values:
                env = {name: result for name, result in valid.items() if name != key}
                if value is not None:
                    env[key] = value
                cases.append((f"{key}={value!r}", env, 1))

        for case, env, expected_code in cases:
            with self.subTest(case=case):
                result = subprocess.run(
                    ["/bin/bash", "-e", "-c", script],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
                self.assertEqual(result.returncode, expected_code, result.stderr)
