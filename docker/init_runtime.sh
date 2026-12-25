#!/usr/bin/env bash
# The official image sources non-executable init scripts. Keep variables in a subshell.
(
    set -euo pipefail
    case "$POSTGRES_DB" in
        tsv_dev|tsv_prod) ;;
        *) printf 'Unexpected database name.\n' >&2; exit 1 ;;
    esac
    SECRET_FILE="/run/secrets/${POSTGRES_DB#tsv_}_db_password"
    PSQL=(psql -X --set=ON_ERROR_STOP=1 --username postgres --dbname "$POSTGRES_DB")
    "${PSQL[@]}" -c "CREATE ROLE $POSTGRES_DB LOGIN; ALTER DATABASE $POSTGRES_DB OWNER TO $POSTGRES_DB;"
    # psql hashes the password client-side; never embed plaintext in SQL or arguments.
    printf '%s\n%s\n' "$(<"$SECRET_FILE")" "$(<"$SECRET_FILE")" | "${PSQL[@]}" -c "\\password $POSTGRES_DB"
)
