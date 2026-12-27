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
    env["DOCKER_CONFIG"] = client_dir
    for variant in VARIANTS[2:]:
        env.update({key: secrets.token_hex(32) for key in secret_inputs(variant).values()})
    return env


class Project:
    def __init__(self, variant: str, env: dict[str, str]) -> None:
        self.variant, self.env = variant, env
        self.name = f"tsv-check-{variant}-{secrets.randbelow(10**24):024d}"
        prefix = ["docker", "compose", "--env-file", "/dev/null", "-p", self.name]
        self.command = [*prefix, "-f", "compose.yaml", "-f", f"compose.{variant}.yaml"]

    def run(
        self, *args: str, check: bool = True, report: bool = False
    ) -> subprocess.CompletedProcess[bytes]:
        command = [*self.command, *args]
        result = subprocess.run(command, cwd=ROOT, env=self.env, capture_output=not report)
        self.verify(not check or result.returncode == 0, f"{args[0]} failed ({result.returncode})")
        return result

    def verify(self, condition: object, rule: str) -> None:
        require(condition, f"{self.variant}: {rule}")

    def config(self, *flags: str) -> Model:
        model: Model = json.loads(self.run("config", "--format", "json", *flags).stdout)
        return model

    def verify_network(self, network: Model) -> None:
        self.verify(network.get("internal") is True, "web network not internal")
        self.verify(
            network.get("driver_opts")
            == {"com.docker.network.bridge.gateway_mode_ipv4": "isolated"},
            "private bridge must be isolated",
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
        verify(db["environment"]["POSTGRES_DB"] == f"tsv_{self.variant}", "wrong database")
        verify(db.get("network_mode") == "none", "db must have no network")
        attached = web.get("networks", {})
        verify(len(attached) == 1 and not web.get("network_mode"), "wrong web network attachment")
        self.verify_network(networks[next(iter(attached))])
        for group, driver in ((networks, "bridge"), (volumes, "local")):
            for key, resource in group.items():
                verify(resource["name"] == f"{self.name}_{key}", "unscoped resource name")
                verify(not resource.get("external"), "external resource")
                verify(resource.get("driver", driver) == driver, "unexpected resource driver")
                isolated = {"com.docker.network.bridge.gateway_mode_ipv4": "isolated"}
                opts = resource.get("driver_opts")
                verify(not opts or (driver == "bridge" and opts == isolated), "unsafe driver opts")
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
        socket = db_mounts.get("/var/run/postgresql")
        verify(socket and socket == web_mounts.get("/var/run/postgresql"), "socket not shared")
        data, files = db_mounts.get("/var/lib/postgresql"), web_mounts.get("/app/files")
        verify(data and files and len({data, files, socket}) == 3, "volumes must be distinct")
        verify(data not in web_mounts.values() and files not in db_mounts.values(), "shared data")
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

    @contextmanager
    def cleanup_on_exit(self) -> Iterator[None]:
        try:
            yield
        finally:
            primary = sys.exception()
            try:
                self.run("down", "--volumes", "--rmi", "local")
            except CheckError, OSError:
                if primary is None:
                    raise
                print(f"Cleanup also failed for {self.name}.", file=sys.stderr)

    def reject_bad_secret(self) -> None:
        self.verify(self.variant == "dev", "wrong negative test project")
        with self.cleanup_on_exit():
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

    @contextmanager
    def probe(self) -> Iterator[None]:
        self.verify(self.variant in VARIANTS[1:], "not a disposable probe variant")
        manage = ("exec", "-T", "web", "python", "manage.py")
        with self.cleanup_on_exit():
            if self.variant in {"dev", "prod"}:
                self.run(
                    "run", "--build", "--rm", "web", "python", "manage.py", "migrate", "--noinput"
                )
            self.run("up", "--build", "--wait", "--wait-timeout", "120")
            if self.variant == "dev":
                revision_check = REVISION_PROBE.format(revision=SYNTHETIC_DEV_REVISION)
                shell = ("python", "manage.py", "shell", "-c", revision_check)
                self.run("run", "--no-deps", "--rm", "-T", "preflight", *shell)
                self.run("exec", "-T", "web", *shell)
            self.run(*manage, "shell", "-c", PROBE.format(variant=self.variant))
            reset = self.run(*manage, "seed_local", "--reset", check=False)
            expected = rb"(?m)^(CommandError:|Unknown command: 'seed_local')"
            rejected = reset.returncode != 0 and re.search(expected, reset.stderr)
            self.verify(rejected, "seed_local --reset was not rejected by Django")
            if self.variant == "ci":
                self.check_application()
            yield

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
from django.conf import settings
from django.core import mail
from django.core.mail.backends.locmem import EmailBackend
from django.db import connection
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
    if cursor.fetchone() != ('tsv_{variant}', 'tsv_{variant}', True):
        raise RuntimeError('Unexpected database identity or transport')
if '{variant}' in ('ci', 'dev'):
    backend = mail.get_connection()
    if type(backend) is not EmailBackend:
        raise RuntimeError('Unexpected mail backend')
    mail.send_mail('probe', 'synthetic', 'from@example.invalid', ['to@example.invalid'], connection=backend)
    if len(mail.outbox) != 1 or mail.outbox[0].subject != 'probe':
        raise RuntimeError('Mail was not captured')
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
    projects = [Project(variant, dev_env if variant == "dev" else env) for variant in VARIANTS]
    for project in projects:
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
        ci, dev, prod = projects[1:]
        with ci.probe(), dev.probe():
            ci.check_boundary(dev)
            dev.check_boundary(ci)
            print("ci and dev: disposable probes and bidirectional isolation OK")
        with prod.probe():
            print("prod: disposable probe OK")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, terminate)
    try:
        main()
    except CheckError as error:
        sys.exit(str(error))
    except OSError, KeyError, TypeError, ValueError, RuntimeError:
        sys.exit("Could not run the checks or interpret Compose config (details withheld)")
