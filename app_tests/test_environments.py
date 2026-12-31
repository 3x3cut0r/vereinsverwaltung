"""Exercise environment isolation, DEV revision reporting, and remote configuration."""

import os
import re
import runpy
import secrets
import sys
from importlib import import_module
from inspect import unwrap
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from django.apps import apps
from django.conf import global_settings
from django.core import mail
from django.core.exceptions import ImproperlyConfigured
from django.core.handlers.wsgi import WSGIHandler
from django.core.management import call_command, get_commands
from django.core.management.base import CommandError
from django.test import Client, override_settings
from django.urls import NoReverseMatch, Resolver404, resolve, reverse
from django.utils.html import strip_tags

PROJECTS = {"local": "club-local", "ci": "club-ci-123-1", "dev": "club-dev", "prod": "club-prod"}
REMOTE_HOSTS = {
    "dev": "club-dev.example.invalid",
    "prod": "club-prod.example.invalid",
}
SECRET_NAMES = ("django_key", "db_password")
NONPROD = ("local", "ci", "dev")
SETTINGS_PATH = Path(__file__).resolve().parents[1] / "config" / "settings.py"
DEV_REVISIONS = ("0123456789abcdef0123" * 2, "fedcba9876543210" * 4)


def environment_vars(environment: str, *, explicit_remote_prefixes: bool = True) -> dict[str, str]:
    environ = {"CLUB_ENVIRONMENT": environment, "CLUB_PROJECT": PROJECTS[environment]}
    if environment in REMOTE_HOSTS:
        environ.update(CLUB_DEV_HOST=REMOTE_HOSTS["dev"], CLUB_PROD_HOST=REMOTE_HOSTS["prod"])
        if explicit_remote_prefixes:
            environ.update(CLUB_PROJECT_PREFIX="club", CLUB_DB_PREFIX="club")
    if environment == "dev":
        environ["DEV_REVISION"] = DEV_REVISIONS[0]
    return environ


def secret_path(environment: str, name: str) -> Path:
    return Path(f"/run/secrets/{environment}_{name}")


@pytest.fixture
def mounted_secrets() -> dict[Path, str]:
    return {
        secret_path(environment, name): secrets.token_hex(32)
        for environment in REMOTE_HOSTS
        for name in SECRET_NAMES
    }


def load_settings(
    environ: dict[str, str], mounted_secrets: dict[Path, str] | None = None
) -> dict[str, Any]:
    files = mounted_secrets or {}

    def read_secret(path: Path, *args: object, **kwargs: object) -> str:
        if path not in files:
            raise FileNotFoundError(path)
        return files[path]

    with (
        patch.dict(os.environ, environ, clear=True),
        patch.object(Path, "read_text", autospec=True, side_effect=read_secret),
    ):
        return runpy.run_path(str(SETTINGS_PATH))


@pytest.mark.parametrize("environment", PROJECTS)
def test_environment_settings(environment: str, mounted_secrets: dict[Path, str]) -> None:
    config = load_settings(environment_vars(environment), mounted_secrets)
    assert config["ENVIRONMENT"] == environment
    assert config["PROJECT"] == PROJECTS[environment]
    assert config["CSRF_COOKIE_NAME"] == f"club_{environment}_csrf"
    assert config["SESSION_COOKIE_NAME"] == f"club_{environment}_session"
    assert config["DEBUG"] is False
    database = config["DATABASES"]["default"]
    assert database["ENGINE"] == "django.db.backends.postgresql"
    assert database["NAME"] == database["USER"] == f"club_{environment}"
    assert Path(database["HOST"]).is_absolute() and "," not in database["HOST"]
    if environment in ("local", "ci"):
        assert set(config["ALLOWED_HOSTS"]) == {"localhost", "127.0.0.1", "[::1]"}
        assert not config["CSRF_TRUSTED_ORIGINS"]


@pytest.mark.parametrize("revision", DEV_REVISIONS, ids=("40-hex", "64-hex"))
@pytest.mark.usefixtures("db")
def test_env03_dev_login_banner_shows_full_revision(client: Client, revision: str) -> None:
    with override_settings(ENVIRONMENT="dev", DEV_REVISION=revision):
        response = client.get("/", HTTP_HOST="localhost")
    assert response.status_code == 200
    header = re.search(r"<header\b[^>]*>(.*?)</header>", response.content.decode(), re.DOTALL)
    assert header is not None
    assert re.search(rf"\b{revision}\b", strip_tags(header[1]))


