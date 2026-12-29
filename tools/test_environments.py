#!/usr/bin/env python3
"""Check resolved Compose variants and run disposable non-local probes."""

import argparse
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from ipaddress import IPv4Address
from pathlib import Path
from types import FrameType
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
VARIANTS = ("local", "ci", "dev", "prod")
FILES = ("compose.yaml", *(f"compose.{variant}.yaml" for variant in VARIANTS))
SYNTHETIC_DEV_REVISION = "0123456789abcdef0123456789abcdef01234567"
REMOTE_VARIANTS = ("dev", "prod")
HOST_INPUTS = {variant: f"CLUB_{variant.upper()}_HOST" for variant in REMOTE_VARIANTS}
CLUB_INPUTS = {key: f"{variant}.club.example.invalid" for variant, key in HOST_INPUTS.items()}
REMOTE_PREFIX_DEFAULTS = {"CLUB_PROJECT_PREFIX": "club", "CLUB_DB_PREFIX": "club"}
LEGACY_PREFIXES = dict.fromkeys(REMOTE_PREFIX_DEFAULTS, "tsv")
VOLUME_KEYS = ("database", "files", "socket")
EXTERNAL_KEYS = VOLUME_KEYS[:2]
OWNER_LABEL = "org.vereinsverwaltung.environment-harness"
Model = dict[str, Any]


class CheckError(Exception):
    pass


def terminate(signum: int, frame: FrameType | None) -> None:
    raise SystemExit(128 + signum)


def require(condition: object, message: str) -> None:
    if not condition:
        raise CheckError(message)


def docker_env(client_dir: str) -> dict[str, str]:
    home = Path.home()
    host = os.environ.get("DOCKER_HOST")
    sockets: tuple[Path, ...] = (home / ".docker/run/docker.sock", Path("/var/run/docker.sock"))
    if host is not None:
        require(host.startswith("unix:///"), "DOCKER_HOST must be an absolute Unix socket")
        sockets = (Path(host.removeprefix("unix://")),)
    socket = next((path.resolve() for path in sockets if path.is_socket()), None)
    require(socket is not None, "No local Docker Unix socket found")
    path = os.environ.get("PATH") or os.defpath
    if sys.platform == "darwin":
        resources = Path("/Applications/Docker.app/Contents/Resources")
        path += f":/opt/homebrew/bin:/usr/local/bin:{resources}/bin"
        # Expose Desktop's CLI plugins, not the user's registry or proxy configuration.
        plugins = resources / "cli-plugins"
        if plugins.is_dir():
            (Path(client_dir) / "cli-plugins").symlink_to(plugins, target_is_directory=True)
    env = dict(PATH=path, HOME=str(home), DOCKER_HOST=f"unix://{socket}", LOCAL_PORT="0")
    env.update(CLUB_INPUTS, DOCKER_CONFIG=client_dir)
    for variant in VARIANTS[2:]:
        env.update({key: secrets.token_hex(32) for key in secret_inputs(variant).values()})
    return env


