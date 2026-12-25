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
PROJECT="tsv-smoke-$$-$RANDOM"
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

compose up --build --wait --wait-timeout 120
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
[[ $BODY == *DEV* && $BODY == *demo-3* ]] || fail 'Expected DEV and seeded samples.'
.venv-tools/bin/python tools/browser_smoke.py "$ADDRESS"

manage check
manage makemigrations --check --dry-run
manage migrate --check
compose exec -T web python -m pytest -q -o cache_dir=/tmp/pytest --tb=short
manage shell -c 'from sandbox.models import Sample; Sample.objects.filter(pk="demo-1").update(label="Local edit")'
manage shell -c 'from sandbox.models import Sample; Sample.objects.create(code="smoke", label="Restart probe")'

compose down
compose up --wait --wait-timeout 120
verify_marker
if ERROR=$(compose exec -T -e TSV_PROJECT=tsv-prod web python manage.py seed_local --reset 2>&1); then
    fail 'Cross-stack reset was accepted.'
fi
[[ $ERROR == *'Environment and Compose project do not match.'* ]] || fail 'Unexpected reset failure.'
manage shell -c 'from sandbox.models import Sample; Sample.objects.get(pk="demo-1", label="Local edit")'
manage seed_local --reset
manage shell -c 'from sandbox.models import Sample; Sample.objects.get(pk="demo-1", label="Fu\u00dfball")'
verify_marker
