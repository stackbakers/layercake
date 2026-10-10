#!/bin/sh
# In-guest boundary harness for abrupt-restart acceptance.
#
# Runs the import in the background and writes a RUN-SCOPED boundary marker
# as soon as the corresponding boundary is observable on the persistent
# disks. Markers live under <marker-dir>/<run-id>/ so a leftover marker from
# an earlier run can never be mistaken for the current one; the harness
# clears its own marker directory first.
#
# Boundaries:
#   publication   - the first media file appears under the target
#   target-receipt- the first receipt file appears under <target>/.mdma/receipts
#   local-commit  - the import process exited (state committed + confirmed)
#
# Usage:
#   powerloss-harness.sh <run-id> <source> <marker-dir> <target-dir> <log> \
#                        -- <mdma> <args...>
#
# Exit code of the harness is the import's exit code (0 unless the import
# itself fails); the import's own code is also stored in <log>.exit.
set -eu

run_id=$1; shift
source_dir=$1; shift
marker_dir=$1; shift
target_dir=$1; shift
log=$1; shift
[ "${1:-}" = "--" ] && shift

[ -n "$run_id" ] || { echo "harness: run id required" >&2; exit 2; }
[ -n "$source_dir" ] || { echo "harness: source directory required" >&2; exit 2; }

rm -rf "$marker_dir/$run_id"
mkdir -p "$marker_dir/$run_id"

write_marker() {
    # $1 = boundary, $2 = extra detail
    printf '%s\n%s\n' "$run_id" "${2:-}" > "$marker_dir/$run_id/$1"
}

"$@" < /dev/null > "$log" 2>&1 &
import_pid=$!

# Boundary 1: publication - a media file landed in the target.
while kill -0 "$import_pid" 2>/dev/null; do
    if [ -n "$(find "$target_dir" -type f -not -path '*/.mdma/*' 2>/dev/null | head -n 1)" ]; then
        write_marker publication "first media file visible in the target"
        break
    fi
    sleep 0.2
done

# Boundary 2: target receipt - a receipt file was recorded for the target.
while kill -0 "$import_pid" 2>/dev/null; do
    if [ -n "$(find "$target_dir/.mdma/receipts" -type f 2>/dev/null | head -n 1)" ]; then
        write_marker target-receipt "first receipt file recorded"
        break
    fi
    sleep 0.2
done

set +e
wait "$import_pid"
rc=$?
set -e
printf '%s\n' "$rc" > "$log.exit"

# Boundary 2 catch-up: a receipt may only appear as the import finishes; the
# marker is still valid when the receipt exists at that boundary.
if [ ! -f "$marker_dir/$run_id/target-receipt" ]; then
    if [ -n "$(find "$target_dir/.mdma/receipts" -type f 2>/dev/null | head -n 1)" ]; then
        write_marker target-receipt "receipt recorded at process exit"
    fi
fi

# Record the job id (for reconciliation) and the local-commit boundary.
job_id=$(grep -o '"job_id": *"[^"]*"' "$log" 2>/dev/null | tail -n 1 | sed 's/.*"\([^"]*\)"$/\1/')
if [ -n "$job_id" ]; then
    printf '%s\n' "$job_id" > "$marker_dir/$run_id/job-id"
fi
write_marker local-commit "import exited with rc=$rc"

exit "$rc"
