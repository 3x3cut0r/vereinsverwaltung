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
    if ! compose down -v; then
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
ADDRESS=$(compose port web 8000)
[[ $ADDRESS =~ ^127\.0\.0\.1:[1-9][0-9]{0,4}$ ]] || fail 'Expected a published loopback port.'
BODY=$(curl -q --noproxy '*' --fail --silent --show-error --max-time 10 "http://$ADDRESS/")
[[ $BODY == *DEV* && $BODY == *demo-3* ]] || fail 'Expected DEV and seeded samples.'

manage makemigrations --check --dry-run
manage migrate --check
manage shell -c 'from sandbox.models import Sample; Sample.objects.filter(pk="demo-1").update(label="Local edit")'
manage shell -c 'from sandbox.models import Sample; Sample.objects.create(code="smoke", label="Restart probe")'

compose down
compose up --wait --wait-timeout 120
verify_marker
manage shell -c 'from sandbox.models import Sample; Sample.objects.get(pk="demo-1", label="Local edit")'
manage seed_local --reset
manage shell -c 'from sandbox.models import Sample; Sample.objects.get(pk="demo-1", label="Fu\u00dfball")'
verify_marker