class Project:
    def __init__(self, variant: str, env: dict[str, str]) -> None:
        self.variant, self.env = variant, CLUB_INPUTS | env
        self.remote = variant in REMOTE_VARIANTS
        db_prefix = self.club_input("CLUB_DB_PREFIX") if self.remote else "tsv"
        self.database = f"{db_prefix}_{variant}"
        self.name = f"tsv-check-{variant}-{secrets.randbelow(10**24):024d}"
        self.volume_owner = secrets.token_hex(16)
        self.external_attempts: set[str] = set()
        self.compose = ["docker", "compose", "--env-file", "/dev/null"]
        self.compose_files = ["-f", "compose.yaml", "-f", f"compose.{variant}.yaml"]
        self.command = [*self.compose, "-p", self.name, *self.compose_files]

    def club_input(self, key: str) -> str:
        if key in self.env:
            return self.env[key]
        return REMOTE_PREFIX_DEFAULTS[key]

    def run(
        self, *args: str, check: bool = True, report: bool = False, input_data: bytes | None = None
    ) -> subprocess.CompletedProcess[bytes]:
        command = [*self.command, *args]
        self.verify(input_data is None or not report, "binary input requires captured output")
        result = subprocess.run(
            command, cwd=ROOT, env=self.env, capture_output=not report, input=input_data
        )
        self.verify(not check or result.returncode == 0, f"{args[0]} failed ({result.returncode})")
        return result

    def verify(self, condition: object, rule: str) -> None:
        require(condition, f"{self.variant}: {rule}")

    def config(self, *flags: str) -> Model:
        model: Model = json.loads(self.run("config", "--format", "json", *flags).stdout)
        return model

    def validate_remote_identity(self) -> None:
        self.verify(self.remote, "remote identity check requires DEV or PROD")
        # Only config may resolve the deployment name; runtime commands use the disposable name.
        env = {key: value for key, value in self.env.items() if key != "COMPOSE_PROJECT_NAME"}
        result = subprocess.run(
            [*self.compose, *self.compose_files, "config", "--format", "json"],
            cwd=ROOT,
            env=env,
            capture_output=True,
        )
        name = f"{self.club_input('CLUB_PROJECT_PREFIX')}-{self.variant}"
        self.verify(result.returncode == 0, f"config failed for {name} ({result.returncode})")
        model = json.loads(result.stdout)
        self.verify(model["name"] == name, f"expected resolved project name {name}")
        web = model["services"]["web"]["environment"]
        self.verify(web["TSV_PROJECT"] == name, "wrong resolved application project")
        for key in REMOTE_PREFIX_DEFAULTS:
            self.verify(web.get(key) == self.club_input(key), f"wrong resolved {key}")
        db = model["services"]["db"]["environment"]
        self.verify(db["POSTGRES_DB"] == self.database, "wrong resolved database")
        self.verify_volumes(model["volumes"], project_name=name)

    def verify_network(self, network: Model) -> None:
        self.verify(network.get("internal") is True, "web network not internal")
        self.verify(
            network.get("driver_opts")
            == {"com.docker.network.bridge.gateway_mode_ipv4": "isolated"},
            "private bridge must be isolated",
        )

    def verify_volumes(self, volumes: Model, *, project_name: str | None = None) -> None:
        self.verify(set(volumes) == set(VOLUME_KEYS), "wrong volumes")
        name = self.name if project_name is None else project_name
        for key, volume in volumes.items():
            self.verify(volume["name"] == f"{name}_{key}", "unscoped volume name")
            external = self.remote and key in EXTERNAL_KEYS
            self.verify(bool(volume.get("external")) == external, f"wrong external flag: {key}")
            self.verify(
                volume.get("driver", "local") == "local" and not volume.get("driver_opts"),
                "unsafe volume driver",
            )

    def validate(self) -> None:
        local = self.variant == "local"
        verify = self.verify
        preview = self.config("--no-env-resolution")
        for service in preview["services"].values():
            verify(not service.get("env_file"), "env_file forbidden")
        model = self.config()
        services, networks, volumes = (model[key] for key in ("services", "networks", "volumes"))
        verify(model["name"] == self.name, "unexpected project name")
        expected_services = {"db", "web", "preflight"}
        if local:
            expected_services.add("gateway")
        verify(set(services) == expected_services, "wrong services")
        db, web = services["db"], services["web"]
        guard = services["preflight"]
        verify(guard.get("network_mode") == "none" and not guard.get("volumes"), "unsafe guard")
        verify(guard["environment"] == web["environment"], "inconsistent preflight settings")
        verify(
            db["depends_on"]["preflight"]["condition"] == "service_completed_successfully",
            "database can start before preflight",
        )
        verify(web["environment"]["TSV_PROJECT"] == self.name, "wrong application project")
        verify(web["environment"]["TSV_ENVIRONMENT"] == self.variant, "wrong environment")
        verify(web["environment"][f"TSV_{self.variant.upper()}_STACK"] == "1", "missing marker")
        verify(db["environment"]["POSTGRES_DB"] == self.database, "wrong database")
        if self.remote:
            for key in (*CLUB_INPUTS, *REMOTE_PREFIX_DEFAULTS):
                verify(web["environment"].get(key) == self.club_input(key), f"wrong {key}")
        verify(db.get("network_mode") == "none", "db must have no network")
        attached = web.get("networks", {})
        verify(len(attached) == 1 and not web.get("network_mode"), "wrong web network attachment")
        self.verify_network(networks[next(iter(attached))])
        self.verify_volumes(volumes)
        for key, network in networks.items():
            verify(network["name"] == f"{self.name}_{key}", "unscoped network name")
            verify(not network.get("external"), "external network")
            verify(network.get("driver", "bridge") == "bridge", "unexpected network driver")
            isolated = {"com.docker.network.bridge.gateway_mode_ipv4": "isolated"}
            verify(network.get("driver_opts") in (None, {}, isolated), "unsafe driver opts")
        for name, service in services.items():
            ports = service.get("ports", [])
            loopback = len(ports) == 1 and ports[0].get("host_ip") in {"127.0.0.1", "::1"}
            closed = not ports and not service.get("expose")
            verify(loopback if name == "gateway" else closed, "wrong ports")
            if name in {"gateway", "web"}:
                verify(service.get("dns") == ["127.0.0.1"], "external DNS upstream")
            unsafe = "container_name volumes_from privileged devices use_api_socket provider"
            verify(not any(service.get(key) for key in unsafe.split()), "unsafe service override")
            for mount in service.get("volumes", []):
                named = mount["type"] == "volume" and mount.get("source") in volumes
                local_bind = (
                    local
                    and name == "web"
                    and mount["type"] == "bind"
                    and mount.get("read_only")
                    and Path(mount["source"]).resolve()
                    in {ROOT / d for d in ("app_tests", "config", "sandbox")}
                )
                verify(named or local_bind, "unexpected mount")
        db_mounts, web_mounts = (volume_mounts(service) for service in (db, web))
        verify(
            db_mounts == {"/var/lib/postgresql": "database", "/var/run/postgresql": "socket"},
            "wrong database volume mounts",
        )
        verify(
            web_mounts == {"/app/files": "files", "/var/run/postgresql": "socket"},
            "wrong web volume mounts",
        )
        dev = self.variant == "dev"
        guard_target = "dev" if dev else "runtime"
        web_target = "local" if local or self.variant == "ci" else guard_target
        verify(not db.get("build"), "unexpected database build")
        for name, target in (("preflight", guard_target), ("web", web_target)):
            service = services[name]
            build = service.get("build", {})
            allowed = {"context", "target", "dockerfile"}
            if dev:
                allowed.add("args")
                verify(
                    build.get("args") == {"DEV_REVISION": SYNTHETIC_DEV_REVISION},
                    f"wrong {name} build arguments",
                )
            verify(set(build) <= allowed, f"unexpected {name} build options")
            verify(not service.get("image"), f"unexpected {name} image override")
            verify(build.get("target") == target, f"wrong {name} build target")
            verify(Path(build["context"]).resolve() == ROOT, "non-repository build context")
            verify(build.get("dockerfile", "Dockerfile") == "Dockerfile", "unexpected Dockerfile")
            verify(
                "DEV_REVISION" not in service["environment"]
                and "DEV_REVISION" not in preview["services"][name]["environment"],
                f"{name} must not override DEV_REVISION at runtime",
            )
        safe_configs = {ROOT / "docker" / f for f in ("local/pg_hba.conf", "local/init.sql")}
        safe_configs.add(ROOT / "docker/init_runtime.sh")
        for config in model.get("configs", {}).values():
            external = config.get("external") or config.get("environment")
            verify(not external, "unsafe config source")
            if file := config.get("file"):
                verify(Path(file).resolve() in safe_configs, "unsafe config file")
        expected = secret_inputs(self.variant)
        declared = model.get("secrets", {})
        verify(set(declared) == set(expected), "wrong secret names")
        for name, key in expected.items():
            secret = declared[name]
            verify(not (secret.get("file") or secret.get("external")), "unsafe secret source")
            verify(secret.get("environment") == key, "secret must use synthetic input")
        verify(secret_sources(web) == set(expected), "wrong web secrets")
        verify(secret_sources(guard) == set(expected), "wrong preflight secrets")
        db_secrets = set(expected) - {f"{self.variant}_django_key"}
        verify(secret_sources(db) == db_secrets, "wrong db secrets")

    def docker(self, *args: str) -> bytes:
        result = subprocess.run(["docker", *args], cwd=ROOT, env=self.env, capture_output=True)
        self.verify(result.returncode == 0, f"docker {' '.join(args[:2])} failed")
        return result.stdout

    def volume_name(self, key: str) -> str:
        return f"{self.name}_{key}"

    def volume_names(self) -> set[str]:
        return set(self.docker("volume", "ls", "--quiet").decode().splitlines())

    def volume_labels(self, name: str) -> dict[str, str]:
        model = json.loads(self.docker("volume", "inspect", name))[0]
        return model.get("Labels") or {}

    def create_external_volume(self, key: str) -> None:
        self.verify(self.remote and key in EXTERNAL_KEYS, "not an external probe volume")
        name = self.volume_name(key)
        self.verify(name not in self.volume_names(), f"volume collision: {name}")
        # Docker may return an existing volume from create; confirm its per-run label.
        self.external_attempts.add(key)
        self.docker(
            "volume",
            "create",
            "--driver",
            "local",
            "--label",
            f"{OWNER_LABEL}={self.volume_owner}",
            name,
        )
        self.verify(
            self.volume_labels(name).get(OWNER_LABEL) == self.volume_owner,
            f"volume ownership mismatch: {name}",
        )

    def remove_volume(self, name: str, expected: dict[str, str]) -> None:
        labels = self.volume_labels(name)
        self.verify(expected.items() <= labels.items(), f"volume ownership mismatch: {name}")
        self.docker("volume", "rm", name)

    def cleanup_volumes(self) -> None:
        names = self.volume_names()
        failures = []
        for key in VOLUME_KEYS:
            name = self.volume_name(key)
            if name not in names:
                continue
            if self.remote and key in EXTERNAL_KEYS:
                if key not in self.external_attempts:
                    continue
                expected = {OWNER_LABEL: self.volume_owner}
            else:
                expected = {
                    "com.docker.compose.project": self.name,
                    "com.docker.compose.volume": key,
                }
            try:
                self.remove_volume(name, expected)
            except CheckError, OSError:
                failures.append(name)
        self.verify(not failures, f"could not safely remove volumes: {', '.join(failures)}")

    @contextmanager
    def cleanup_on_exit(self) -> Iterator[None]:
        self.verify(
            not self.volume_names().intersection(map(self.volume_name, VOLUME_KEYS)),
            "volume collision",
        )
        networks = self.docker("network", "ls", "--format", "{{.Name}}").decode().splitlines()
        self.verify(
            not any(name.startswith(f"{self.name}_") for name in networks), "network collision"
        )
        self.verify(not self.run("ps", "--all", "--quiet").stdout, "container collision")
        try:
            yield
        finally:
            primary = sys.exception()
            try:
                try:
                    self.run("down", "--rmi", "local")
                finally:
                    self.cleanup_volumes()
            except CheckError, OSError:
                if primary is None:
                    raise
                print(f"Cleanup also failed for {self.name}.", file=sys.stderr)

    def reject_missing_volume(self, key: str) -> None:
        name = self.volume_name(key)
        result = self.run("up", "--no-start", check=False)
        expected = f'external volume "{name}" not found'.encode()
        self.verify(
            result.returncode != 0 and expected in result.stderr,
            f"Compose did not refuse missing external volume {name}",
        )
        self.verify(name not in self.volume_names(), "Compose created a missing external volume")

    def prepare_remote_volumes(self) -> None:
        self.create_external_volume("files")
        self.reject_missing_volume("database")
        self.create_external_volume("database")

    def reject_bad_secret(self) -> None:
        self.verify(self.variant == "dev", "wrong negative test project")
        with self.cleanup_on_exit():
            for key in EXTERNAL_KEYS:
                self.create_external_volume(key)
            result = self.run("up", "--build", "--wait", "--wait-timeout", "60", "db", check=False)
            logs = self.run("logs", "preflight").stdout
            self.verify(
                result.returncode and b"Invalid django_key" in logs, "preflight not enforced"
            )
            self.verify(not self.run("logs", "db").stdout, "database started before validation")

    def check_application(self) -> None:
        self.verify(self.variant == "ci", "application checks require the CI project")
        python = ("exec", "-T", "web", "python")
        for args in (
            ("check",),
            ("makemigrations", "--check", "--dry-run"),
            ("migrate", "--check"),
        ):
            self.run(*python, "manage.py", *args, report=True)
        self.run(*python, "-m", "mypy", "manage.py", "config", "sandbox", "app_tests", report=True)
        self.run(
            *python, "-m", "pytest", "-q", "-o", "cache_dir=/tmp/pytest", "--tb=short", report=True
        )

    def check_persistence(self) -> None:
        shell = ("exec", "-T", "web", "python", "manage.py", "shell", "-c")
        key = HOST_INPUTS[self.variant]
        original = self.env[key]
        changed = f"changed-{original}"
        self.run(*shell, SEED_PERSISTENCE)
        logo_base64 = b""
        try:
            self.run(*shell, PERSISTENCE.format(host=original, database=self.database))
            if self.variant == "dev":
                logo_base64 = self.run(
                    *shell[:-1], "--verbosity", "0", "-c", SEED_BRANDING.format(host=original)
                ).stdout.strip()
                self.verify(logo_base64, "missing synthetic logo snapshot")
            for host in (changed, original):
                self.run("down")
                self.env[key] = host
                self.validate()
                self.run("up", "--wait", "--wait-timeout", "120")
                self.run(*shell, PERSISTENCE.format(host=host, database=self.database))
                if self.variant == "dev":
                    self.run(*shell, VERIFY_BRANDING.format(host=host, logo=logo_base64))
            if self.variant == "dev":
                self.run(*shell, CLEANUP_BRANDING_MEMBER)
        finally:
            self.env[key] = original

    @contextmanager
    def probe(self) -> Iterator[None]:
        self.verify(self.variant in VARIANTS[1:], "not a disposable probe variant")
        manage = ("exec", "-T", "web", "python", "manage.py")
        with self.cleanup_on_exit():
            if self.remote:
                self.prepare_remote_volumes()
                self.run(
                    "run", "--build", "--rm", "web", "python", "manage.py", "migrate", "--noinput"
                )
            self.run("up", "--build", "--wait", "--wait-timeout", "120")
            if self.variant == "dev":
                revision_check = REVISION_PROBE.format(revision=SYNTHETIC_DEV_REVISION)
                shell = ("python", "manage.py", "shell", "-c", revision_check)
                self.run("run", "--no-deps", "--rm", "-T", "preflight", *shell)
                self.run("exec", "-T", "web", *shell)
            probe = PROBE.format(variant=self.variant, database=self.database)
            self.run(*manage, "shell", "-c", probe)
            reset = self.run(*manage, "seed_local", "--reset", check=False)
            expected = rb"(?m)^(CommandError:|Unknown command: 'seed_local')"
            rejected = reset.returncode != 0 and re.search(expected, reset.stderr)
            self.verify(rejected, "seed_local --reset was not rejected by Django")
            if self.variant == "ci":
                self.check_application()
            if self.remote:
                self.check_persistence()
            yield

    def rehearse_upgrade(self, target: Project) -> None:
        self.verify(self.remote and target.variant == self.variant, "wrong rehearsal variants")
        self.verify(self.name != target.name, "rehearsal projects must be separate")
        self.verify(
            (self.database, target.database) == (f"tsv_{self.variant}", f"club_{self.variant}"),
            "wrong rehearsal database identities",
        )
        for key in EXTERNAL_KEYS:
            self.verify(
                key in self.external_attempts
                and self.volume_labels(self.volume_name(key)).get(OWNER_LABEL) == self.volume_owner,
                f"source rehearsal volume is not owned: {key}",
            )

        host_key = HOST_INPUTS[self.variant]
        old_host, new_host = self.env[host_key], target.env[host_key]
        self.verify(old_host != new_host, "rehearsal hosts must be separate")
        target.validate()
        shell = ("exec", "-T", "web", "python", "manage.py", "shell", "-c")
        admin = ("exec", "-T", "--user", "postgres", "db")
        one_off = ("run", "--rm", "-T", "web")
        wait = ("up", "--wait", "--wait-timeout", "120")
        baseline = VERIFY_UPGRADE.format(database=self.database, host=old_host, rejected=new_host)

        with target.cleanup_on_exit():
            target.prepare_remote_volumes()
            self.run(*shell, SEED_UPGRADE)
            self.run(*shell, baseline)
            target_start_attempted = False
            try:
                # Stop the application writer before taking either snapshot.
                self.run("stop", "web")
                dump = self.run(
                    *admin, "pg_dump", "-U", "postgres", "-d", self.database, "--format=custom"
                ).stdout
                files = self.run("cp", "web:/app/files/.", "-").stdout
                self.verify(dump.startswith(b"PGDMP") and files, "missing rehearsal backups")
                self.run("stop")

                target_start_attempted = True
                target.run(*wait, "--build", "db")
                clean = target.run(
                    *admin,
                    "psql",
                    "-U",
                    "postgres",
                    "-d",
                    target.database,
                    "-XAt",
                    "-c",
                    "SELECT NOT EXISTS (SELECT FROM pg_tables WHERE schemaname = 'public')",
                )
                target.verify(clean.stdout.strip() == b"t", "target database is not empty")
                target.run(
                    "run",
                    "--build",
                    "--rm",
                    "-T",
                    "web",
                    "python",
                    "-c",
                    "from pathlib import Path; "
                    "assert not any(Path('/app/files').iterdir()), 'Target files are not empty'",
                )
                target.run(
                    *admin,
                    "pg_restore",
                    "-U",
                    "postgres",
                    "-d",
                    target.database,
                    "--no-owner",
                    "--no-acl",
                    "--role",
                    target.database,
                    "--single-transaction",
                    input_data=dump,
                )
                target.run("create", "web")
                target.run("cp", "--archive", "-", "web:/app/files", input_data=files)
                # The rehearsal changes identities; no schema change is expected.
                target.run(*one_off, "python", "manage.py", "migrate", "--noinput")
                target.run(*wait)
                target.run(
                    *shell,
                    VERIFY_UPGRADE.format(
                        database=target.database, host=new_host, rejected=old_host
                    ),
                )
                # Diverge the target so rollback cannot pass by reading its restored copy.
                target.run(*shell, DIVERGE_UPGRADE)
            finally:
                primary = sys.exception()
                try:
                    if target_start_attempted:
                        target.run("stop")
                    self.run(*wait)
                    self.run(*shell, baseline)
                except CheckError, OSError:
                    if primary is None:
                        raise
                    print(f"Rollback also failed for {self.name}.", file=sys.stderr)

    def check_boundary(self, other: Project) -> None:
        # Verify the disposable target is listening before testing the boundary.
        command = ("exec", "-T", "web", "python", "-c")
        target = other.run(
            *command,
            "import socket; ip=socket.gethostbyname(socket.gethostname()); "
            "socket.create_connection((ip,8000),timeout=2).close(); print(ip)",
        )
        address = IPv4Address(target.stdout.decode().strip())
        self.verify(not address.is_loopback and address.is_private, "unexpected test address")
        self.run(*command, CHECK_BLOCKED, str(address))


