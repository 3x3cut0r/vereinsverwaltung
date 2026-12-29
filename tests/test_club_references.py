import os
import re
import subprocess
import tempfile
import unittest
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

SOURCE_TREES = {"config", "docker", "sandbox", "tools", ".github"}
ROOT_SOURCE_FILES = {
    ".dockerignore",
    ".pre-commit-config.yaml",
    "Dockerfile",
    "Makefile",
    "manage.py",
    "pyproject.toml",
    "requirements-dev.txt",
    "requirements-docs.txt",
    "zensical.toml",
}
SOURCE_SUFFIXES = {
    ".conf",
    ".css",
    ".html",
    ".ini",
    ".j2",
    ".js",
    ".json",
    ".mk",
    ".py",
    ".sh",
    ".sql",
    ".toml",
    ".yaml",
    ".yml",
}
PRIVATE_NAME_PARTS = {"env", "envrc", "secret", "secrets", "credential", "credentials"}
PRIVATE_TOOL_NAMES = {"id_dsa", "id_ecdsa", "id_ecdsa_sk", "id_ed25519", "id_ed25519_sk", "id_rsa"}
COMPOSE_FILE = re.compile(r"(?:docker-)?compose(?:[.-].+)?\.ya?ml", re.IGNORECASE)
PROFILE_TREE = Path("config/club/profiles")
DEMO_PACKAGE = Path("sandbox/demo_package.py")


def git_environment() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    return env


def source_paths(root: Path) -> Iterator[Path]:
    tracked = subprocess.run(
        ["git", "ls-files", "-z"], cwd=root, check=True, capture_output=True, env=git_environment()
    ).stdout
    for name in sorted({os.fsdecode(name) for name in tracked.split(b"\0") if name}):
        relative = Path(name)
        if relative == DEMO_PACKAGE or relative.is_relative_to(PROFILE_TREE):
            continue
        if any(
            PRIVATE_NAME_PARTS.intersection(re.split(r"[._-]+", part.casefold()))
            for part in relative.parts
        ):
            continue
        if len(relative.parts) == 1:
            if name not in ROOT_SOURCE_FILES and not COMPOSE_FILE.fullmatch(name):
                continue
        else:
            tree, *parts = relative.parts
            if tree not in SOURCE_TREES or any(part.startswith(".") for part in parts):
                continue
            suffix = relative.suffix.casefold()
            extensionless_tool = (
                tree == "tools"
                and not suffix
                and relative.name.casefold() not in PRIVATE_TOOL_NAMES
            )
            if suffix not in SOURCE_SUFFIXES and not extensionless_tool:
                continue
        if any((root / part).is_symlink() for part in (*reversed(relative.parents), relative)):
            continue
        path = root / relative
        if path.is_file():
            yield path


def has_club_reference(text: str) -> bool:
    # The club name is distinctive; TSV alone also denotes a format or a legacy prefix.
    return "aschach" in text.casefold()


def find_club_references(root: Path) -> list[str]:
    findings = []
    for path in source_paths(root):
        try:
            text = path.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            continue
        if "\0" in text:
            continue
        relative = path.relative_to(root).as_posix()
        if has_club_reference(relative):
            findings.append(f"{relative} (path)")
        findings.extend(
            f"{relative}:{number}"
            for number, line in enumerate(text.splitlines(), start=1)
            if has_club_reference(line)
        )
    return findings


