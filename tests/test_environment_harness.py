"""Exercise disposable volume safeguards without a Docker daemon."""

import subprocess
import unittest
from unittest.mock import call, patch

from tools.test_environments import OWNER_LABEL, CheckError, Project


class EnvironmentHarnessTests(unittest.TestCase):
    def test_only_remote_database_and_files_are_external(self) -> None:
        for variant in ("local", "ci", "dev", "prod"):
            with self.subTest(variant=variant):
                project = Project(variant, {})
                volumes: dict[str, dict[str, object]] = {
                    key: {"name": f"{project.name}_{key}"}
                    for key in ("database", "files", "socket")
                }
                if variant in ("dev", "prod"):
                    volumes["database"]["external"] = volumes["files"]["external"] = True
                project.verify_volumes(volumes)
                volumes["socket"]["external"] = True
                with self.assertRaisesRegex(CheckError, "external flag: socket"):
                    project.verify_volumes(volumes)

    def test_existing_volume_blocks_probe_without_cleanup(self) -> None:
        project = Project("dev", {})
        name = f"{project.name}_database"
        with (
            patch.object(project, "docker", return_value=f"{name}\n".encode()),
            patch.object(project, "run") as compose,
            self.assertRaisesRegex(CheckError, "collision"),
            project.cleanup_on_exit(),
        ):
            self.fail("probe must not start with a pre-existing volume")
        compose.assert_not_called()

    def test_cleanup_refuses_volume_with_wrong_owner(self) -> None:
        project = Project("prod", {})
        name = f"{project.name}_files"
        with (
            patch.object(project, "docker") as docker,
            patch.object(project, "volume_labels", return_value={"disposable": "not ours"}),
            self.assertRaisesRegex(CheckError, "ownership"),
        ):
            project.remove_volume(name, {"disposable": "ours"})
        docker.assert_not_called()

    def test_cleanup_removes_only_attempted_external_and_owned_managed_volumes(self) -> None:
        project = Project("dev", {})
        database, files, socket = (
            f"{project.name}_{key}" for key in ("database", "files", "socket")
        )
        project.external_attempts.add("files")
        with (
            patch.object(project, "volume_names", return_value={database, files, socket, "other"}),
            patch.object(project, "remove_volume") as remove,
        ):
            project.cleanup_volumes()
        self.assertEqual(
            remove.call_args_list,
            [
                call(files, {OWNER_LABEL: project.volume_owner}),
                call(
                    socket,
                    {
                        "com.docker.compose.project": project.name,
                        "com.docker.compose.volume": "socket",
                    },
                ),
            ],
        )

    def test_missing_volume_requires_specific_compose_error(self) -> None:
        project = Project("dev", {})
        for error in (b"image build failed", b'external volume "other" not found'):
            with (
                self.subTest(error=error),
                patch.object(
                    project, "run", return_value=subprocess.CompletedProcess([], 1, b"", error)
                ),
                self.assertRaisesRegex(CheckError, "missing external volume"),
            ):
                project.reject_missing_volume("database")
