#!/bin/sh
# In-guest boundary harness for abrupt-restart acceptance.
#
# The harness proves a CONFIRMED barrier at the selected import boundary:
#
#   1. it captures the job id DUPLICABLY and early (from the persistent
#      state database) so recovery/verification has it even when the
#      import is interrupted before the CLI can print its JSON result,
#   2. it watches for the boundary using a snapshot diff, so only files NEW
#      to this import count (pre-existing archive content never does),
#   3. on detection it STOPS the import (SIGSTOP) and CONFIRMS the stopped
#      state from /proc; only then does it write the marker, which carries
#      the confirmation token (`held`), or `exited` for local-commit,
#   4. it keeps holding - the controller kills the whole VM.
#
# If the import already exited when the boundary is detected (or the stop
# cannot be confirmed), the harness writes NO acceptable marker: it records
# an `.unconfirmed` note and exits non-zero, so the controller rejects the
# observation instead of accepting a run that was never really interrupted.
#
# Usage (normally started in the background by the suite):
#   powerloss-harness.sh <run-id> <boundary> <source> <marker-dir> \
#                        <target-dir> <log> -- <mdma> <args...>
set -eu

run_id=$1; shift
boundary=$1; shift
source_dir=$1; shift
marker_dir=$1; shift
target_dir=$1; shift
log=$1; shift
[ "${1:-}" = "--" ] && shift

[ -n "$run_id" ] || { echo "harness: run id required" >&2; exit 2; }
[ -n "$source_dir" ] || { echo "harness: source directory required" >&2; exit 2; }
case "$boundary" in
    publication|target-receipt|local-commit) ;;
    *) echo "harness: unknown boundary '$boundary'" >&2; exit 2 ;;
esac

state_db=${MDMA_STATE_DB:-}
if [ -z "$state_db" ]; then
    if [ -n "${XDG_STATE_HOME:-}" ]; then
        state_db="$XDG_STATE_HOME/mdma/state.sqlite3"
    else
        state_db="$HOME/.local/state/mdma/state.sqlite3"
    fi
fi

work="$marker_dir/$run_id.work"
rm -rf "$marker_dir/$run_id" "$marker_dir/$run_id.work"
mkdir -p "$marker_dir/$run_id" "$work"

write_marker() {
    # $1 = boundary, $2 = confirmation token, $3 = detail
    printf '%s\n%s\n%s\n' "$run_id" "$2" "$3" > "$marker_dir/$run_id/$1"
}

reject_unconfirmed() {
    printf '%s\n%s\n' "$run_id" "$1" > "$marker_dir/$run_id/$boundary.unconfirmed"
    echo "harness: boundary '$boundary' not confirmed: $1" >&2
    exit 6
}

# --- durable job id ---------------------------------------------------------

latest_job_id() {
    [ -f "$state_db" ] || return 1
    command -v python3 >/dev/null 2>&1 || return 1
    python3 - "$state_db" <<'PY' 2>/dev/null
import sqlite3, sys
try:
    connection = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True, timeout=5)
except sqlite3.Error:
    sys.exit(1)
try:
    row = connection.execute(
        "SELECT job_id FROM jobs ORDER BY created_at DESC, rowid DESC LIMIT 1"
    ).fetchone()
finally:
    connection.close()
if row:
    print(row[0])
PY
}

db_scalar() {
    # $1 = SQL with a single parameter, $2 = parameter value.
    [ -f "$state_db" ] || return 1
    command -v python3 >/dev/null 2>&1 || return 1
    python3 - "$state_db" "$1" "$2" <<'PY' 2>/dev/null
import sqlite3, sys
path, sql, parameter = sys.argv[1], sys.argv[2], sys.argv[3]
try:
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    row = connection.execute(sql, (parameter,)).fetchone()
    connection.close()
except sqlite3.Error:
    sys.exit(1)
print("" if not row or row[0] is None else row[0])
PY
}

receipted_groups() {
    id=$(cat "$marker_dir/$run_id/job-id" 2>/dev/null || echo "")
    [ -n "$id" ] || return 1
    db_scalar "SELECT COUNT(*) FROM groups WHERE job_id=? AND (receipt_path IS NOT NULL OR state='confirmed')" "$id"
}

job_status() {
    id=$(cat "$marker_dir/$run_id/job-id" 2>/dev/null || echo "")
    [ -n "$id" ] || return 1
    db_scalar "SELECT status FROM jobs WHERE job_id=?" "$id"
}

job_before=$(latest_job_id || true)
rm -f "$marker_dir/$run_id/job-id"

capture_job_id() {
    # Writes the job id as soon as a NEW job exists - long before the CLI
    # prints its JSON result at the end of the import.
    [ -f "$marker_dir/$run_id/job-id" ] && return 0
    id=$(latest_job_id || true)
    if [ -n "$id" ] && [ "$id" != "$job_before" ]; then
        printf '%s\n' "$id" > "$marker_dir/$run_id/job-id"
        return 0
    fi
    return 1
}

# --- confirmed barrier ------------------------------------------------------

process_state() {
    # State field of /proc/<pid>/stat (after the comm field, which may
    # contain spaces and parentheses).
    [ -r "/proc/$1/stat" ] || return 1
    sed 's/^[^)]*) //' "/proc/$1/stat" | cut -d' ' -f1
}

