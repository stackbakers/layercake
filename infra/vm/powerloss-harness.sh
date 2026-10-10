#!/bin/sh
# In-guest boundary harness for abrupt-restart acceptance.
#
# The harness proves a CONFIRMED barrier at the SELECTED PERSISTENCE
# OPERATION instead of recalling an interrupt point from timing:
#
#   1. it starts the import with the opt-in persistence barrier of the test
#      package (MDMA_PERSISTENCE_BARRIER / MDMA_PERSISTENCE_BARRIER_DIR), so
#      the import itself announces the durable result of the selected
#      operation in <barrier>/<boundary>.reached (see mdma.barriers),
#   2. it captures the job id DUPLICABLY and early (from the persistent state
#      database), so recovery/verification has it even when the import is
#      interrupted before the CLI can print its JSON result,
#   3. it STOPS the import (SIGSTOP) as soon as the operation was announced
#      and CONFIRMS the stopped state from /proc,
#   4. it VALIDATES the durable state against the selected operation and
#      REJECTS a state that belongs to a different persistence step:
#        publication    - a destination file of THIS run exists, NO target
#                         receipt of this job is persisted and NO group is
#                         committed locally,
#        target-receipt - EXACTLY ONE persisted receipt of this job has no
#                         local commit (receipt durable, local commit
#                         missing); a state without a receipt AND a state that
#                         already committed locally are both rejected,
#        local-commit   - the local journal commit is durable; the import is
#                         then released and must exit successfully,
#      so publication can never observe a state that already persisted a
#      receipt, and target-receipt can never be confused with the local
#      commit,
#   5. only then does it write the run-scoped marker carrying the confirmation
#      token (`held`, or `exited` for local-commit) and holds the guest in
#      exactly that state - the controller kills the whole VM.
#
# If the import exits before the selected operation was announced, the
# announced operation is not the selected boundary, or the durable state does
# not match that operation, the harness writes NO acceptable marker: it
# records an `.unconfirmed` note and exits non-zero, so the controller rejects
# the observation instead of accepting a run that was never really interrupted
# at that boundary.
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

run_dir="$marker_dir/$run_id"
barrier_dir="$run_dir/barrier"
work="$marker_dir/$run_id.work"
rm -rf "$run_dir" "$work"
mkdir -p "$run_dir" "$barrier_dir" "$work"

hold_seconds=${MDMA_HARNESS_HOLD_SECONDS:-3600}
watch_seconds=${MDMA_HARNESS_WATCH_SECONDS:-600}
barrier_seconds=${MDMA_HARNESS_BARRIER_SECONDS:-3600}

write_marker() {
    # $1 = boundary, $2 = confirmation token, $3 = detail
    printf '%s\n%s\n%s\n' "$run_id" "$2" "$3" > "$run_dir/$1"
    # Flush only the filesystem carrying harness evidence (not destination
    # or journal disks), including directory entries needed after restart.
    sync -f "$run_dir/$1"
}

