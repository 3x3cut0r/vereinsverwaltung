#!/usr/bin/env bash
set -euo pipefail

if [[ $OSTYPE == darwin* ]] && ! command -v docker >/dev/null 2>&1; then
    export PATH="$PATH:/Applications/Docker.app/Contents/Resources/bin:$HOME/.docker/bin"
fi
command -v docker >/dev/null 2>&1 || { printf 'Docker with Compose is required.\n' >&2; exit 1; }
if [[ -n ${DOCKER_CONTEXT:-} || -z ${DOCKER_HOST:-} ]]; then
    CONTEXT=${DOCKER_CONTEXT:-$(docker context show)}
    ENDPOINT=$(docker context inspect --format '{{.Endpoints.docker.Host}}' -- "$CONTEXT")
else
    ENDPOINT=$DOCKER_HOST
fi
if [[ $ENDPOINT != unix:///* ]]; then
    printf 'A local Docker Unix socket is required.\n' >&2
    exit 1
fi

PROJECT=club-local
if [[ ${1:-} =~ ^club-smoke-[0-9]+-[0-9]+$ ]]; then
    PROJECT=$1
    shift
fi

DOCKER=(env -i PATH="$PATH" HOME="$HOME" DOCKER_CONFIG="${DOCKER_CONFIG:-$HOME/.docker}"
    DOCKER_HOST="$ENDPOINT" LOCAL_PORT="${LOCAL_PORT:-8000}" docker)
if [[ ${1:-} == up ]]; then
    # Older engines may expose loopback bindings to other hosts on the same LAN.
    VERSION=$("${DOCKER[@]}" version --format '{{.Server.Version}}')
    if [[ ! $VERSION =~ ^[0-9]+\. ]] || (( ${VERSION%%.*} < 28 )); then
        printf 'Docker Engine 28 or newer is required for loopback isolation.\n' >&2
        exit 1
    fi
fi

exec "${DOCKER[@]}" compose --env-file /dev/null -p "$PROJECT" -f compose.yaml -f compose.local.yaml "$@"
