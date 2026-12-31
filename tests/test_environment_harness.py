"""Exercise disposable volume safeguards without a Docker daemon."""

import json
import subprocess
import unittest
from contextlib import nullcontext
from unittest.mock import Mock, call, patch

from tools.test_environments import (
    DIVERGE_UPGRADE,
    HOST_INPUTS,
    OWNER_LABEL,
    PERSISTENCE,
    SEED_PERSISTENCE,
    SEED_UPGRADE,
    SYNTHETIC_DEV_REVISION,
    VERIFY_UPGRADE,
    CheckError,
    Project,
    check_projects,
    upgrade_target,
)

CUSTOM_PREFIXES = {"CLUB_PROJECT_PREFIX": "stage", "CLUB_DB_PREFIX": "data"}


class EnvironmentHarnessTests(unittest.TestCase):
    def test_local_and_ci_use_fixed_club_names(self) -> None:
        for variant in ("local", "ci"):
            with self.subTest(variant=variant):
                project = Project(variant, CUSTOM_PREFIXES)
                self.assertEqual(project.database, f"club_{variant}")
                self.assertTrue(project.name.startswith(f"club-check-{variant}-"))

    def test_only_dev_checks_renamed_branding_after_each_host_recreation(self) -> None:
        shell = ("exec", "-T", "web", "python", "manage.py", "shell", "-c")
        wait = ("up", "--wait", "--wait-timeout", "120")
        png_base64 = b"iVBORw0KGgo="

        def persistence(host: str, database: str) -> object:
            return call.run(*shell, PERSISTENCE.format(host=host, database=database))

        for variant in ("dev", "prod"):
            project = Project(variant, {})
            key = HOST_INPUTS[variant]
            original = project.env[key]
            changed = f"changed-{original}"
            commands = Mock()
            with (
                self.subTest(variant=variant),
                patch.object(project, "run", commands.run),
                patch.object(project, "validate", commands.validate),
            ):
                commands.run.return_value = subprocess.CompletedProcess([], 0, png_base64 + b"\n")
                project.check_persistence()
                calls = commands.mock_calls.copy()

                self.assertEqual(calls.pop(0), call.run(*shell, SEED_PERSISTENCE))
                self.assertEqual(calls.pop(0), persistence(original, project.database))
                if variant == "dev":
                    *command, seed = calls.pop(0).args
                    self.assertEqual(command, [*shell[:-1], "--verbosity", "0", "-c"])
                    self.assertIn("'/club/profile/'", seed)
                    self.assertIn("client.get(", seed)
                    self.assertIn("client.post(", seed)
                    self.assertIn(f"secure=True, HTTP_HOST={original!r}", seed)
                    self.assertNotIn("set_logo(", seed)
                    self.assertNotIn("profile.save(", seed)
                    compile(seed, "<GC04 seed>", "exec")
                for host in (changed, original):
                    self.assertEqual(
                        [calls.pop(0) for _ in range(4)],
                        [
                            call.run("down"),
                            call.validate(),
                            call.run(*wait),
                            persistence(host, project.database),
                        ],
                    )
                    if variant == "dev":
                        verify = calls.pop(0).args[-1]
                        self.assertIn(repr(host), verify)
                        self.assertIn(repr(png_base64), verify)
                        compile(verify, "<GC04 verify>", "exec")
                if variant == "dev":
                    cleanup = calls.pop(0).args[-1]
                    self.assertIn("GC04-1", cleanup)
                    compile(cleanup, "<GC04 cleanup>", "exec")
                self.assertEqual(calls, [])
                self.assertEqual(project.env[key], original)

    def test_environment_checks_upgrade_custom_prefixes_to_defaults(self) -> None:
        for config_only in (True, False):
            with (
                self.subTest(config_only=config_only),
                patch.object(Project, "validate"),
                patch.object(Project, "validate_remote_identity", autospec=True) as identity,
                patch.object(
                    Project,
                    "run",
                    return_value=subprocess.CompletedProcess(
                        [], 1, b"", b"DEV_REVISION is required for DEV builds"
                    ),
                ),
                patch.object(Project, "reject_bad_secret"),
                patch.object(Project, "probe", side_effect=lambda: nullcontext()),
                patch.object(Project, "check_boundary", autospec=True) as boundary,
                patch.object(Project, "rehearse_upgrade", autospec=True) as rehearse,
                patch("builtins.print"),
            ):
                check_projects({}, config_only)
            self.assertCountEqual(
                [
                    (
                        project.variant,
                        {key: project.env[key] for key in CUSTOM_PREFIXES if key in project.env},
                    )
                    for (project,), _ in identity.call_args_list
                ],
                [
                    (variant, prefixes)
                    for variant in ("dev", "prod")
                    for prefixes in (CUSTOM_PREFIXES, {})
                ],
            )
            self.assertEqual(rehearse.call_count, 0 if config_only else 2)
            for invocation, variant in zip(
                rehearse.call_args_list, ("dev", "prod"), strict=not config_only
            ):
                (source, target), _ = invocation
                self.assertEqual((source.variant, target.variant), (variant, variant))
                self.assertEqual(
                    (source.database, target.database), (f"data_{variant}", f"club_{variant}")
                )
                for key, value in CUSTOM_PREFIXES.items():
                    self.assertEqual(source.env[key], value)
                    self.assertNotIn(key, target.env)
                self.assertNotEqual(source.name, target.name)
                for key in ("database", "files", "socket"):
                    self.assertNotEqual(source.volume_name(key), target.volume_name(key))
            self.assertEqual(boundary.call_count, 0 if config_only else 2)
            if not config_only:
                ci, dev = boundary.call_args_list[0].args
                self.assertEqual((ci.variant, dev.variant), ("ci", "dev"))
                self.assertIs(dev, rehearse.call_args_list[0].args[0])
                self.assertEqual(boundary.call_args_list[1], call(dev, ci))

    def test_remote_identity_checks_resolved_config_without_project_override(self) -> None:
        for variant in ("dev", "prod"):
            for overrides in ({}, CUSTOM_PREFIXES):
                env = {
                    "COMPOSE_PROJECT_NAME": "ignored",
                    "DEV_REVISION": SYNTHETIC_DEV_REVISION,
                    **overrides,
                }
                project = Project(variant, env)
                prefixes = dict.fromkeys(CUSTOM_PREFIXES, "club") | overrides
                name = f"{prefixes['CLUB_PROJECT_PREFIX']}-{variant}"
                volumes = {
                    key: {"name": f"{name}_{key}", "external": key != "socket"}
                    for key in ("database", "files", "socket")
                }
                model = {
                    "name": name,
                    "services": {
                        "web": {
                            "environment": {
                                "CLUB_PROJECT": name,
                                **prefixes,
                            }
                        },
                        "db": {
                            "environment": {
                                "POSTGRES_DB": f"{prefixes['CLUB_DB_PREFIX']}_{variant}"
                            }
                        },
                    },
                    "volumes": volumes,
                }
                with (
                    self.subTest(variant=variant, overrides=overrides),
                    patch("tools.test_environments.subprocess.run") as run,
                ):
                    run.return_value = subprocess.CompletedProcess(
                        [], 0, json.dumps(model).encode()
                    )
                    project.validate_remote_identity()
                    run.assert_called_once()
                    self.assertEqual(
                        run.call_args.args[0],
                        [
                            "docker",
                            "compose",
                            "--env-file",
                            "/dev/null",
                            "-f",
                            "compose.yaml",
                            "-f",
                            f"compose.{variant}.yaml",
                            "config",
                            "--format",
                            "json",
                        ],
                    )
                    resolved_env = run.call_args.kwargs["env"]
                    self.assertNotIn("COMPOSE_PROJECT_NAME", resolved_env)
                    for key in CUSTOM_PREFIXES:
                        self.assertEqual(resolved_env.get(key), overrides.get(key))
                    self.assertIn("-p", project.command)
                    with patch.dict(model, name="unexpected"):
                        run.return_value = subprocess.CompletedProcess(
                            [], 0, json.dumps(model).encode()
                        )
                        with self.assertRaisesRegex(CheckError, "expected resolved project name"):
                            project.validate_remote_identity()
                    for volume in volumes.values():
                        with patch.dict(volume, name="unexpected"):
                            run.return_value = subprocess.CompletedProcess(
                                [], 0, json.dumps(model).encode()
                            )
                            with self.assertRaisesRegex(CheckError, "unscoped volume name"):
                                project.validate_remote_identity()

    def test_rehearsal_quiesces_streams_migrates_and_returns_to_retained_source(self) -> None:
        source = Project("dev", CUSTOM_PREFIXES)
        target = Project(
            "dev",
            {
                "CLUB_PROJECT_PREFIX": "next",
                "CLUB_DB_PREFIX": "restore",
                "CLUB_DEV_HOST": "next.example.invalid",
            },
        )
        source.external_attempts.update(("database", "files"))
        commands = Mock()
        dump, files = b"PGDMP\x00synthetic", b"archive\x00synthetic"

        def result(
            *args: str, input_data: bytes | None = None
        ) -> subprocess.CompletedProcess[bytes]:
            if args[:2] == ("cp", "web:/app/files/."):
                output = files
            elif "pg_dump" in args:
                output = dump
            else:
                output = b"t\n" if "psql" in args else b""
            return subprocess.CompletedProcess(args, 0, output)

        with (
            patch.object(source, "volume_labels", return_value={OWNER_LABEL: source.volume_owner}),
            patch.object(source, "run", commands.source),
            patch.object(target, "run", commands.target),
            patch.object(target, "validate"),
            patch.object(target, "cleanup_on_exit", return_value=nullcontext()),
            patch.object(target, "prepare_remote_volumes") as prepare,
        ):
            commands.source.side_effect = commands.target.side_effect = result
            source.rehearse_upgrade(target)
        prepare.assert_called_once_with()

        admin = ("exec", "-T", "--user", "postgres", "db")
        wait = ("up", "--wait", "--wait-timeout", "120")
        shell = ("exec", "-T", "web", "python", "manage.py", "shell", "-c")
        original, upgraded = source.env["CLUB_DEV_HOST"], target.env["CLUB_DEV_HOST"]
        baseline = VERIFY_UPGRADE.format(database="data_dev", host=original, rejected=upgraded)
        restored = VERIFY_UPGRADE.format(database="restore_dev", host=upgraded, rejected=original)
        for script in (SEED_UPGRADE, baseline, restored, DIVERGE_UPGRADE):
            compile(script, "<rehearsal shell>", "exec")
        self.assertEqual(
            commands.mock_calls[:7],
            [
                call.source(*shell, SEED_UPGRADE),
                call.source(*shell, baseline),
                call.source("stop", "web"),
                call.source(
                    *admin, "pg_dump", "-U", "postgres", "-d", "data_dev", "--format=custom"
                ),
                call.source("cp", "web:/app/files/.", "-"),
                call.source("stop"),
                call.target(*wait, "--build", "db"),
            ],
        )
        self.assertEqual(
            commands.mock_calls[7].args[:10],
            (*admin, "psql", "-U", "postgres", "-d", "restore_dev"),
        )
        self.assertEqual(
            commands.mock_calls[8].args[:6], ("run", "--build", "--rm", "-T", "web", "python")
        )
        self.assertEqual(
            commands.mock_calls[9:],
            [
                call.target(
                    *admin,
                    "pg_restore",
                    "-U",
                    "postgres",
                    "-d",
                    "restore_dev",
                    "--no-owner",
                    "--no-acl",
                    "--role",
                    "restore_dev",
                    "--single-transaction",
                    input_data=dump,
                ),
                call.target("create", "web"),
                call.target("cp", "--archive", "-", "web:/app/files", input_data=files),
                call.target(
                    "run", "--rm", "-T", "web", "python", "manage.py", "migrate", "--noinput"
                ),
                call.target(*wait),
                call.target(*shell, restored),
                call.target(*shell, DIVERGE_UPGRADE),
                call.target("stop"),
                call.source(*wait),
                call.source(*shell, baseline),
            ],
        )

    def test_rehearsal_rolls_back_after_target_failure(self) -> None:
        for stage, secondary_failures in (
            ("pg_restore", False),
            ("migrate", True),
            ("validation", False),
            ("write", False),
        ):
            with self.subTest(stage=stage):
                self.assert_rehearsal_failure_rolls_back(stage, secondary_failures)

    def test_rehearsal_does_not_restart_source_if_target_stop_fails(self) -> None:
        for stage in ("stop", "write"):
            with self.subTest(stage=stage):
                self.assert_rehearsal_failure_rolls_back(stage, True, stop_fails=True)

    def assert_rehearsal_failure_rolls_back(
        self, stage: str, secondary_failures: bool, *, stop_fails: bool = False
    ) -> None:
        source = Project("dev", CUSTOM_PREFIXES)
        target = upgrade_target(source)
        source.external_attempts.update(("database", "files"))
        commands = Mock()
        failure = CheckError(f"target {stage} failed")
        baseline = VERIFY_UPGRADE.format(
            database=source.database,
            host=source.env["CLUB_DEV_HOST"],
            rejected=target.env["CLUB_DEV_HOST"],
        )
        restored = VERIFY_UPGRADE.format(
            database=target.database,
            host=target.env["CLUB_DEV_HOST"],
            rejected=source.env["CLUB_DEV_HOST"],
        )
        failing_arg = {"validation": restored, "write": DIVERGE_UPGRADE}.get(stage, stage)

        def source_result(*args: str) -> subprocess.CompletedProcess[bytes]:
            if secondary_failures and args[-1] == baseline and commands.source.call_count > 2:
                raise CheckError("source verification failed")
            output = b"PGDMP synthetic" if "pg_dump" in args else b"archive"
            return subprocess.CompletedProcess(args, 0, output)

        def target_result(
            *args: str, input_data: bytes | None = None
        ) -> subprocess.CompletedProcess[bytes]:
            if failing_arg in args:
                raise failure
            if stop_fails and args == ("stop",):
                raise CheckError("target stop also failed")
            if secondary_failures and args[0] == "down":
                raise CheckError("target teardown failed")
            return subprocess.CompletedProcess(args, 0, b"t\n" if "psql" in args else b"")

        commands.source.side_effect = source_result
        commands.target.side_effect = target_result
        with (
            patch.object(source, "volume_labels", return_value={OWNER_LABEL: source.volume_owner}),
            patch.object(source, "run", commands.source),
            patch.object(target, "run", commands.target),
            patch.object(target, "validate"),
            patch.object(target, "docker", return_value=b""),
            patch.object(target, "prepare_remote_volumes"),
            patch.object(target, "cleanup_volumes", commands.cleanup),
            patch("sys.stderr"),
            self.assertRaises(CheckError) as raised,
        ):
            source.rehearse_upgrade(target)

        self.assertIs(raised.exception, failure)
        rollback = [call.target("stop")]
        if stop_fails:
            self.assertNotIn(
                call.source("up", "--wait", "--wait-timeout", "120"), commands.mock_calls
            )
        else:
            rollback += [
                call.source("up", "--wait", "--wait-timeout", "120"),
                call.source("exec", "-T", "web", "python", "manage.py", "shell", "-c", baseline),
            ]
        rollback += [call.target("down", "--rmi", "local"), call.cleanup()]
        self.assertEqual(commands.mock_calls[-len(rollback) :], rollback)

    def test_rehearsal_requires_distinct_database_names(self) -> None:
        source = Project("dev", {})
        with (
            patch.object(source, "volume_labels") as labels,
            self.assertRaisesRegex(CheckError, "rehearsal databases must be separate"),
        ):
            source.rehearse_upgrade(upgrade_target(source))
        labels.assert_not_called()

    def test_rehearsal_refuses_an_unowned_source(self) -> None:
        source = Project("prod", CUSTOM_PREFIXES)
        source.external_attempts.update(("database", "files"))
        with (
            patch.object(source, "volume_labels", return_value={OWNER_LABEL: "not ours"}),
            patch.object(source, "run") as compose,
            self.assertRaisesRegex(CheckError, "source rehearsal volume is not owned"),
        ):
            source.rehearse_upgrade(upgrade_target(source))
        compose.assert_not_called()

    def test_binary_stdin_never_allows_uncaptured_output(self) -> None:
        project = Project("dev", {})
        with (
            patch("tools.test_environments.subprocess.run") as run,
            self.assertRaisesRegex(CheckError, "requires captured output"),
        ):
            project.run("cp", "-", "web:/app/files", input_data=b"synthetic", report=True)
        run.assert_not_called()

    def test_binary_restore_errors_do_not_report_output(self) -> None:
        project = Project("dev", {})
        payload = b"synthetic\x00archive"
        args = ("cp", "--archive", "-", "web:/app/files")
        failed = subprocess.CompletedProcess([], 1, payload, payload)
        with (
            patch("tools.test_environments.subprocess.run", return_value=failed) as run,
            self.assertRaisesRegex(CheckError, r"^dev: cp failed \(1\)$"),
        ):
            project.run(*args, input_data=payload)
        self.assertEqual(run.call_args.args[0], [*project.command, *args])
        self.assertEqual(run.call_args.kwargs["input"], payload)
        self.assertTrue(run.call_args.kwargs["capture_output"])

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

    def test_upgrade_targets_check_missing_database_before_provisioning(self) -> None:
        for variant in ("dev", "prod"):
            target = upgrade_target(Project(variant, CUSTOM_PREFIXES))
            name = target.volume_name("database")
            error = f'external volume "{name}" not found'.encode()
            commands = Mock()
            commands.compose.return_value = subprocess.CompletedProcess([], 1, b"", error)
            commands.volumes.return_value = {target.volume_name("files")}
            with (
                self.subTest(variant=variant),
                patch.object(target, "create_external_volume", commands.create),
                patch.object(target, "run", commands.compose),
                patch.object(target, "volume_names", commands.volumes),
            ):
                target.prepare_remote_volumes()
                self.assertEqual(
                    commands.mock_calls,
                    [
                        call.create("files"),
                        call.compose("up", "--no-start", check=False),
                        call.volumes(),
                        call.create("database"),
                    ],
                )
                commands.reset_mock()
                commands.volumes.return_value.add(name)
                with self.assertRaisesRegex(CheckError, "created a missing external volume"):
                    target.prepare_remote_volumes()
                commands.create.assert_called_once_with("files")
