#!/bin/sh
# Host-only POSIX entrypoint. Never evaluate caller values as shell code.
set -eu
fail() { printf 'template-toolchain: %s\n' "$*" >&2; exit 1; }
usage() { fail 'Usage: make generate|release NAME=my-project [REF=v1.0.0 (required for release)] OUT=/existing/parent/new-project [SOURCE=source]'; }
[ "$#" -ge 1 ] || usage
operation=$1
shift
checkout=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
image=devenv-template:toolchain
git_dir=
git_common_dir=
ssh_agent=
ssh_known_hosts=
profile=
profile_roots=
check_internal_mount() {
    case "$1" in
        /|/tmp|/tmp/toolchain-home|/tmp/toolchain-home/*)
            fail 'Mount overlaps internal temporary toolchain data. Use a separate subdirectory.' ;;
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
                    fail 'SSH sources require a running SSH agent with a valid SSH_AUTH_SOCK'
                ssh_agent_parent=$(CDPATH= cd -- "$(dirname -- "$SSH_AUTH_SOCK")" && pwd -P)
                ssh_agent=$ssh_agent_parent/$(basename -- "$SSH_AUTH_SOCK")
                [ -n "${HOME:-}" ] && [ -f "$HOME/.ssh/known_hosts" ] && [ -r "$HOME/.ssh/known_hosts" ] ||
                    fail 'SSH sources require a readable $HOME/.ssh/known_hosts. Verify and accept the host key on the host first.'
                ssh_hosts_parent=$(CDPATH= cd -- "$HOME/.ssh" && pwd -P)
                ssh_known_hosts=$ssh_hosts_parent/known_hosts
}
# Determine which host mounts and credentials the explicit URL needs.
# file:// escapes are decoded without requiring host Git or Python.
classify_source() {
    location=$1
    transport=local
    case "$location" in
        file:///*|file://localhost/*)
            location=${location#file://}
            location=${location#localhost}
            location=$(printf '%s\n' "$location" | LC_ALL=C awk '
                function hex(character) { return index("0123456789abcdef", tolower(character)) - 1 }
                {
                    for (i = 1; i <= length($0); i++) {
                        character = substr($0, i, 1)
                        if (character == "?" || character == "#") exit 1
                        if (character == "%") {
                            hi = hex(substr($0, i + 1, 1))
                            lo = hex(substr($0, i + 2, 1))
                            if (i + 2 > length($0) || hi < 0 || lo < 0 || 16 * hi + lo < 32) exit 1
                            character = sprintf("%c", 16 * hi + lo)
                            i += 2
                        }
                        printf "%s", character
                    }
                }') || fail 'Invalid local file:// path'
            ;;
        /*|./*|../*) ;;
        '~/'*)
            [ -n "${HOME:-}" ] || fail 'Git sources starting with ~ require HOME'
            location=$HOME${location#'~'}
            ;;
        ssh://*|git+ssh://*|ssh+git://*) transport=ssh ;;
        http://*|https://*|git://*) transport=remote ;;
        *://*) fail 'Unknown Git source protocol' ;;
        *)
            case "${location%%/*}" in
                *:*)
                    printf '%s\n' "$location" | LC_ALL=C grep -Eq                         '^([[:alnum:]_.][[:alnum:]_.-]*@)?([[:alnum:]_.][[:alnum:]_.-]*|\[[[:alnum:]:.%_-]+\]):[^:].*$' ||
                        fail 'Invalid SCP address or unknown Git source protocol'
                    transport=ssh
                    ;;
            esac
            ;;
    esac
}
# Keep local roots and Git metadata at their original absolute paths so
# references in pinned manifests still resolve after the toolchain exits.
append_profile_root() {
    root=$(CDPATH= cd -- "$1" && pwd -P) || fail "Local profile source is missing: $1"
    check_internal_mount "$root"
    case "$root" in *'
'*) fail 'Source paths cannot contain newlines' ;; esac
    profile_roots=${profile_roots:+$profile_roots'
'}$root
    if [ -f "$root/.git" ]; then
        pointer=
        IFS= read -r pointer < "$root/.git" || [ -n "$pointer" ]
        case "$pointer" in
            'gitdir: '*) metadata=$(resolve_git_path "$root" "${pointer#gitdir: }") ||
                fail 'Git metadata for the profile source is missing' ;;
            *) fail 'Invalid .git pointer file in the profile source' ;;
        esac
        check_internal_mount "$metadata"
        profile_roots="$profile_roots
$metadata"
        if [ -f "$metadata/commondir" ]; then
            common=
            IFS= read -r common < "$metadata/commondir" || [ -n "$common" ]
            common=$(resolve_git_path "$metadata" "$common") ||
                fail 'Shared metadata for the profile source is missing'
            check_internal_mount "$common"
            profile_roots="$profile_roots
$common"
        fi
    fi
}

case "$operation" in
    generate|release)
        case "${VARIANT:-debian}" in debian|alpine) ;; *) fail 'Unknown VARIANT; choose debian or alpine' ;; esac
        [ -n "${NAME:-}" ] && [ -n "${OUT:-}" ] || usage
        [ "$operation" = generate ] || [ -n "${REF:-}" ] || usage
        # Make assignments can retain a literal tilde. Expand only the current
        # user's home prefix; never evaluate caller input as shell code.
        case "$OUT" in
            '~'|'~/'*)
                [ -n "${HOME:-}" ] || fail 'OUT starting with ~ requires HOME'
                OUT=$HOME${OUT#'~'}
                ;;
        esac
        classify_source "${SOURCE:-$checkout}"
        source=$location
        local_source=
        case "$transport" in
            local) source=$(CDPATH= cd -- "$source" && pwd -P) || fail 'Local source is missing'; local_source=$source ;;
            ssh) prepare_ssh ;;
        esac
        if [ -n "${PROFILE:-}" ]; then
            [ "$operation" = generate ] || fail 'PROFILE applies only to make generate'
            profile_source=${PROFILE%%#*}
            case "$PROFILE" in
                *\#*) profile_suffix=#${PROFILE#*#} ;;
                *) profile_suffix= ;;
            esac
            classify_source "$profile_source"
            profile_source=$location
            case "$transport" in
                ssh) prepare_ssh ;;
                local)
                    append_profile_root "$profile_source"
                    profile_source=$root
                    case "$root" in
                        *'#'*) profile_source=file://$(printf '%s' "$root" |
                            sed -e 's/%/%25/g' -e 's/#/%23/g' -e 's/?/%3F/g') ;;
                    esac
                    ;;
            esac
            profile=$profile_source$profile_suffix
        fi
        case "${PROFILE_SSH:-}" in
            1) prepare_ssh ;;
            0|'') ;;
            *) fail 'PROFILE_SSH must be 0 or 1' ;;
        esac
        while IFS= read -r extra_root; do
            [ -z "$extra_root" ] || append_profile_root "$extra_root"
        done <<EOF
${PROFILE_ROOTS:-}
EOF
        if [ -n "$local_source" ]; then
            if [ -f "$source/.git" ]; then
                git_pointer=
                IFS= read -r git_pointer < "$source/.git" || [ -n "$git_pointer" ]
                case "$git_pointer" in
                    'gitdir: '*) git_dir=$(resolve_git_path "$source" "${git_pointer#gitdir: }") || fail 'Git metadata is missing' ;;
                    *) fail 'Invalid .git pointer file' ;;
                esac
            elif [ -d "$source/.git" ]; then
                git_dir=$(resolve_git_path "$source" .git)
            fi
            if [ -n "$git_dir" ]; then
                git_common_dir=$git_dir
                if [ -f "$git_dir/commondir" ]; then
                    common_pointer=
                    IFS= read -r common_pointer < "$git_dir/commondir" || [ -n "$common_pointer" ]
                    git_common_dir=$(resolve_git_path "$git_dir" "$common_pointer") || fail 'Shared Git metadata is missing'
                fi
            fi
        fi
        [ ! -L "$OUT" ] || fail "Destination is a symlink: $OUT"
        if [ -e "$OUT" ]; then
            [ -d "$OUT" ] || fail "Destination is not a directory: $OUT"
            for entry in "$OUT"/* "$OUT"/.[!.]* "$OUT"/..?*; do
                [ ! -e "$entry" ] && [ ! -L "$entry" ] || fail "Destination is not empty: $OUT. Choose an empty or new directory."
            done
        fi
        output_parent=$(CDPATH= cd -- "$(dirname -- "$OUT")" && pwd -P) || fail 'Output parent directory is missing'
        for internal_mount in ${local_source:+"$local_source"} ${git_dir:+"$git_dir"} ${git_common_dir:+"$git_common_dir"}; do
            check_internal_mount "$internal_mount"
        done
        [ "$output_parent" != / ] || fail 'Output directory overlaps the source or checkout'
        output_name=$(basename -- "$OUT")
        case "$output_name" in .|..|/) fail 'Specify a new output directory' ;; esac
        output=$output_parent/$output_name
        check_internal_mount "$output"
        # Reject both directions: an ancestor RW mount can expose a source,
        # while a child RW mount can overwrite part of a readonly source.
        for protected in "$checkout" ${local_source:+"$local_source"} ${git_dir:+"$git_dir"} ${git_common_dir:+"$git_common_dir"}; do
            [ "$protected" != / ] || fail 'Output directory overlaps the source or checkout'
            case "$output/" in "$protected/"*) fail 'Output directory overlaps the source or checkout' ;; esac
            case "$protected/" in "$output/"*) fail 'Output directory overlaps the source or checkout' ;; esac
        done
        while IFS= read -r protected; do
            [ -n "$protected" ] || continue
            case "$output/" in "$protected/"*) fail 'Output directory overlaps the profile source' ;; esac
            case "$protected/" in "$output/"*) fail 'Output directory overlaps the profile source' ;; esac
        done <<EOF
$profile_roots
EOF
        ;;
    bootstrap|check|test|test-plain|run) ;;
    *) fail "Unknown operation: $operation" ;;
esac

if [ "$operation" = bootstrap ]; then
    case "$#" in
        0) ;;
        2) [ "$1" = --iidfile ] && [ -n "$2" ] || fail 'Expected bootstrap [--iidfile FILE]' ;;
        *) fail 'Expected bootstrap [--iidfile FILE]' ;;
    esac
    exec docker build --file "$checkout/tools/toolchain.Dockerfile" --tag "$image" "$@" "$checkout"
fi
# Keep the public bootstrap tag while using this build's image for the run.
iid_dir=$(mktemp -d)
trap 'rm -f -- "$iid_dir/image"; rmdir -- "$iid_dir"' EXIT
docker build --file "$checkout/tools/toolchain.Dockerfile" --tag "$image" --iidfile "$iid_dir/image" "$checkout"
image=$(cat -- "$iid_dir/image")
[ -n "$image" ] || fail 'Docker build did not record an image ID'
rm -f -- "$iid_dir/image"
rmdir -- "$iid_dir"
trap - EXIT
# Docker --mount uses CSV. Quote fields and double embedded quotes so commas,
# spaces, dollar signs and quotes remain literal path characters.
mount_spec() {
    escaped=$(printf '%s' "$1" | sed 's/"/""/g')
    target=$(printf '%s' "${3:-$1}" | sed 's/"/""/g')
    printf 'type=bind,"source=%s","target=%s"%s' "$escaped" "$target" "$2"
}

case "$operation" in
    generate|release)
        set -- python "$checkout/tools/template-release.py" "$operation" \
            --source "$source" --ref "${REF:-}" --project-name "$NAME" --output "$output"
        if [ -n "${VARIANT:-}" ]; then set -- "$@" --variant "$VARIANT"; fi
        if [ -n "$profile" ]; then set -- "$@" --profile "$profile"; fi
        ;;
    check|test|test-plain) set -- make --no-print-directory -f tools/toolchain-checks.mk "$operation" ;;
    run) [ "$#" -gt 0 ] || fail 'run requires a command' ;;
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
    mkdir -p -- "$output"
    set -- --mount "$(mount_spec "$output" '')" "$@"
    mounted="$checkout
$local_source
$git_dir
$git_common_dir"
    while IFS= read -r profile_root; do
        [ -n "$profile_root" ] || continue
        case "
$mounted
" in *"
$profile_root
"*) continue ;; esac
        set -- --mount "$(mount_spec "$profile_root" ',readonly')" "$@"
        mounted="$mounted
$profile_root"
    done <<EOF
$profile_roots
EOF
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