@pytest.mark.parametrize("environment", ("local", "ci", "prod"))
@pytest.mark.usefixtures("db")
def test_env03_nondev_login_does_not_show_revision(client: Client, environment: str) -> None:
    revision = DEV_REVISIONS[0]
    with override_settings(ENVIRONMENT=environment, DEV_REVISION=revision):
        response = client.get("/", HTTP_HOST="localhost")
    assert response.status_code == 200
    assert revision.encode() not in response.content


@pytest.mark.parametrize(
    "revision",
    (None, "", "a" * 39, "a" * 41, "a" * 63, "a" * 65, "A" * 40, "g" * 40, "a" * 40 + "\n"),
    ids=(
        "missing",
        "empty",
        "39-hex",
        "41-hex",
        "63-hex",
        "65-hex",
        "uppercase",
        "nonhex",
        "newline",
    ),
)
def test_env03_dev_settings_reject_invalid_revision(
    revision: str | None, mounted_secrets: dict[Path, str]
) -> None:
    environ = environment_vars("dev")
    if revision is None:
        del environ["DEV_REVISION"]
    else:
        environ["DEV_REVISION"] = revision
    with pytest.raises(ImproperlyConfigured):
        load_settings(environ, mounted_secrets)


def test_native_local_settings_allow_omitting_project() -> None:
    config = load_settings({"CLUB_ENVIRONMENT": "local"})
    assert config["ENVIRONMENT"] == "local"
    assert config["PROJECT"] == "club-local"


def test_reject_combined_overrides() -> None:
    with pytest.raises(ImproperlyConfigured):
        load_settings(environment_vars("local") | {"CLUB_CI_STACK": "1"})


def test_secrets_are_not_interchangeable(mounted_secrets: dict[Path, str]) -> None:
    mounted_secrets[secret_path("prod", "db_password")] = mounted_secrets[
        secret_path("prod", "django_key")
    ]
    with pytest.raises(ImproperlyConfigured):
        load_settings(environment_vars("prod"), mounted_secrets)


@pytest.mark.parametrize("environment", ("local", "ci"))
def test_ephemeral_signing_key_does_not_need_mounted_secrets(environment: str) -> None:
    environ = environment_vars(environment)
    first = load_settings(environ)["SECRET_KEY"]
    second = load_settings(environ)["SECRET_KEY"]
    assert isinstance(first, str) and first
    assert isinstance(second, str) and second
    assert first != second


@pytest.mark.parametrize(("environment", "host"), REMOTE_HOSTS.items())
def test_g03_remote_settings_use_configured_host(
    environment: str, host: str, mounted_secrets: dict[Path, str]
) -> None:
    config = load_settings(environment_vars(environment), mounted_secrets)
    assert config["SECRET_KEY"] == mounted_secrets[secret_path(environment, "django_key")]
    assert (
        config["DATABASES"]["default"]["PASSWORD"]
        == mounted_secrets[secret_path(environment, "db_password")]
    )
    assert set(config["ALLOWED_HOSTS"]) == {host}
    assert set(config["CSRF_TRUSTED_ORIGINS"]) == {f"https://{host}"}
    for cookie in ("SESSION", "CSRF"):
        assert config[f"{cookie}_COOKIE_SECURE"] is True
        assert config.get(f"{cookie}_COOKIE_DOMAIN") is None


@pytest.mark.parametrize("environment", REMOTE_HOSTS)
@pytest.mark.parametrize("name", ("CLUB_DEV_HOST", "CLUB_PROD_HOST"))
@pytest.mark.parametrize(
    "host",
    (
        None,
        "",
        "Club.example.invalid",
        "localhost",
        "club",
        "192.0.2.1",
        "2001:db8::1",
        "https://club.example.invalid",
        "club.example.invalid:443",
        "*.example.invalid",
        ".example.invalid",
        "club..example.invalid",
        "-club.example.invalid",
        "club_.example.invalid",
        f"{'a' * 64}.example.invalid",
        "club.example.invalid\n",
    ),
)
def test_g03_remote_settings_require_two_valid_hosts(
    environment: str, name: str, host: str | None, mounted_secrets: dict[Path, str]
) -> None:
    environ = environment_vars(environment)
    if host is None:
        del environ[name]
    else:
        environ[name] = host
    with pytest.raises(ImproperlyConfigured):
        load_settings(environ, mounted_secrets)


