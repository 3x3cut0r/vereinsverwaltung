"""Guard the supported runtime and the deliberately separate Pages deployment."""

import re
import tomllib
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


class ReleaseContractTests(unittest.TestCase):
    def test_python_and_django_stay_on_the_supported_lts_lines(self) -> None:
        version = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
        with (ROOT / "pyproject.toml").open("rb") as project_file:
            project = tomllib.load(project_file)
        python_image = re.search(
            r"^FROM python:([0-9]+\.[0-9]+\.[0-9]+)-slim-trixie AS base$",
            (ROOT / "Dockerfile").read_text(encoding="utf-8"),
            re.MULTILINE,
        )
        if python_image is None:
            self.fail("Dockerfile must pin its Python image to the local Python patch version.")
        self.assertEqual(python_image.group(1), version)
        self.assertEqual(project["project"]["requires-python"], ">=3.14,<3.15")
        self.assertTrue(project["project"]["dependencies"][0].startswith("django==5.2."))
        self.assertTrue(
            project["dependency-groups"]["dev"][0].startswith("django-stubs[compatible-mypy]==5.2.")
        )

    def test_dependabot_cannot_cross_the_lts_or_python_minor_lines(self) -> None:
        with (ROOT / ".github/dependabot.yml").open(encoding="utf-8") as config_file:
            config = yaml.load(config_file, Loader=yaml.BaseLoader)
        uv_update = next(item for item in config["updates"] if item["package-ecosystem"] == "uv")
        docker_update = next(
            item for item in config["updates"] if item["package-ecosystem"] == "docker"
        )
        lts_lines = {
            rule["dependency-name"]: set(rule["update-types"]) for rule in uv_update["ignore"]
        }
        blocked = {"version-update:semver-major", "version-update:semver-minor"}
        self.assertEqual(lts_lines["django"], blocked)
        self.assertEqual(lts_lines["django-stubs"], blocked)
        python_rule = next(
            rule for rule in docker_update["ignore"] if rule["dependency-name"] == "python"
        )
        self.assertEqual(set(python_rule["update-types"]), blocked)

    def test_pages_build_and_deploy_permissions_are_separate(self) -> None:
        with (ROOT / ".github/workflows/docs.yml").open(encoding="utf-8") as workflow_file:
            workflow = yaml.load(workflow_file, Loader=yaml.BaseLoader)
        self.assertEqual(workflow["on"]["push"]["branches"], ["main"])
        build = workflow["jobs"]["build"]
        deploy = workflow["jobs"]["deploy"]
        self.assertEqual(build["permissions"], {"contents": "read"})
        self.assertEqual(deploy["needs"], "build")
        self.assertEqual(deploy["permissions"]["pages"], "write")
        self.assertEqual(deploy["permissions"]["id-token"], "write")
        self.assertEqual(build["steps"][-1]["with"]["path"], "site")


if __name__ == "__main__":
    unittest.main()