def volume_mounts(service: Model) -> dict[str, str]:
    return {m["target"]: m["source"] for m in service.get("volumes", []) if m["type"] == "volume"}


def secret_sources(service: Model) -> set[str]:
    return {s["source"] for s in service.get("secrets", [])}


def secret_inputs(variant: str) -> dict[str, str]:
    keys = ("django_key", "db_password") if variant in ("dev", "prod") else ()
    return {f"{variant}_{key}": f"TSV_{variant.upper()}_{key.upper()}" for key in keys}


CHECK_BLOCKED = """\
import errno, socket, sys
with socket.socket() as probe:
    probe.settimeout(2)
    result = probe.connect_ex((sys.argv[1], 8000))
    if result not in (errno.ENETUNREACH, errno.EHOSTUNREACH):
        raise RuntimeError('Expected an unreachable isolated test network')
"""

REVISION_PROBE = """\
import os
from django.conf import settings
if os.environ.get('DEV_REVISION') != {revision!r} or settings.DEV_REVISION != {revision!r}:
    raise RuntimeError('Unexpected DEV image revision')
"""

PROBE = """\
from pathlib import Path
from config.club.models import InstallationState, installation_state
from django.conf import settings
from django.core import mail
from django.core.mail.backends.locmem import EmailBackend
from django.db import connection
if installation_state() != InstallationState.FRESH:
    raise RuntimeError('Startup provisioned club data')
if '{variant}' == 'prod':
    from django.core.management import get_commands
    if any(name in get_commands() for name in ('import_demo', 'reset_demo', 'demo_accounts', 'seed_local')):
        raise RuntimeError('Production exposes demo commands')
else:
    from sandbox.demo_operations import demo_allowed
    from sandbox.models import Sample
    if Sample.objects.exists() or demo_allowed() != ('{variant}' == 'dev'):
        raise RuntimeError('Unexpected demo provisioning or availability')
if any(row.split()[1] == '00000000' for row in Path('/proc/net/route').read_text().splitlines()[1:]):
    raise RuntimeError('Unexpected default route')
if any(row.split()[1] == '00' and row.split()[-1] != 'lo' for row in Path('/proc/net/ipv6_route').read_text().splitlines()):
    raise RuntimeError('Unexpected IPv6 default route')
root = Path(settings.MEDIA_ROOT)
root.mkdir(exist_ok=True)
marker = root / 'synthetic-probe'
with marker.open('x') as output:
    output.write('synthetic')
with connection.cursor() as cursor:
    cursor.execute('SELECT current_database(), current_user, inet_server_addr() IS NULL')
    if cursor.fetchone() != ({database!r}, {database!r}, True):
        raise RuntimeError('Unexpected database identity or transport')
if '{variant}' in ('ci', 'dev'):
    backend = mail.get_connection()
    if type(backend) is not EmailBackend:
        raise RuntimeError('Unexpected mail backend')
    mail.send_mail('probe', 'synthetic', 'from@example.invalid', ['to@example.invalid'], connection=backend)
    if len(mail.outbox) != 1 or mail.outbox[0].subject != 'probe':
        raise RuntimeError('Mail was not captured')
"""