@pytest.mark.parametrize("environment", REMOTE_HOSTS)
def test_g03_remote_settings_reject_shared_host(
    environment: str, mounted_secrets: dict[Path, str]
) -> None:
    environ = environment_vars(environment) | {"CLUB_PROD_HOST": REMOTE_HOSTS["dev"]}
    with pytest.raises(ImproperlyConfigured):
        load_settings(environ, mounted_secrets)


@pytest.mark.parametrize("environment", REMOTE_HOSTS)
@pytest.mark.parametrize(
    ("project_prefix", "db_prefix", "expected_project_prefix", "expected_db_prefix"),
    (
        pytest.param(None, None, "club", "club", id="defaults"),
        pytest.param("custom", "data", "custom", "data", id="both-custom"),
        pytest.param("c", None, "c", "club", id="custom-project-only"),
        pytest.param(None, "d", "club", "d", id="custom-db-only"),
    ),
)
def test_g04_remote_prefixes_default_independently(
    environment: str,
    project_prefix: str | None,
    db_prefix: str | None,
    expected_project_prefix: str,
    expected_db_prefix: str,
    mounted_secrets: dict[Path, str],
) -> None:
    expected_project = f"{expected_project_prefix}-{environment}"
    environ = environment_vars(environment, explicit_remote_prefixes=False) | {
        "CLUB_PROJECT": expected_project,
    }
    if project_prefix is not None:
        environ["CLUB_PROJECT_PREFIX"] = project_prefix
    if db_prefix is not None:
        environ["CLUB_DB_PREFIX"] = db_prefix
    config = load_settings(environ, mounted_secrets)
    assert config["PROJECT"] == expected_project
    assert config["PROJECT_PREFIX"] == expected_project_prefix
    database = config["DATABASES"]["default"]
    assert database["NAME"] == database["USER"] == f"{expected_db_prefix}_{environment}"


@pytest.mark.parametrize("environment", REMOTE_HOSTS)
@pytest.mark.parametrize("db_prefix", ({}, {"CLUB_DB_PREFIX": "custom"}), ids=("default", "custom"))
def test_g04_custom_project_requires_explicit_project_prefix(
    environment: str, db_prefix: dict[str, str], mounted_secrets: dict[Path, str]
) -> None:
    environ = environment_vars(environment, explicit_remote_prefixes=False) | db_prefix
    environ["CLUB_PROJECT"] = f"custom-{environment}"
    with pytest.raises(ImproperlyConfigured, match="Environment and Compose project do not match"):
        load_settings(environ, mounted_secrets)


@pytest.mark.parametrize("environment", REMOTE_HOSTS)
def test_g03_remote_prefixes_allow_max_length(
    environment: str, mounted_secrets: dict[Path, str]
) -> None:
    project_prefix, db_prefix = "c" + "1" * 30, "d" + "2" * 30
    environ = environment_vars(environment) | {
        "CLUB_PROJECT_PREFIX": project_prefix,
        "CLUB_DB_PREFIX": db_prefix,
        "CLUB_PROJECT": f"{project_prefix}-{environment}",
    }
    database = load_settings(environ, mounted_secrets)["DATABASES"]["default"]
    assert database["NAME"] == database["USER"] == f"{db_prefix}_{environment}"


@pytest.mark.parametrize("environment", ("local", "ci"))
def test_g04_remote_prefixes_do_not_change_local_or_ci_identity(environment: str) -> None:
    environ = environment_vars(environment) | {
        "CLUB_PROJECT_PREFIX": "custom",
        "CLUB_DB_PREFIX": "data",
    }
    config = load_settings(environ)
    assert config["PROJECT"] == PROJECTS[environment]
    assert config["PROJECT_PREFIX"] == "club"
    database = config["DATABASES"]["default"]
    assert database["NAME"] == database["USER"] == f"club_{environment}"
    with pytest.raises(ImproperlyConfigured, match="Environment and Compose project do not match"):
        load_settings(environ | {"CLUB_PROJECT": PROJECTS[environment].replace("club-", "custom-")})


