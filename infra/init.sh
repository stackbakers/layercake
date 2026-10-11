#!/bin/sh
set -eu

synchronize_env() {
    env_tmp=$(mktemp .env.tmp.XXXXXX)
    trap 'rm -f "$env_tmp"' EXIT HUP INT TERM
    awk -v name="$project_name" '
        /^COMPOSE_PROJECT_NAME=/ { if (!written++) print "COMPOSE_PROJECT_NAME=" name; next }
        /^COMPOSE_IMAGE_NAME=/ {
            if (!image_written++) print ($0 ~ /^COMPOSE_IMAGE_NAME=[[:space:]]*$/ ? "COMPOSE_IMAGE_NAME=" name ":latest" : $0)
            next
        }
        { print }
        END {
            if (!written) print "COMPOSE_PROJECT_NAME=" name
            if (!image_written) print "COMPOSE_IMAGE_NAME=" name ":latest"
        }
    ' .env > "$env_tmp"
    cat "$env_tmp" > .env
    rm -f "$env_tmp"
    trap - EXIT HUP INT TERM
}

synchronize_service() {
    old_service=$(sed -n 's/.*"service": "\([a-z0-9][a-z0-9_-]*\)".*/\1/p' .devcontainer/devcontainer.json)
    if [ -z "$old_service" ]; then
        printf 'Service in .devcontainer/devcontainer.json nicht gefunden.\n' >&2
        exit 1
    fi
    config_tmp=$(mktemp)
    trap 'rm -f "$config_tmp"' EXIT HUP INT TERM
    sed "s/^  $old_service:\$/  $project_name:/" docker-compose.yml > "$config_tmp"
    cat "$config_tmp" > docker-compose.yml
    sed -e "s/\"$old_service\"/\"$project_name\"/g" \
        -e "s/^  \"name\": \"[^\"]*\",/  \"name\": \"$project_name\",/" \
        .devcontainer/devcontainer.json > "$config_tmp"
    cat "$config_tmp" > .devcontainer/devcontainer.json
    rm -f "$config_tmp"
    trap - EXIT HUP INT TERM
}

if [ "${1:-}" = --ensure ] && [ -f .env ] &&
    awk -F= '/^COMPOSE_PROJECT_NAME=/ { if ($2 ~ /^[a-z0-9][a-z0-9_-]*$/) found = 1 } END { exit !found }' .env; then
    project_name=$(sed -n 's/^COMPOSE_PROJECT_NAME=//p' .env)
    synchronize_env
    synchronize_service
    exit 0
fi

project_root=$(git rev-parse --show-toplevel 2>/dev/null || pwd)
suggestion=$(basename "$project_root")
while :; do
    printf 'Projekt- und Containername (Vorschlag: %s; Eingabe erforderlich): ' "$suggestion"
    if ! IFS= read -r project_name; then
        printf '\nKein Name eingegeben. Initialisierung abgebrochen.\n' >&2
        exit 1
    fi
    case "$project_name" in
        ''|[!a-z0-9]*|*[!a-z0-9_-]*)
            printf 'Name erforderlich: Kleinbuchstaben, Ziffern, Bindestriche oder Unterstriche; Beginn mit Buchstabe oder Ziffer.\n' >&2
            ;;
        *) break ;;
    esac
done

[ -f .env ] || cp .env.example .env
synchronize_env
synchronize_service
printf 'Projekt- und Containername gespeichert: %s\n' "$project_name"