SEED_PERSISTENCE = """\
from django.db import connection
with connection.cursor() as cursor:
    cursor.execute('CREATE TABLE disposable_probe (id integer PRIMARY KEY)')
    cursor.execute('INSERT INTO disposable_probe VALUES (1), (2)')
"""

PERSISTENCE = """\
from pathlib import Path
from django.conf import settings
from django.db import connection
if settings.ALLOWED_HOSTS != [{host!r}] or settings.CSRF_TRUSTED_ORIGINS != ['https://' + {host!r}]:
    raise RuntimeError('Unexpected host configuration')
with connection.cursor() as cursor:
    cursor.execute('SELECT count(*) FROM disposable_probe')
    if cursor.fetchone() != (2,):
        raise RuntimeError('Unexpected retained row count')
    cursor.execute('SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = current_database()')
    if cursor.fetchone() != ({database!r},):
        raise RuntimeError('Unexpected database owner')
if (Path(settings.MEDIA_ROOT) / 'synthetic-probe').read_text() != 'synthetic':
    raise RuntimeError('Unexpected retained file contents')
"""

SEED_BRANDING = r"""
import re
from base64 import b64encode
from datetime import date
from io import BytesIO
from django.contrib.auth.models import Group, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from PIL import Image
from config.club.models import ClubProfile, Member, Membership, Person

profile, _ = ClubProfile.objects.update_or_create(
    pk=1, defaults={{'name': 'Synthetic Music Club', 'short_name': 'SMC', 'fresh_marker': False}}
)
actor = User.objects.create_user(username='gc04-branding-admin', is_active=True)
role, _ = Group.objects.get_or_create(name='administrator')
actor.groups.add(role)

person = Person.objects.create(first_name='Synthetic', last_name='Branding Probe')
member = Member.objects.create(number='GC04-1', person=person)
Membership.objects.create(member=member, start=date(2020, 1, 1))

client = Client()
client.force_login(actor)
url = '/club/profile/'
request = dict(secure=True, HTTP_HOST={host!r})
response = client.get(url, **request)
if response.status_code != 200:
    raise RuntimeError(f'GC04: profile GET returned {{response.status_code}}, expected 200')
version = re.search(rb'<input type="hidden" name="version" value="([^"]+)"', response.content)
if version is None:
    raise RuntimeError('GC04: missing profile version')

with Image.new('RGB', (2, 2), 'navy') as image, BytesIO() as output:
    image.save(output, format='PNG')
    expected_logo = output.getvalue()
upload = SimpleUploadedFile('club.png', expected_logo, content_type='image/png')
response = client.post(url, {{
    'name': 'Renamed Synthetic Music Club',
    'short_name': 'RSMC',
    'version': version.group(1).decode('ascii'),
    'logo': upload,
}}, **request)
if response.status_code != 302:
    raise RuntimeError(f'GC04: profile POST returned {{response.status_code}}, expected 302')
profile.refresh_from_db()
logo = bytes(profile.logo_png)
if not logo or logo != expected_logo:
    raise RuntimeError('GC04: stored logo does not match the normalized PNG')
print(b64encode(logo).decode('ascii'))
"""

