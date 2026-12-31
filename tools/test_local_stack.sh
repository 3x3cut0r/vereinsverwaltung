#!/usr/bin/env bash
set -euo pipefail

fail() {
    printf 'T01: %s\n' "$1" >&2
    exit 1
}

command -v curl >/dev/null 2>&1 || fail 'curl is required.'

# Docker Desktop can be installed before the invoking shell picks up its CLI path.
if [[ $OSTYPE == darwin* && -x /Applications/Docker.app/Contents/Resources/bin/docker ]]; then
    PATH=/usr/bin:/bin bash tools/local_compose.sh config --quiet
else
    printf 'SKIP: CLI path fallback check requires Docker Desktop for macOS.\n'
fi

export LOCAL_PORT=0
PROJECT="club-smoke-$$-$RANDOM"
compose() {
    bash tools/local_compose.sh "$PROJECT" "$@"
}

cleanup() {
    local status=$?
    if ! compose down --volumes --rmi local; then
        printf 'T01: Smoke project cleanup failed.\n' >&2
        if (( status == 0 )); then
            status=1
        fi
    fi
    exit "$status"
}
compose config --quiet
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

manage() {
    compose exec -T web python manage.py "$@"
}

verify_marker() {
    manage shell -c 'from sandbox.models import Sample; Sample.objects.get(code="smoke", label="Restart probe")'
}

multipart_response() {
    dd if=/dev/zero bs=1024 count="$1" 2>/dev/null |
        curl -q --noproxy '*' --silent --show-error --max-time 10 --output /dev/null \
            --write-out '%{http_code}:%{redirect_url}' --form 'logo=@-;filename=smoke.png;type=image/png' \
            "http://$ADDRESS$2"
}

browser_smoke() (
    # Keep the disposable credential out of xtrace, process arguments and the environment.
    set +x
    set +a
    unset smoke_password
    smoke_password=$(.venv-tools/bin/python -c 'import secrets; print(secrets.token_urlsafe(32))')
    if ! printf '%s\n' "$smoke_password" | manage shell -c '
import re
import sys

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import transaction

if settings.ENVIRONMENT != "local" or not re.fullmatch(r"club-smoke-[0-9]+-[0-9]+", settings.PROJECT):
    sys.exit(1)
credential = sys.stdin.read(45)
if not re.fullmatch(r"[A-Za-z0-9_-]{43}\n?", credential):
    sys.exit(1)
with transaction.atomic():
    group, _ = Group.objects.get_or_create(name="administrator")
    membership, _ = Group.objects.get_or_create(name="membership")
    user = get_user_model().objects.create_user(
        username="smoke", password=credential.rstrip("\n"), is_staff=False, is_superuser=False
    )
    user.groups.add(group, membership)
' >/dev/null 2>&1; then
        fail 'Could not create the disposable browser smoke user.'
    fi
    printf '%s\n' "$smoke_password" | DEBUG='' PWDEBUG=0 .venv-tools/bin/python tools/browser_smoke.py "$ADDRESS" \
        || fail 'Default-off browser smoke failed.'
    if ! manage shell -c '
import re

from django.conf import settings

from config.club.models import ClubProfile

if (
    settings.ENVIRONMENT != "local"
    or not re.fullmatch(r"club-smoke-[0-9]+-[0-9]+", settings.PROJECT)
    or settings.EMAIL_BACKEND != "django.core.mail.backends.locmem.EmailBackend"
):
    raise SystemExit(1)
ClubProfile.objects.update_or_create(
    pk=1,
    defaults={
        "fresh_marker": False,
        "name": "Music Club Smoke Test",
        "short_name": "Music Smoke",
        "registration_domain": "music.example",
    },
)
' >/dev/null 2>&1; then
        fail 'Could not enable registration on the disposable smoke profile.'
    fi
    printf '%s\n' "$smoke_password" | DEBUG='' PWDEBUG=0 .venv-tools/bin/python tools/browser_smoke.py "$ADDRESS" --registration-enabled
)

