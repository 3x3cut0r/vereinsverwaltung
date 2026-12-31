import os
import re
import subprocess
import tempfile
import unittest
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

from config.club.profiles.reference import CLUB_IDENTIFIER, RESOURCE_PREFIX

SOURCE_TREES = {"config", "docker", "sandbox", "tools", ".github"}
ROOT_SOURCE_FILES = {
    "AGENTS.md",
    "PROMPT.md",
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
COMMAND_TREE = Path(".opencode/commands")

LEGACY_NAME = "Brookfield"
LEGACY_DASHED_ID = "bfc-preview"
LEGACY_UNDERSCORE_ID = "bfc_preview"


def reference_pattern(identifier: str, prefix: str) -> re.Pattern[str]:
    token = re.escape(prefix)
    return re.compile(
        rf"{re.escape(identifier)}|(?<![a-z0-9]){token}(?:-|_(?!mime\b))"
        r"|(?:\b(?:club_)?(?:project|db)_prefix\s*[:=]"
        r"|\bos\.environ\.get\(\s*(?:name|['\"]club_(?:project|db)_prefix['\"])\s*,)"
        rf"\s*['\"]?{token}\b",
        re.IGNORECASE,
    )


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
        if relative.is_relative_to(PROFILE_TREE):
            continue
        if any(
            PRIVATE_NAME_PARTS.intersection(re.split(r"[._-]+", part.casefold()))
            for part in relative.parts
        ):
            continue
        if len(relative.parts) == 1:
            if name not in ROOT_SOURCE_FILES and not COMPOSE_FILE.fullmatch(name):
                continue
        elif relative.parent == COMMAND_TREE:
            if relative.suffix != ".md":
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


def find_club_references(root: Path, pattern: re.Pattern[str]) -> list[str]:
    findings = []
    for path in source_paths(root):
        try:
            text = path.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            continue
        if "\0" in text:
            continue
        relative = path.relative_to(root).as_posix()
        if pattern.search(relative):
            findings.append(f"{relative} (path)")
        findings.extend(
            f"{relative}:{number}"
            for number, line in enumerate(text.splitlines(), start=1)
            if pattern.search(line)
        )
    return findings


class ClubReferenceScannerTests(unittest.TestCase):
    def scan(self) -> list[str]:
        return find_club_references(self.root, reference_pattern(LEGACY_NAME, "bfc"))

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
            self.write("config/settings.py", LEGACY_NAME)
            self.git("add", "config/settings.py")
            self.assertFalse(other_index.exists())
            self.assertEqual(self.scan(), ["config/settings.py:1"])

    def test_scans_commands_and_generic_package_loader(self) -> None:
        paths = (
            ".opencode/commands/project-check.md",
            "AGENTS.md",
            "PROMPT.md",
            "sandbox/demo_package.py",
        )
        for path in paths:
            self.write(path, LEGACY_NAME)
        self.git("add", "-f", "--", ".")
        self.assertEqual(self.scan(), [f"{path}:1" for path in paths])

    def write(self, relative: str, content: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def test_detects_mixed_case_references_in_source_contents(self) -> None:
        mixed_name = "BroOkFieLd"
        lower_name = LEGACY_NAME.lower()
        cases = {
            "config/templates/base.html": f"BFC {mixed_name}",
            "config/settings.py": f'HOST = "https://portal.{mixed_name}.example"',
            "config/club/apps.py": f"class Legacy{LEGACY_NAME}Config: ...",
            "sandbox/management/commands/load.py": f'SLUG = "{lower_name}_preview"',
            "tools/deploy.sh": f"{LEGACY_NAME.upper()}_HOME=/opt/club",
            "docker/local/init.sql": f"CREATE DATABASE {lower_name}_app;",
            "Makefile": f"start: {lower_name}-start",
            "Dockerfile": f"LABEL org.example.club={LEGACY_NAME}",
            "compose.preview.yml": f"name: preview-{lower_name}",
            ".github/workflows/ci.yml": f"name: {LEGACY_NAME} CI",
            ".pre-commit-config.yaml": f"id: check-{lower_name}",
            "pyproject.toml": f'name = "{lower_name}-app"',
        }
        for path, content in cases.items():
            self.write(path, f"\n{content}\n")
        self.git("add", "--", ".")

        self.assertEqual(self.scan(), [f"{path}:2" for path in sorted(cases)])

    def test_detects_references_in_source_paths(self) -> None:
        template = f"config/templates/{LEGACY_NAME.upper()}.html"
        script = f"tools/{LEGACY_NAME}Deploy/run.sh"
        self.write(template, "Generic template")
        self.write(script, "exit 0")
        self.git("add", "--", ".")

        self.assertEqual(
            self.scan(),
            [f"{template} (path)", f"{script} (path)"],
        )

    def test_detects_technical_prefixes_without_club_name(self) -> None:
        cases = {
            "config/settings.py": f'DB_NAME = "{LEGACY_UNDERSCORE_ID}"',
            "tools/compat.sh": "CLUB_DB_PREFIX=bfc",
            "config/defaults.py": 'prefix = os.environ.get(name, "bfc")',
            "compose.dev.yml": 'CLUB_PROJECT_PREFIX: "BFC"',
            "docker/local/init.sql": f"CREATE DATABASE {LEGACY_UNDERSCORE_ID.upper()};",
            "compose.preview.yml": f"name: {LEGACY_DASHED_ID}",
            "tools/preview.sh": f'HOST="{LEGACY_DASHED_ID.upper()}.example"',
            "config/exports.py": 'BFC_MIME = "text/plain"; NAME = "BfC-"',
            "config/preview.py": 'BFC_MIME_PREVIEW = "text/plain"',
        }
        for path, content in cases.items():
            self.write(path, f"\n{content}\n")
        self.git("add", "--", ".")

        self.assertEqual(self.scan(), [f"{path}:2" for path in sorted(cases)])

    def test_detects_bare_identifier_only_for_prefix_environment_defaults(self) -> None:
        path = "config/settings.py"
        self.write(
            path,
            'os.environ.get(name, "bfc")\n'
            'os.environ.get("CLUB_PROJECT_PREFIX", "BFC")\n'
            "os.environ.get( 'CLUB_DB_PREFIX', 'bfc')\n"
            'os.environ.get("FORMAT", "bfc")\n',
        )
        self.git("add", "--", path)

        self.assertEqual(self.scan(), [f"{path}:{n}" for n in (1, 2, 3)])

    def test_detects_technical_prefixes_in_source_paths(self) -> None:
        cases = (
            f"config/templates/{LEGACY_DASHED_ID}.html",
            f"docker/{LEGACY_DASHED_ID.upper()}/init.sql",
            f"sandbox/{LEGACY_UNDERSCORE_ID}.py",
            f"tools/{LEGACY_UNDERSCORE_ID.upper()}/run.sh",
        )
        for path in cases:
            self.write(path, "Generic content")
        self.git("add", "--", ".")

        self.assertEqual(self.scan(), [f"{path} (path)" for path in cases])

    def test_reads_tracked_extensionless_tools_but_not_untracked_files(self) -> None:
        content = f"#!/bin/sh\n{LEGACY_NAME}\n"
        script = self.write("tools/deploy preview", content)
        self.git("add", "-f", "--", "tools/deploy preview")
        self.write("tools/local-preview", content)
        self.write("config/local_settings.py", LEGACY_NAME)

        read_bytes = Path.read_bytes
        with patch.object(Path, "read_bytes", autospec=True, side_effect=read_bytes) as read:
            findings = self.scan()
        self.assertEqual(findings, ["tools/deploy preview:2"])
        read.assert_called_once_with(script)

    def test_allows_formats_and_only_dedicated_exceptions(self) -> None:
        self.write(
            "config/exports.py",
            'BFC_MIME = "text/plain"\nFILE = "export.bfc"\nFORMAT = "BFC"',
        )
        self.write("tools/default-prefix.sh", "CLUB_DB_PREFIX=club\nCLUB_PROJECT_PREFIX=club")
        self.write("compose.preview.yml", "name: club-preview")
        self.write("config/settings.py", 'DB_NAME = "club_preview"')
        for path in (
            f"config/club/profiles/{LEGACY_UNDERSCORE_ID}.py",
            f"examples/{LEGACY_DASHED_ID}.yaml",
            f"docs/history/{LEGACY_DASHED_ID}.md",
            f"tests/test_{LEGACY_NAME.lower()}.py",
            f"app_tests/test_{LEGACY_NAME.lower()}.py",
        ):
            self.write(path, LEGACY_NAME)
        self.write("sandbox/management/demo_package.py", LEGACY_NAME)
        self.write("sandbox/demo_package_extra.py", LEGACY_NAME)
        self.write("config/club/profiles_extra/default.py", LEGACY_NAME)
        self.write("tools/defaults.sh", f"CLUB_PROJECT_PREFIX={LEGACY_DASHED_ID}")
        self.git("add", "--", ".")

        self.assertEqual(
            self.scan(),
            [
                "config/club/profiles_extra/default.py:1",
                "sandbox/demo_package_extra.py:1",
                "sandbox/management/demo_package.py:1",
                "tools/defaults.sh:1",
            ],
        )

    def test_does_not_open_secrets_symlinks_or_non_source_paths(self) -> None:
        source = self.write("config/settings.py", LEGACY_NAME)
        for path in (
            ".env",
            "config/.env",
            f"config/.env.{LEGACY_DASHED_ID.upper()}.py",
            "config/settings.env.json",
            "config/secrets/values.yaml",
            f"tools/{LEGACY_UNDERSCORE_ID}-credentials.json",
            "tools/id_ed25519",
            "docker/private.pem",
            f"sandbox/{LEGACY_NAME.lower()}.png",
            f"config/templates/{LEGACY_DASHED_ID}.csv",
        ):
            self.write(path, LEGACY_NAME)
        outside = self.write("outside/target.py", LEGACY_NAME)
        (self.root / "config/link.py").symlink_to(outside)
        (self.root / "compose.local.yml").symlink_to(outside)
        replaced = self.write("config/linked/target.py", LEGACY_NAME)
        self.git("add", "-f", "--", ".")
        replaced.unlink()
        replaced.parent.rmdir()
        replaced.parent.symlink_to(outside.parent, target_is_directory=True)

        read_bytes = Path.read_bytes
        with patch.object(Path, "read_bytes", autospec=True, side_effect=read_bytes) as read:
            self.assertEqual(self.scan(), ["config/settings.py:1"])
        read.assert_called_once_with(source)

    def test_skips_binary_payloads_with_source_suffixes(self) -> None:
        self.write("config/invalid.py", "").write_bytes(LEGACY_NAME.encode() + b"\xff")
        self.write("config/binary.py", f"{LEGACY_NAME}\x00")
        self.write("config/text.py", LEGACY_NAME)
        self.git("add", "--", ".")

        self.assertEqual(self.scan(), ["config/text.py:1"])


class RepositoryClubReferenceTests(unittest.TestCase):
    def test_core_has_no_reference_club_names(self) -> None:
        root = Path(__file__).resolve().parents[1]
        findings = find_club_references(root, reference_pattern(CLUB_IDENTIFIER, RESOURCE_PREFIX))
        self.assertFalse(findings, "Unexpected reference-club names:\n" + "\n".join(findings))