VERIFY_BRANDING = r"""
import re
from datetime import date
from django.contrib.auth.models import User
from django.test import Client
from config.club.models import Membership

client = Client()
client.force_login(User.objects.get(username='gc04-branding-admin'))
response = client.get('/overview/', secure=True, HTTP_HOST={host!r})
if response.status_code != 200:
    raise RuntimeError('GC04: overview unavailable after host recreation')
title = response.content.partition(b'<title>')[2].partition(b'</title>')[0]
sidebar = response.content.partition(b'<aside>')[2].partition(b'</aside>')[0]
if b'Renamed Synthetic Music Club' not in title or b'>RSMC</strong>' not in sidebar:
    raise RuntimeError('GC04: renamed branding not rendered after host recreation')
sources = re.findall(rb'<img\b[^>]*\ssrc="([^"]*)"', sidebar)
if b'data:image/png;base64,' + {logo!r} not in sources:
    raise RuntimeError('GC04: inline logo changed after host recreation')
rows = list(Membership.objects.values_list('member__number', 'start', 'notice', 'end'))
if rows != [('GC04-1', date(2020, 1, 1), None, None)]:
    raise RuntimeError('GC04: membership changed after host recreation')
"""

# Keep the upgrade rehearsal's record counts independent of the branding fixture.
CLEANUP_BRANDING_MEMBER = """\
from config.club.models import Member
Member.objects.get(number='GC04-1').person.delete()
"""