reject_unconfirmed() {
    printf '%s\n%s\n' "$run_id" "$1" > "$run_dir/$boundary.unconfirmed"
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

job_id_of_run() {
    cat "$run_dir/job-id" 2>/dev/null || true
}

job_before=$(latest_job_id || true)

capture_job_id() {
    # Writes the job id as soon as a NEW job exists - long before the CLI
    # prints its JSON result at the end of the import.
    [ -f "$run_dir/job-id" ] && return 0
    id=$(latest_job_id || true)
    if [ -n "$id" ] && [ "$id" != "$job_before" ]; then
        printf '%s\n' "$id" > "$run_dir/job-id"
        sync -f "$run_dir/job-id"
        return 0
    fi
    return 1
}

require_job_id() {
    [ -f "$run_dir/job-id" ] || reject_unconfirmed \
        "the job id of this run is not durably recorded; the boundary state can not be verified"
}

receipted_groups() {
    # Locally committed groups of THIS job: a receipt_path is recorded inside
    # the local commit transaction only.
    id=$(job_id_of_run)
    [ -n "$id" ] || return 1
    db_scalar "SELECT COUNT(*) FROM groups WHERE job_id=? AND (receipt_path IS NOT NULL OR state='confirmed')" "$id"
}

job_status() {
    id=$(job_id_of_run)
    [ -n "$id" ] || return 1
    db_scalar "SELECT status FROM jobs WHERE job_id=?" "$id"
}

receipt_files() {
    # Persisted target receipts of THIS job. They are published BEFORE the
    # local commit, so they are the artifact that separates the receipt
    # boundary from the commit boundary.
    id=$(job_id_of_run)
    [ -n "$id" ] || return 1
    find "$target_dir/.mdma/receipts/$id" -type f -name '*.json' 2>/dev/null | wc -l | tr -d ' '
}

first_receipt() {
    id=$(job_id_of_run)
    [ -n "$id" ] || return 0
    find "$target_dir/.mdma/receipts/$id" -type f -name '*.json' 2>/dev/null | head -n 1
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
    elapsed=0
    while [ "$elapsed" -lt "$hold_seconds" ]; do
        sleep 1
        elapsed=$((elapsed + 1))
    done
    echo "harness: hold timeout reached without an external interruption" >&2
    exit 3
}

# --- synchronized barrier ---------------------------------------------------

list_media() {
    find "$1" -type f -not -path '*/.mdma/*' 2>/dev/null | sort
}

new_media_file() {
    list_media "$target_dir" > "$work/now-media.txt"
    comm -13 "$work/pre-media.txt" "$work/now-media.txt" | head -n 1
}

barrier_outcome=""
wait_for_barrier() {
    # $1 = boundary. Sets barrier_outcome to announced|exited|mismatch|timeout.
    ticks=$((watch_seconds * 20))
    elapsed=0
    while [ "$elapsed" -lt "$ticks" ]; do
        announced_file=""
        for candidate in "$barrier_dir"/*.reached; do
            [ -e "$candidate" ] || continue
            announced_file="$candidate"
            break
        done
        if [ -n "$announced_file" ]; then
            announced=$(head -n 1 "$announced_file" 2>/dev/null || echo "")
            announced_name=$(basename "$announced_file")
            if [ "$announced" = "$1" ] && [ "$announced_name" = "$1.reached" ]; then
                barrier_outcome=announced
            else
                barrier_outcome=mismatch
            fi
            return 0
        fi
        if ! kill -0 "$import_pid" 2>/dev/null; then
            barrier_outcome=exited
            return 0
        fi
        capture_job_id || true
        sleep 0.05
        elapsed=$((elapsed + 1))
    done
    barrier_outcome=timeout
    return 0
}

# --- boundary validation ----------------------------------------------------

validate_publication() {
    # Publication is proven by a NEW destination file of this run AND by the
    # ABSENCE of any target receipt and any local commit: a persisted receipt -
    # even without a local commit - means this boundary was already passed.
    published_file=$(new_media_file)
    [ -n "$published_file" ] || reject_unconfirmed \
        "no destination file of this run was published"
    receipts=$(receipt_files 2>/dev/null || echo unreadable)
    committed=$(receipted_groups 2>/dev/null || echo unreadable)
    if [ "$receipts" = "unreadable" ] || [ "$committed" = "unreadable" ]; then
        reject_unconfirmed "receipt and commit state is not verifiable for this run"
    fi
    if [ "$receipts" != "0" ] || [ "$committed" != "0" ]; then
        reject_unconfirmed \
            "a target receipt or a local commit of this run already exists (persisted=$receipts, committed=$committed): the publication boundary was already passed"
    fi
}

validate_target_receipt() {
    # The receipt boundary is exactly the state between the two operations:
    # the target receipt is durable and the local commit is MISSING. Both a
    # missing receipt and an already committed group are rejected.
    receipts=$(receipt_files 2>/dev/null || echo unreadable)
    committed=$(receipted_groups 2>/dev/null || echo unreadable)
    status=$(job_status 2>/dev/null || echo unreadable)
    if [ "$receipts" = "unreadable" ] || [ "$committed" = "unreadable" ] || \
        [ "$status" = "unreadable" ]; then
        reject_unconfirmed "receipt, commit and job state is not verifiable for this run"
    fi
    if [ "$status" = "completed" ]; then
        reject_unconfirmed \
            "the job already completed locally: the target-receipt boundary was already passed"
    fi
    case "$committed" in
        ''|*[!0-9]*) reject_unconfirmed "the local commit count is not readable for this run" ;;
    esac
    expected=$((committed + 1))
    if [ "$receipts" != "$expected" ]; then
        reject_unconfirmed \
            "the target-receipt boundary requires one persisted receipt without a local commit (persisted=$receipts, committed=$committed)"
    fi
    persisted_receipt=$(first_receipt)
}

validate_local_commit() {
    committed=$(receipted_groups 2>/dev/null || echo unreadable)
    receipts=$(receipt_files 2>/dev/null || echo unreadable)
    if [ "$committed" = "unreadable" ] || [ "$receipts" = "unreadable" ]; then
        reject_unconfirmed "receipt and commit state is not verifiable for this run"
    fi
    case "$committed" in
        ''|*[!0-9]*) reject_unconfirmed "the local commit count is not readable for this run" ;;
    esac
    if [ "$committed" -lt 1 ]; then
        reject_unconfirmed \
            "no local commit is durable for this run: the local-commit boundary was not reached"
    fi
    if [ "$receipts" != "$committed" ]; then
        reject_unconfirmed \
            "a persisted receipt is not reconciled locally (persisted=$receipts, committed=$committed)"
    fi
}

# --- run --------------------------------------------------------------------

list_media "$target_dir" > "$work/pre-media.txt"

MDMA_PERSISTENCE_BARRIER="$boundary" \
MDMA_PERSISTENCE_BARRIER_DIR="$barrier_dir" \
MDMA_PERSISTENCE_BARRIER_TIMEOUT="$barrier_seconds" \
"$@" < /dev/null > "$log" 2>&1 &
import_pid=$!

if [ "$boundary" = "local-commit" ]; then
    wait_for_barrier local-commit
    case "$barrier_outcome" in
        announced) ;;
        exited)
            echo "harness: import exited before the local-commit boundary" >&2
            exit 5
            ;;
        mismatch)
            reject_unconfirmed \
                "the announced operation '$announced' is not the selected boundary"
            ;;
        *)
            echo "harness: local-commit boundary was not announced within ${watch_seconds}s" >&2
            kill "$import_pid" 2>/dev/null || true
            exit 4
            ;;
    esac
    # The local commit is durable now; release the import, so that its exit is
    # a real observation instead of an assumption.
    : > "$barrier_dir/local-commit.release"
    set +e
    wait "$import_pid"
    rc=$?
    set -e
    printf '%s\n' "$rc" > "$log.exit"
    capture_job_id || true
    if [ ! -f "$run_dir/job-id" ]; then
        job_id=$(grep -o '"job_id": *"[^"]*"' "$log" 2>/dev/null | tail -n 1 | sed 's/.*"\([^"]*\)"$/\1/')
        if [ -n "$job_id" ]; then
            printf '%s\n' "$job_id" > "$run_dir/job-id"
        fi
    fi
    require_job_id
    [ "$rc" = "0" ] || reject_unconfirmed \
        "the import exited with rc=$rc after the local commit"
    validate_local_commit
    write_marker local-commit exited \
        "import exited with rc=$rc after the durable local commit"
    hold_forever
fi

wait_for_barrier "$boundary"
case "$barrier_outcome" in
    announced) ;;
    exited)
        echo "harness: import exited before boundary '$boundary' was announced" >&2
        exit 5
        ;;
    mismatch)
        reject_unconfirmed \
            "the announced operation '$announced' is not the selected boundary"
        ;;
    *)
        echo "harness: boundary '$boundary' was not announced within ${watch_seconds}s" >&2
        kill "$import_pid" 2>/dev/null || true
        exit 4
        ;;
esac

confirm_stop "$import_pid" || reject_unconfirmed \
    "the import was not running when the $boundary operation was announced"
capture_job_id || true
require_job_id
if [ "$boundary" = "publication" ]; then
    validate_publication
    write_marker publication held "new destination file: $published_file"
else
    validate_target_receipt
    write_marker target-receipt held \
        "persisted receipt without a local commit: $persisted_receipt"
fi
hold_forever
