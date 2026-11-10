#!/bin/sh
# Host-only POSIX entrypoint. Never evaluate caller values as shell code.
set -eu
fail() { printf 'template-toolchain: %s\n' "$*" >&2; exit 1; }
usage() { fail 'Aufruf: make generate|release NAME=mein-projekt REF=v1.0.0 OUT=/vorhandener/parent/neues-projekt [SOURCE=Quelle]'; }
[ "$#" -ge 1 ] || usage
operation=$1
shift
checkout=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
image=devenv-template:toolchain
case "$operation" in
    generate|release)
        [ -n "${NAME:-}" ] && [ -n "${REF:-}" ] && [ -n "${OUT:-}" ] || usage
        source=${SOURCE:-$checkout}
        # A URL is passed intact to Git; local sources must already exist.
        case "$source" in
            *://*|git@*:*) local_source= ;;
            *) source=$(CDPATH= cd -- "$source" && pwd -P) || fail 'Lokale Quelle fehlt'; local_source=$source ;;
        esac
        [ ! -e "$OUT" ] && [ ! -L "$OUT" ] || fail 'Ausgabe existiert bereits'
        output_parent=$(CDPATH= cd -- "$(dirname -- "$OUT")" && pwd -P) || fail 'Ausgabeparent fehlt'
        [ "$output_parent" != / ] || fail 'Ausgabeparent überlappt Quelle oder Checkout'
        output_name=$(basename -- "$OUT")
        case "$output_name" in .|..|/) fail 'Neuen Ausgabeordner angeben' ;; esac
        output=$output_parent/$output_name
        # Reject both directions: an ancestor RW mount can expose a source,
        # while a child RW mount can overwrite part of a readonly source.
        for protected in "$checkout" ${local_source:+"$local_source"}; do
            [ "$protected" != / ] || fail 'Ausgabeparent überlappt Quelle oder Checkout'
            case "$output_parent/" in "$protected/"*) fail 'Ausgabeparent überlappt Quelle oder Checkout' ;; esac
            case "$protected/" in "$output_parent/"*) fail 'Ausgabeparent überlappt Quelle oder Checkout' ;; esac
        done
        ;;
    bootstrap|check|test|test-plain|run) ;;
    *) fail "Unbekannte Operation: $operation" ;;
esac

docker build --file "$checkout/tools/toolchain.Dockerfile" --tag "$image" "$checkout"
[ "$operation" != bootstrap ] || exit 0
# Docker --mount uses CSV. Quote fields and double embedded quotes so commas,
# spaces, dollar signs and quotes remain literal path characters.
mount_spec() {
    escaped=$(printf '%s' "$1" | sed 's/"/""/g')
    printf 'type=bind,"source=%s","target=%s"%s' "$escaped" "$escaped" "$2"
}
case "$operation" in
    generate|release)
        set -- python "$checkout/tools/template-release.py" "$operation" \
            --source "$source" --ref "$REF" --project-name "$NAME" --output "$output"
        ;;
    check|test|test-plain) set -- make --no-print-directory -f tools/toolchain-checks.mk "$operation" ;;
    run) [ "$#" -gt 0 ] || fail 'run benötigt einen Befehl' ;;
esac
# Prepend options without joining command arguments into shell text.
set -- "$image" "$@"
set -- --rm --user "$(id -u):$(id -g)" \
    --env HOME=/tmp/toolchain-home --env TMPDIR=/tmp \
    --env PYTHONDONTWRITEBYTECODE=1 --workdir "$checkout" \
    --mount "$(mount_spec "$checkout" ',readonly')" "$@"
if [ "$operation" = generate ] || [ "$operation" = release ]; then
    set -- --mount "$(mount_spec "$output_parent" '')" "$@"
    if [ -n "$local_source" ]; then
        if [ "$local_source" != "$checkout" ]; then
            set -- --mount "$(mount_spec "$local_source" ',readonly')" "$@"
        fi
        set -- --env GIT_CONFIG_COUNT=1 --env GIT_CONFIG_KEY_0=safe.directory \
            --env "GIT_CONFIG_VALUE_0=$local_source" "$@"
    fi
fi
exec docker run "$@"
