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
git_dir=
git_common_dir=
ssh_agent=
ssh_known_hosts=
check_internal_mount() {
    case "$1" in
        /|/tmp|/tmp/toolchain-home|/tmp/toolchain-home/*)
            fail 'Mount überlappt interne temporäre Toolchain-Daten; separaten Unterordner verwenden' ;;
    esac
}
check_internal_mount "$checkout"
resolve_git_path() {
    case "$2" in
        /*) metadata_path=$2 ;;
        *) metadata_path=$1/$2 ;;
    esac
    (CDPATH= cd -- "$metadata_path" && pwd -P)
}
prepare_ssh() {
                [ -n "${SSH_AUTH_SOCK:-}" ] && [ -S "$SSH_AUTH_SOCK" ] ||
                    fail 'SSH-Quelle benötigt einen laufenden SSH-Agenten mit gültigem SSH_AUTH_SOCK'
                ssh_agent_parent=$(CDPATH= cd -- "$(dirname -- "$SSH_AUTH_SOCK")" && pwd -P)
                ssh_agent=$ssh_agent_parent/$(basename -- "$SSH_AUTH_SOCK")
                [ -n "${HOME:-}" ] && [ -f "$HOME/.ssh/known_hosts" ] && [ -r "$HOME/.ssh/known_hosts" ] ||
                    fail 'SSH-Quelle benötigt eine lesbare $HOME/.ssh/known_hosts; Host-Schlüssel zuerst auf dem Host prüfen und bestätigen'
                ssh_hosts_parent=$(CDPATH= cd -- "$HOME/.ssh" && pwd -P)
                ssh_known_hosts=$ssh_hosts_parent/known_hosts
}
case "$operation" in
    generate|release)
        case "${VARIANT:-debian}" in debian|alpine) ;; custom) [ -n "${CUSTOM_IMAGE:-}" ] || fail 'Custom requires CUSTOM_IMAGE' ;; *) fail 'Unknown VARIANT; choose debian, alpine or custom' ;; esac
        [ -n "${NAME:-}" ] && [ -n "${REF:-}" ] && [ -n "${OUT:-}" ] || usage
        # Make assignments can retain a literal tilde. Expand only the current
        # user's home prefix; never evaluate caller input as shell code.
        case "$OUT" in
            '~'|'~/'*)
                [ -n "${HOME:-}" ] || fail 'OUT mit ~ benötigt HOME'
                OUT=$HOME${OUT#'~'}
                ;;
        esac
        source=${SOURCE:-$checkout}
        # A URL is passed intact to Git; local sources must already exist.
        case "$source" in
            *://*|*@*:*) local_source= ;;
            *) source=$(CDPATH= cd -- "$source" && pwd -P) || fail 'Lokale Quelle fehlt'; local_source=$source ;;
        esac
        case "$source" in
            ssh://*|git+ssh://*|*@*:*) prepare_ssh ;;
        esac
        if [ -n "$local_source" ]; then
            if [ -f "$source/.git" ]; then
                git_pointer=
                IFS= read -r git_pointer < "$source/.git" || [ -n "$git_pointer" ]
                case "$git_pointer" in
                    'gitdir: '*) git_dir=$(resolve_git_path "$source" "${git_pointer#gitdir: }") || fail 'Git-Metadaten fehlen' ;;
                    *) fail 'Ungültige .git-Verweisdatei' ;;
                esac
            elif [ -d "$source/.git" ]; then
                git_dir=$(resolve_git_path "$source" .git)
            fi
            if [ -n "$git_dir" ]; then
                git_common_dir=$git_dir
                if [ -f "$git_dir/commondir" ]; then
                    common_pointer=
                    IFS= read -r common_pointer < "$git_dir/commondir" || [ -n "$common_pointer" ]
                    git_common_dir=$(resolve_git_path "$git_dir" "$common_pointer") || fail 'Gemeinsame Git-Metadaten fehlen'
                fi
            fi
        fi
        [ ! -L "$OUT" ] || fail "Ziel ist ein Symlink: $OUT"
        if [ -e "$OUT" ]; then
            [ -d "$OUT" ] || fail "Ziel ist kein Verzeichnis: $OUT"
            for entry in "$OUT"/* "$OUT"/.[!.]* "$OUT"/..?*; do
                [ ! -e "$entry" ] && [ ! -L "$entry" ] || fail "Zielverzeichnis ist nicht leer: $OUT; leeren oder neuen Zielordner wählen"
            done
        fi
        output_parent=$(CDPATH= cd -- "$(dirname -- "$OUT")" && pwd -P) || fail 'Ausgabeparent fehlt'
        for internal_mount in ${local_source:+"$local_source"} ${git_dir:+"$git_dir"} ${git_common_dir:+"$git_common_dir"}; do
            check_internal_mount "$internal_mount"
        done
        [ "$output_parent" != / ] || fail 'Zielordner überlappt Quelle oder Checkout'
        output_name=$(basename -- "$OUT")
        case "$output_name" in .|..|/) fail 'Neuen Ausgabeordner angeben' ;; esac
        output=$output_parent/$output_name
        check_internal_mount "$output"
        # Reject both directions: an ancestor RW mount can expose a source,
        # while a child RW mount can overwrite part of a readonly source.
        for protected in "$checkout" ${local_source:+"$local_source"} ${git_dir:+"$git_dir"} ${git_common_dir:+"$git_common_dir"}; do
            [ "$protected" != / ] || fail 'Zielordner überlappt Quelle oder Checkout'
            case "$output/" in "$protected/"*) fail 'Zielordner überlappt Quelle oder Checkout' ;; esac
            case "$protected/" in "$output/"*) fail 'Zielordner überlappt Quelle oder Checkout' ;; esac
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
    target=$(printf '%s' "${3:-$1}" | sed 's/"/""/g')
    printf 'type=bind,"source=%s","target=%s"%s' "$escaped" "$target" "$2"
}
if { [ "$operation" = generate ] || [ "$operation" = release ]; } && [ -n "${COMPONENTS:-}" ]; then
    [ -f "$COMPONENTS" ] || fail 'COMPONENTS JSON file missing'
    case "$COMPONENTS" in /*) ;; *) fail 'COMPONENTS must be an absolute JSON path' ;; esac
    component_transport=$(docker run --rm --user "$(id -u):$(id -g)" \
        --mount "$(mount_spec "$COMPONENTS" ',readonly' /component-selections.json)" \
        "$image" python -c 'import json,re
try:
    selections=json.load(open("/component-selections.json"))
    sources=[item["source"] for item in selections]
    assert all(isinstance(source,str) for source in sources)
    print("ssh" if any((source.startswith(("ssh://","git+ssh://")) or re.match(r"^[^/@:\s]+@[^/:\s]+:",source)) for source in sources) else "plain")
except Exception:
    raise SystemExit("Invalid COMPONENTS selection")') || fail 'Component transport validation failed'
    case "$component_transport" in ssh) [ -n "$ssh_agent" ] || prepare_ssh ;; plain) ;; *) fail 'Invalid component transport result' ;; esac
fi
case "$operation" in
    generate|release)
        set -- python "$checkout/tools/template-release.py" "$operation" \
            --source "$source" --ref "$REF" --project-name "$NAME" --output "$output"
        if [ -n "${VARIANT:-}" ]; then set -- "$@" --variant "$VARIANT"; fi
        if [ -n "${CUSTOM_IMAGE:-}" ]; then set -- "$@" --custom-image "$CUSTOM_IMAGE"; fi
        if [ -n "${COMPONENTS:-}" ]; then
            # Component sources are mounted readonly below from an explicit JSON file.
            set -- "$@" --components "$COMPONENTS"
        fi
        ;;
    check|test|test-plain) set -- make --no-print-directory -f tools/toolchain-checks.mk "$operation" ;;
    run) [ "$#" -gt 0 ] || fail 'run benötigt einen Befehl' ;;
esac
# Prepend options without joining command arguments into shell text.
set -- "$image" "$@"
set -- --rm --init --user "$(id -u):$(id -g)" \
    --env HOME=/tmp/toolchain-home --env TMPDIR=/tmp \
    --env PYTHONDONTWRITEBYTECODE=1 --workdir "$checkout" \
    --mount "$(mount_spec "$checkout" ',readonly')" "$@"
if [ "$operation" = generate ] || [ "$operation" = release ]; then
    if [ -n "$ssh_agent" ]; then
        set -- --mount "$(mount_spec "$ssh_agent" ',readonly' /run/host-ssh-agent)" \
            --mount "$(mount_spec "$ssh_known_hosts" ',readonly' /run/host-ssh-known-hosts)" \
            --env SSH_AUTH_SOCK=/run/host-ssh-agent \
            --env 'GIT_SSH_COMMAND=ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile=/run/host-ssh-known-hosts' "$@"
    fi
    if [ -n "${COMPONENTS:-}" ]; then
        [ -f "$COMPONENTS" ] || fail 'COMPONENTS JSON file missing'
        set -- --mount "$(mount_spec "$COMPONENTS" ',readonly')" "$@"
        # Explicit common parent for local component sources, mounted readonly.
        # Remote Git sources need no component mount.
        if [ -n "${COMPONENT_ROOT:-}" ]; then
            set -- --mount "$(mount_spec "$COMPONENT_ROOT" ',readonly')" "$@"
        fi
    fi
    mkdir -p -- "$output"
    set -- --mount "$(mount_spec "$output" '')" "$@"
    if [ -n "$local_source" ]; then
        if [ "$local_source" != "$checkout" ]; then
            set -- --mount "$(mount_spec "$local_source" ',readonly')" "$@"
        fi
        # Linked worktrees and separate Git directories can keep metadata outside
        # the source. Preserve their absolute paths without requiring host Git.
        for metadata in ${git_common_dir:+"$git_common_dir"} ${git_dir:+"$git_dir"}; do
            case "$metadata/" in "$checkout/"*|"$local_source/"*) continue ;; esac
            if [ "$metadata" = "$git_dir" ] && [ "$git_dir" != "$git_common_dir" ]; then
                case "$git_dir/" in "$git_common_dir/"*) continue ;; esac
            fi
            # Equal gitdir/common-dir needs only one mount.
            set -- --mount "$(mount_spec "$metadata" ',readonly')" "$@"
            [ "$git_dir" != "$git_common_dir" ] || break
        done
        set -- --env GIT_CONFIG_COUNT=1 --env GIT_CONFIG_KEY_0=safe.directory \
            --env "GIT_CONFIG_VALUE_0=$local_source" "$@"
    fi
fi
exec docker run "$@"