compose up --build --wait --wait-timeout 120
manage shell -c '
from config.club.models import InstallationState, installation_state
from sandbox.models import Sample
if installation_state() != InstallationState.FRESH or Sample.objects.exists():
    raise RuntimeError("Local startup provisioned data")
'
compose exec -T gateway sh -ec '
    if ip route | grep -q "^default" || ip -6 route | grep -q "^default"; then
        printf "Gateway allows egress\n" >&2
        exit 1
    fi
    grep -Eq "^Uid:[[:space:]]+101[[:space:]]" /proc/1/status
    grep -Eq "^CapEff:[[:space:]]+0+$" /proc/1/status
    nft list chain inet local_only output | grep -q "policy drop"
'
manage shell -c 'from pathlib import Path; assert not any(row.split()[1] == "00000000" for row in Path("/proc/net/route").read_text().splitlines()[1:]), "Web container has an external route"'
ADDRESS=$(compose port gateway 8080)
[[ $ADDRESS =~ ^127\.0\.0\.1:[1-9][0-9]{0,4}$ ]] || fail 'Expected a published loopback port.'
BODY=$(curl -q --noproxy '*' --fail --silent --show-error --max-time 10 "http://$ADDRESS/")
[[ $BODY == *DEV* && $BODY == *id_username* && $BODY == *id_password* && $BODY != *demo-3* ]] \
    || fail 'Expected a DEV login page without sample data.'
RESPONSE=$(multipart_response 1025 /club/profile/)
[[ $RESPONSE == 403: || $RESPONSE == "302:http://$ADDRESS/?next=/club/profile/" ]] \
    || fail "Expected CSRF rejection or login redirect for profile multipart POST; got $RESPONSE"
[[ $(multipart_response 1025 /club/profile/extra) == 413: ]] \
    || fail 'Expected the default 1 MiB body limit outside the exact profile path.'
[[ $(multipart_response 2049 /club/profile/) == 413: ]] \
    || fail 'Expected the 2 MiB body limit on the profile path.'
SETUP=$(curl -q --noproxy '*' --fail --silent --show-error --max-time 10 "http://$ADDRESS/setup/")
[[ $SETUP == *'name="name"'* && $SETUP == *'name="demo_version"'* ]] \
    || fail 'Expected both fresh setup choices.'
manage seed_local
browser_smoke

manage check
manage makemigrations --check --dry-run
manage migrate --check
compose exec -T web python -m pytest -q -o cache_dir=/tmp/pytest --tb=short
manage shell -c 'from app_tests.installations import check_installations; check_installations()'
manage shell -c 'from sandbox.models import Sample; Sample.objects.filter(pk="demo-1").update(label="Local edit")'
manage shell -c 'from sandbox.models import Sample; Sample.objects.create(code="smoke", label="Restart probe")'
manage shell -c '
from django.contrib.auth.models import User
from sandbox.models import Sample
Sample.objects.get(pk="demo-3").delete()
User.objects.create_user(username="administrator@example.invalid", is_active=False)
'

compose down
compose up --wait --wait-timeout 120
verify_marker
manage shell -c '
from django.contrib.auth.models import User
from sandbox.models import Sample
from config.club.models import ClubProfile
ClubProfile.objects.get(pk=1, name="Music Club Smoke Test", fresh_marker=False, demo_key="")
account = User.objects.get(username="administrator@example.invalid", is_active=False)
if account.has_usable_password() or account.groups.exists() or Sample.objects.filter(pk="demo-3").exists():
    raise RuntimeError("Local restart restored deleted data or changed account access")
'
if ERROR=$(compose exec -T -e CLUB_PROJECT=club-prod web python manage.py seed_local --reset 2>&1); then
    fail 'Cross-stack reset was accepted.'
fi
[[ $ERROR == *'Environment and Compose project do not match.'* ]] || fail 'Unexpected reset failure.'
manage shell -c 'from sandbox.models import Sample; Sample.objects.get(pk="demo-1", label="Local edit")'
manage seed_local --reset
manage shell -c 'from sandbox.models import Sample; Sample.objects.get(pk="demo-1", label="Fu\u00dfball")'
verify_marker