@pytest.mark.parametrize("environment", REMOTE_HOSTS)
@pytest.mark.parametrize("name", ("CLUB_PROJECT_PREFIX", "CLUB_DB_PREFIX"))
@pytest.mark.parametrize(
    "prefix", ("", "pg", "Club", "1club", "club-name", "club_name", "a" * 32, "club\n")
)
def test_g03_remote_settings_reject_invalid_prefix(
    environment: str, name: str, prefix: str, mounted_secrets: dict[Path, str]
) -> None:
    environ = environment_vars(environment) | {
        "CLUB_PROJECT": f"club-check-{environment}-123",
        name: prefix,
    }
    with pytest.raises(ImproperlyConfigured, match=rf"Invalid {name}\b"):
        load_settings(environ, mounted_secrets)


@pytest.mark.parametrize("environment", REMOTE_HOSTS)
def test_g03_disposable_project_keeps_configured_database_identity(
    environment: str, mounted_secrets: dict[Path, str]
) -> None:
    environ = environment_vars(environment) | {
        "CLUB_PROJECT_PREFIX": "custom",
        "CLUB_DB_PREFIX": "data",
        "CLUB_PROJECT": f"club-check-{environment}-123",
    }
    database = load_settings(environ, mounted_secrets)["DATABASES"]["default"]
    assert database["NAME"] == database["USER"] == f"data_{environment}"


@pytest.mark.parametrize(("environment", "other"), (("dev", "prod"), ("prod", "dev")))
@pytest.mark.parametrize(
    "project_pattern",
    (
        "data-{env}",
        "custom-check-{env}-123",
        "club-check-{other}-123",
        "club-check-{env}-abc",
    ),
)
def test_g03_remote_settings_reject_mismatched_project(
    environment: str, other: str, project_pattern: str, mounted_secrets: dict[Path, str]
) -> None:
    environ = environment_vars(environment) | {
        "CLUB_PROJECT_PREFIX": "club",
        "CLUB_DB_PREFIX": "data",
        "CLUB_PROJECT": project_pattern.format(env=environment, other=other),
    }
    with pytest.raises(ImproperlyConfigured):
        load_settings(environ, mounted_secrets)


@pytest.mark.parametrize("environment", REMOTE_HOSTS)
@pytest.mark.parametrize("name", SECRET_NAMES)
@pytest.mark.parametrize("present", (False, True), ids=("missing", "empty"))
def test_remote_settings_require_both_secrets(
    environment: str, name: str, present: bool, mounted_secrets: dict[Path, str]
) -> None:
    path = secret_path(environment, name)
    if present:
        mounted_secrets[path] = ""
    else:
        del mounted_secrets[path]
    with pytest.raises(ImproperlyConfigured):
        load_settings(environment_vars(environment), mounted_secrets)


@pytest.mark.parametrize("environment", REMOTE_HOSTS)
@pytest.mark.parametrize(("name", "minimum"), [("django_key", 50), ("db_password", 32)])
@pytest.mark.parametrize(
    "separator", (None, " ", "\t", "\n"), ids=("short", "space", "tab", "newline")
)
def test_remote_settings_reject_invalid_secrets(
    environment: str,
    name: str,
    minimum: int,
    separator: str | None,
    mounted_secrets: dict[Path, str],
) -> None:
    value = "x" * (minimum - 1) if separator is None else f"{'x' * minimum}{separator}x"
    mounted_secrets[secret_path(environment, name)] = value
    with pytest.raises(ImproperlyConfigured, match=rf"Invalid {name}\b"):
        load_settings(environment_vars(environment), mounted_secrets)


@pytest.mark.parametrize(
    ("environment", "project"),
    [
        (environment, project)
        for environment, expected_project in PROJECTS.items()
        for project in PROJECTS.values()
        if project != expected_project
    ]
    + [(environment, None) for environment in PROJECTS if environment != "local"]
    + [(None, "club-local"), ("production", "club-prod"), ("ci", "club-ci-123")],
)
def test_reject_invalid_environment_or_project(
    environment: str | None, project: str | None, mounted_secrets: dict[Path, str]
) -> None:
    environ = {}
    if environment is not None:
        environ = (
            environment_vars(environment)
            if environment in PROJECTS
            else {"CLUB_ENVIRONMENT": environment}
        )
    if project is None:
        environ.pop("CLUB_PROJECT", None)
    else:
        environ["CLUB_PROJECT"] = project
    with pytest.raises(ImproperlyConfigured):
        load_settings(environ, mounted_secrets)