confirm_stop() {
    # SIGSTOP the import and CONFIRM the stopped state; return non-zero
    # when the process is already gone or the stop cannot be confirmed.
    pid=$1
    kill -0 "$pid" 2>/dev/null || return 1
    kill -STOP "$pid" 2>/dev/null || return 1
    attempts=0
    while [ "$attempts" -lt 20 ]; do
        state=$(process_state "$pid" 2>/dev/null || echo "")
        [ "$state" = "T" ] && return 0
        sleep 0.05
        attempts=$((attempts + 1))
    done
    return 1
}

hold_forever() {
    limit=${MDMA_HARNESS_HOLD_SECONDS:-3600}
    elapsed=0
    while [ "$elapsed" -lt "$limit" ]; do
        sleep 1
        elapsed=$((elapsed + 1))
    done
    echo "harness: hold timeout reached without an external interruption" >&2
    exit 3
}

# --- boundary detection -----------------------------------------------------

list_media() {
    find "$1" -type f -not -path '*/.mdma/*' 2>/dev/null | sort
}

list_receipts() {
    find "$1/.mdma/receipts" -type f 2>/dev/null | sort
}

list_media "$target_dir" > "$work/pre-media.txt"
list_receipts "$target_dir" > "$work/pre-receipts.txt"

new_since_snapshot() {
    # $1 = snapshot file, $2 = dir, $3 = media|receipts
    case "$3" in
        media) list_media "$2" > "$work/now.txt" ;;
        receipts) list_receipts "$2" > "$work/now.txt" ;;
    esac
    comm -13 "$1" "$work/now.txt" | head -n 1
}

watch_timeout=${MDMA_HARNESS_WATCH_SECONDS:-600}
watch_elapsed=0

"$@" < /dev/null > "$log" 2>&1 &
import_pid=$!

while :; do
    capture_job_id || true
    watch_elapsed=$((watch_elapsed + 1))
    if [ "$watch_elapsed" -gt "$watch_timeout" ]; then
        echo "harness: boundary '$boundary' not reached within ${watch_timeout}s" >&2
        kill "$import_pid" 2>/dev/null || true
        exit 4
    fi

    case "$boundary" in
        publication)
            found=$(new_since_snapshot "$work/pre-media.txt" "$target_dir" media)
            if [ -n "$found" ]; then
                confirm_stop "$import_pid" || reject_unconfirmed \
                    "import was not running at the publication boundary"
                # A publication marker is only valid while the receipt/commit
                # phase has NOT started: otherwise the boundary was already
                # passed and the run cannot prove a publication interrupt.
                receipted=$(receipted_groups 2>/dev/null || echo unreadable)
                [ -n "$receipted" ] || receipted=unreadable
                if [ "$receipted" = "unreadable" ]; then
                    reject_unconfirmed \
                        "receipt/commit state is not verifiable for this run"
                fi
                if [ "$receipted" != "0" ]; then
                    reject_unconfirmed \
                        "$receipted group(s) already receipted/committed: the \
publication boundary was already passed"
                fi
                write_marker publication held "new media file: $found"
                hold_forever
            fi
            ;;
        target-receipt)
            found=$(new_since_snapshot "$work/pre-receipts.txt" "$target_dir" receipts)
            if [ -n "$found" ]; then
                confirm_stop "$import_pid" || reject_unconfirmed \
                    "import was not running at the target-receipt boundary"
                receipted=$(receipted_groups 2>/dev/null || echo unreadable)
                [ -n "$receipted" ] || receipted=unreadable
                if [ "$receipted" = "unreadable" ]; then
                    reject_unconfirmed \
                        "receipt state is not verifiable for this run"
                fi
                if [ "$receipted" = "0" ]; then
                    reject_unconfirmed \
                        "no receipt recorded yet: the target-receipt boundary \
was not reached"
                fi
                status=$(job_status 2>/dev/null || echo unreadable)
                if [ "$status" = "completed" ]; then
                    reject_unconfirmed \
                        "the job already completed locally: the target-receipt \
boundary was already passed"
                fi
                write_marker target-receipt held "new receipt: $found"
                hold_forever
            fi
            ;;
        local-commit)
            if ! kill -0 "$import_pid" 2>/dev/null; then
                capture_job_id || true
                set +e
                wait "$import_pid"
                rc=$?
                set -e
                printf '%s\n' "$rc" > "$log.exit"
                if [ ! -f "$marker_dir/$run_id/job-id" ]; then
                    job_id=$(grep -o '"job_id": *"[^"]*"' "$log" 2>/dev/null | tail -n 1 | sed 's/.*"\([^"]*\)"$/\1/')
                    [ -n "$job_id" ] && printf '%s\n' "$job_id" > "$marker_dir/$run_id/job-id"
                fi
                write_marker local-commit exited "import exited with rc=$rc"
                hold_forever
            fi
            ;;
    esac

    if ! kill -0 "$import_pid" 2>/dev/null; then
        echo "harness: import exited before boundary '$boundary' was observed" >&2
        set +e
        wait "$import_pid"
        set -e
        exit 5
    fi
    sleep 0.05
done