class ClubReferenceScannerTests(unittest.TestCase):
    def setUp(self) -> None:
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.git("init", "--quiet")

    def git(self, *args: str) -> None:
        subprocess.run(
            ["git", *args], cwd=self.root, check=True, capture_output=True, env=git_environment()
        )

    def test_isolates_fixture_index(self) -> None:
        other_index = self.root / "other-index"
        with patch.dict(os.environ, GIT_INDEX_FILE=str(other_index)):
            self.write("config/settings.py", "Aschach")
            self.git("add", "config/settings.py")
            self.assertFalse(other_index.exists())
            self.assertEqual(find_club_references(self.root), ["config/settings.py:1"])

    def write(self, relative: str, content: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def test_detects_mixed_case_references_without_source_text(self) -> None:
        cases = {
            "config/templates/base.html": "TSV AsChAcH 1946 e. V.",
            "config/settings.py": 'HOST = "https://portal.tSv-AsChAcH.example"',
            "config/club/apps.py": "class TsvAschachConfig: ...",
            "sandbox/management/commands/load.py": 'SLUG = "tsv_aschach"',
            "tools/deploy.sh": "ASCHACH_HOME=/opt/club",
            "docker/local/init.sql": "CREATE DATABASE aschach_app;",
            "Makefile": "start: aschach-start",
            "Dockerfile": "LABEL org.example.club=Aschach",
            "compose.preview.yml": "name: preview-aschach",
            ".github/workflows/ci.yml": "name: Aschach CI",
            ".pre-commit-config.yaml": "id: check-aschach",
            "pyproject.toml": 'name = "aschach-app"',
        }
        for path, content in cases.items():
            self.write(path, f"\n{content}\n")
        self.git("add", "--", ".")

        self.assertEqual(find_club_references(self.root), [f"{path}:2" for path in sorted(cases)])

    def test_detects_references_in_source_paths(self) -> None:
        self.write("config/templates/TsV-AsChAcH.html", "Generic template")
        self.write("tools/AschachDeploy/run.sh", "exit 0")
        self.git("add", "--", ".")

        self.assertEqual(
            find_club_references(self.root),
            ["config/templates/TsV-AsChAcH.html (path)", "tools/AschachDeploy/run.sh (path)"],
        )

    def test_reads_tracked_extensionless_tools_but_not_untracked_files(self) -> None:
        script = self.write("tools/deploy preview", "#!/bin/sh\nAschach\n")
        self.git("add", "-f", "--", "tools/deploy preview")
        self.write("tools/local-preview", "#!/bin/sh\nAschach\n")
        self.write("config/local_settings.py", "Aschach")

        read_bytes = Path.read_bytes
        with patch.object(Path, "read_bytes", autospec=True, side_effect=read_bytes) as read:
            findings = find_club_references(self.root)
        self.assertEqual(findings, ["tools/deploy preview:2"])
        read.assert_called_once_with(script)

    def test_allows_formats_compatibility_and_only_dedicated_exceptions(self) -> None:
        self.write(
            "config/exports.py", 'TSV_MIME = "text/tab-separated-values"\nFILE = "export.tsv"'
        )
        self.write(
            "tools/compat.sh", 'CLUB_DB_PREFIX=tsv\nCLUB_PROJECT_PREFIX=tsv\nname="tsv-local"'
        )
        for path in (
            "config/club/profiles/tsv_aschach.py",
            "sandbox/demo_package.py",
            "examples/aschach.yaml",
            "docs/history/aschach.md",
            "tests/test_aschach.py",
            "app_tests/test_aschach.py",
        ):
            self.write(path, "TSV Aschach")
        self.write("sandbox/management/demo_package.py", "TSV Aschach")
        self.write("sandbox/demo_package_extra.py", "TSV Aschach")
        self.write("config/club/profiles_extra/default.py", "TSV Aschach")
        self.write("tools/defaults.sh", "CLUB_PROJECT_PREFIX=tsv-aschach")
        self.git("add", "--", ".")

        self.assertEqual(
            find_club_references(self.root),
            [
                "config/club/profiles_extra/default.py:1",
                "sandbox/demo_package_extra.py:1",
                "sandbox/management/demo_package.py:1",
                "tools/defaults.sh:1",
            ],
        )

    def test_does_not_open_secrets_symlinks_or_non_source_paths(self) -> None:
        source = self.write("config/settings.py", "Aschach")
        for path in (
            ".env",
            "config/.env",
            "config/.env.production.py",
            "config/settings.env.json",
            "config/secrets/values.yaml",
            "tools/service-credentials.json",
            "tools/id_ed25519",
            "docker/private.pem",
            "sandbox/aschach.png",
            "config/templates/aschach.tsv",
        ):
            self.write(path, "Aschach")
        outside = self.write("outside/target.py", "Aschach")
        (self.root / "config/link.py").symlink_to(outside)
        (self.root / "compose.local.yml").symlink_to(outside)
        replaced = self.write("config/linked/target.py", "Aschach")
        self.git("add", "-f", "--", ".")
        replaced.unlink()
        replaced.parent.rmdir()
        replaced.parent.symlink_to(outside.parent, target_is_directory=True)

        read_bytes = Path.read_bytes
        with patch.object(Path, "read_bytes", autospec=True, side_effect=read_bytes) as read:
            self.assertEqual(find_club_references(self.root), ["config/settings.py:1"])
        read.assert_called_once_with(source)

    def test_skips_binary_payloads_with_source_suffixes(self) -> None:
        self.write("config/invalid.py", "").write_bytes(b"Aschach\xff")
        self.write("config/binary.py", "Aschach\x00")
        self.write("config/text.py", "Aschach")
        self.git("add", "--", ".")

        self.assertEqual(find_club_references(self.root), ["config/text.py:1"])


class RepositoryClubReferenceTests(unittest.TestCase):
    def test_core_has_no_reference_club_names(self) -> None:
        root = Path(__file__).resolve().parents[1]
        findings = find_club_references(root)
        self.assertFalse(findings, "Unexpected reference-club names:\n" + "\n".join(findings))
