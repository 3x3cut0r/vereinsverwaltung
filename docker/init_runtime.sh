#!/usr/bin/env bash
# The official image sources non-executable init scripts. Keep variables in a subshell.
(
    set -euo pipefail
    export LC_ALL=C
    shopt -u nocasematch
    if [[ ! ${POSTGRES_DB-} =~ ^([a-z][a-z0-9]{0,30})_(dev|prod)$ || ${BASH_REMATCH[1]} == pg ]]; then
        printf 'Unexpected database name.\n' >&2
        exit 1
    fi
    SECRET_FILE="/run/secrets/${BASH_REMATCH[2]}_db_password"
    PSQL=(psql -X --set=ON_ERROR_STOP=1 --username postgres --dbname "$POSTGRES_DB")
    "${PSQL[@]}" -c "CREATE ROLE $POSTGRES_DB LOGIN; ALTER DATABASE $POSTGRES_DB OWNER TO $POSTGRES_DB;"
    # psql hashes the password client-side; never embed plaintext in SQL or arguments.
    printf '%s\n%s\n' "$(<"$SECRET_FILE")" "$(<"$SECRET_FILE")" | "${PSQL[@]}" -c "\\password $POSTGRES_DB"
)