@pytest.mark.parametrize(
    ("environment", "name", "value"),
    [
        (environment, name, value)
        for environment in PROJECTS
        for name, value in (
            ("PGHOSTADDR", "192.0.2.1"),
            ("PGSERVICE", "external"),
            ("DEBUG", "1"),
            ("DATABASE_URL", "postgresql://db.invalid/other"),
        )
    ]
    + [
        (environment, "CLUB_DB_SOCKET", "/tmp/other-socket")
        for environment in PROJECTS
        if environment != "local"
    ]
    + [(environment, "EMAIL_HOST", "smtp.invalid") for environment in NONPROD],
)
def test_reject_unsafe_overrides(
    environment: str, name: str, value: str, mounted_secrets: dict[Path, str]
) -> None:
    environ = environment_vars(environment) | {name: value}
    with pytest.raises(ImproperlyConfigured):
        load_settings(environ, mounted_secrets)


@pytest.mark.parametrize("environment", NONPROD)
def test_nonprod_mail_is_captured(environment: str, mounted_secrets: dict[Path, str]) -> None:
    config = load_settings(environment_vars(environment), mounted_secrets)
    backend = config["EMAIL_BACKEND"]
    assert backend == "django.core.mail.backends.locmem.EmailBackend"
    with override_settings(EMAIL_BACKEND=backend):
        recipient = "recipient@example.invalid"
        probe = mail.EmailMessage(
            "Probe",
            "Test message",
            "sender@example.invalid",
            [recipient],
            # Avoid a hostname lookup when Django serializes the message.
            headers={"Message-ID": "<probe@example.invalid>"},
        )
        assert probe.send() == 1
        (message,) = mail.outbox
        assert (message.subject, message.body, message.to) == ("Probe", "Test message", [recipient])


def test_production_has_no_sandbox_commands_or_smtp(mounted_secrets: dict[Path, str]) -> None:
    config = load_settings(environment_vars("prod"), mounted_secrets)
    backend = config.get("EMAIL_BACKEND", global_settings.EMAIL_BACKEND)
    assert backend != "django.core.mail.backends.smtp.EmailBackend"
    with override_settings(INSTALLED_APPS=config["INSTALLED_APPS"]):
        assert not apps.is_installed("sandbox")
        # Discover commands using these apps, not the cached local registry.
        assert "seed_local" not in unwrap(get_commands)()


def test_production_urlconf_does_not_expose_sandbox(mounted_secrets: dict[Path, str]) -> None:
    config = load_settings(environment_vars("prod"), mounted_secrets)
    assert config["ROOT_URLCONF"] == "config.urls"
    with override_settings(ENVIRONMENT="prod", INSTALLED_APPS=config["INSTALLED_APPS"]):
        # Evaluate the production routes independently of Django's cached sandbox URLconf.
        urlconf = ModuleType("t01a_production_urlconf")
        routes = runpy.run_path(str(SETTINGS_PATH.with_name("urls.py")))
        vars(urlconf)["urlpatterns"] = routes["urlpatterns"]
        with (
            patch.dict(sys.modules, {urlconf.__name__: urlconf}),
            override_settings(ROOT_URLCONF=urlconf.__name__),
        ):
            assert resolve("/").url_name == "login"
            assert reverse("overview") == "/overview/"
            with pytest.raises(Resolver404):
                resolve("/samples/")
            with pytest.raises(NoReverseMatch):
                reverse("samples")


def test_wsgi_import_with_production_settings(mounted_secrets: dict[Path, str]) -> None:
    config = load_settings(environment_vars("prod"), mounted_secrets)
    with override_settings(
        ENVIRONMENT="prod", INSTALLED_APPS=config["INSTALLED_APPS"], SECRET_KEY=config["SECRET_KEY"]
    ):
        assert isinstance(import_module("config.wsgi").application, WSGIHandler)


def test_local_reset_rejects_mismatched_database_name() -> None:
    assert "seed_local" in get_commands()
    wrong_database = SimpleNamespace(settings_dict={"NAME": "club_prod"})
    with (
        override_settings(ENVIRONMENT="local"),
        patch("sandbox.management.commands.seed_local.connection", wrong_database),
        pytest.raises(CommandError),
    ):
        call_command("seed_local", reset=True)