SEED_UPGRADE = """\
from pathlib import Path
from django.conf import settings
from config.club.models import Member, Person
for index in (1, 2):
    person = Person.objects.create(first_name='Synthetic', last_name=f'Probe {index}')
    Member.objects.create(number=f'GC02-{index}', person=person)
with (Path(settings.MEDIA_ROOT) / 'synthetic-upload').open('xb') as output:
    output.write(b'upload\\x00probe')
"""

VERIFY_UPGRADE = (
    PERSISTENCE
    + """\
from http.client import HTTPConnection
from config.club.models import Member, Person
rows = list(Member.objects.order_by('number').values_list('number', 'person__first_name', 'person__last_name'))
if rows != [('GC02-1', 'Synthetic', 'Probe 1'), ('GC02-2', 'Synthetic', 'Probe 2')] or Person.objects.count() != 2:
    raise RuntimeError('Unexpected rehearsal records or counts')
with connection.cursor() as cursor:
    cursor.execute('SELECT current_database(), current_user, inet_server_addr() IS NULL')
    if cursor.fetchone() != ({database!r}, {database!r}, True):
        raise RuntimeError('Unexpected rehearsal database connection')
    cursor.execute("SELECT DISTINCT tableowner FROM pg_tables WHERE schemaname = 'public'")
    if cursor.fetchall() != [({database!r},)]:
        raise RuntimeError('Unexpected rehearsal table ownership')
if (Path(settings.MEDIA_ROOT) / 'synthetic-upload').read_bytes() != b'upload\\x00probe':
    raise RuntimeError('Unexpected rehearsal upload contents')
for host, status, location in (({host!r}, 301, 'https://' + {host!r} + '/'), ({rejected!r}, 400, None)):
    client = HTTPConnection('127.0.0.1', 8000, timeout=10)
    try:
        client.request('HEAD', '/', headers={{'Host': host}})
        response = client.getresponse()
        if (response.status, response.getheader('Location')) != (status, location):
            raise RuntimeError('Unexpected rehearsal host response')
    finally:
        client.close()
"""
)

DIVERGE_UPGRADE = """\
from pathlib import Path
from django.conf import settings
from config.club.models import Member
if Member.objects.filter(number='GC02-1').update(number='GC02-TARGET-ONLY') != 1:
    raise RuntimeError('Could not write target-only record')
(Path(settings.MEDIA_ROOT) / 'synthetic-upload').write_bytes(b'target only')
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-only", action="store_true", help="Do not start any containers")
    args = parser.parse_args()
    missing = [name for name in FILES if not (ROOT / name).is_file()]
    require(not missing, "Missing Compose files: " + ", ".join(missing))
    with tempfile.TemporaryDirectory(prefix="tsv-client-") as client_dir:
        check_projects(docker_env(client_dir), args.config_only)


def check_projects(env: dict[str, str], config_only: bool) -> None:
    dev_env = env | {"DEV_REVISION": SYNTHETIC_DEV_REVISION}
    prefix_env = dev_env | {"CLUB_PROJECT_PREFIX": "club", "CLUB_DB_PREFIX": "data"}
    prefixed = Project("dev", prefix_env)
    projects = [
        Project(
            variant,
            (dev_env if variant == "dev" else env)
            | (LEGACY_PREFIXES if variant in REMOTE_VARIANTS else {}),
        )
        for variant in VARIANTS
    ]
    ci, dev, prod = projects[1:]
    dev_target, prod_target = upgrade_target(dev), upgrade_target(prod)
    for project in (dev_target, prod_target, dev, prod):
        project.validate_remote_identity()
    for project in [*projects, prefixed]:
        project.validate()
        print(f"{project.variant}: configuration OK")
    for revision in (None, ""):
        invalid_env = dev_env.copy()
        if revision is None:
            del invalid_env["DEV_REVISION"]
        else:
            invalid_env["DEV_REVISION"] = revision
        project = Project("dev", invalid_env)
        result = project.run("config", "--quiet", check=False)
        project.verify(
            result.returncode and b"DEV_REVISION is required for DEV builds" in result.stderr,
            "missing or empty DEV_REVISION was not rejected by Compose",
        )
    if not config_only:
        invalid = Project("dev", dev_env | {"TSV_DEV_DJANGO_KEY": "invalid"})
        invalid.validate()
        invalid.reject_bad_secret()
        print("dev: invalid key rejected before database startup")
        with ci.probe(), dev.probe():
            ci.check_boundary(dev)
            dev.check_boundary(ci)
            print("ci and dev: disposable probes and bidirectional isolation OK")
            dev.rehearse_upgrade(dev_target)
            print("dev: synthetic upgrade and rollback OK")
        with prod.probe():
            print("prod: missing volume refusal and host rollback persistence OK")
            prod.rehearse_upgrade(prod_target)
            print("prod: synthetic upgrade and rollback OK")
        with prefixed.probe():
            print("dev: neutral database prefix and host rollback persistence OK")


def upgrade_target(source: Project) -> Project:
    key = HOST_INPUTS[source.variant]
    env = {key: value for key, value in source.env.items() if key not in REMOTE_PREFIX_DEFAULTS}
    env[key] = f"upgrade-{source.env[key]}"
    return Project(source.variant, env)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, terminate)
    try:
        main()
    except CheckError as error:
        sys.exit(str(error))
    except OSError, KeyError, TypeError, ValueError, RuntimeError:
        sys.exit("Could not run the checks or interpret Compose config (details withheld)")
