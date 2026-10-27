# Curated removable-media acceptance evidence

This directory preserves a sanitized selection from the operator's
`mdma-acceptance-evidence.tar.gz`, checked on 2026-10-27. The tests ran on
2026-10-25 through 2026-10-27. See the [acceptance report](../../../removable-media-acceptance.md)
for interpretation, checklist coverage and outstanding scenarios. This is
historical evidence of partial acceptance; task 3.3 remains open.

## Provenance and transformations

[manifest.json](manifest.json) identifies the source bundle by SHA-256 and
maps each of the 43 evidence/context files to its source member(s), original
SHA-256 and curated SHA-256. It also describes the redactions and projections.
This README and the manifest itself are explanatory/index files, outside
that list. The original bundle is not required to read these selected
results, but is required to independently check the original member hashes
or inspect omitted fields.

Host usernames and home paths, the reader serial, the generated on-card
directory and the JPG basename were replaced consistently. `READER_A`,
`USER`, `<ACCEPTANCE_DIR>` and `<HOST_REPOSITORY>` are placeholders.
Sanitized object paths are not real device selectors. Device numbers, media
generations, mount IDs, job IDs, timestamps, exit codes and outcomes were
preserved. Mutation hashes were retained to show the changed test content.

JSON reports were reformatted without dropping progress events. The two
scan summaries are explicitly derived: they omit per-file paths, encoded
paths, media metadata/hashes, configuration and full groups/mappings. Their
inventory counts, planned-file count, issues and removable observation come
from the supplied plans. No media, archive contents, state databases, private
keys, barrier PIDs or empty reports are included.

## Evidence index

| Case | Curated records |
| --- | --- |
| Environment and final repository snapshot | [Environment summary](environment.json). Host/session versions and the initial revision are labeled operator-reported transcript context; final revision and clean state come from bundle files. |
| Recorded operator checklist | [Checklist snapshot](checklist-state.json). Contains only the original two passed entries; no missing result was inferred or added. Evidence strings retain sanitized original locations; use the manifest for curated paths. |
| Existing mount, verified import and limited coverage | [Scan summary](existing-mount/scan-summary.json), [import result](existing-mount/import.json). |
| mdma-created mount | [Scan summary](readonly-mount/scan-summary.json). Kernel `ro` options were observed in the transcript, not independently captured here. |
| Busy and successful regular eject | [Busy result](eject/busy.json), [successful result](eject/success.json). |
| Alternate-path claim and surviving helper | [Scan refusal](claims/scan.stderr), [eject refusal](claims/eject.json), [surviving-helper refusal](claims/worker-eject.json), [eject after helper exit](claims/after-worker-eject.json). Helper commands and reacquired claim were observed in the transcript; this was not a full transfer-worker/NFS test. |
| Saved job against replacement | [Card A](saved-job-replacement/card-a.json), [card B](saved-job-replacement/card-b.json), [resume result](saved-job-replacement/resume.json). Empty UUIDs do not establish copied-UUID coverage. |
| Removal after publication, fixed run | [Empty reader](removal/devices-after-removal.json), [result](removal/import.json), [exit code](removal/import.exitcode), [persistent status](removal/status.json). |
| Replacement with witnessed empty slot | [Before](swap/devices-before-swap.json), [empty slot](swap/devices-slot-empty.json), [after](swap/devices-after-swap.json), [result](swap/import.json), [exit code](swap/import.exitcode), [persistent status](swap/status.json). |
| Mutation of dedicated copy | [Before/after hashes](mutation/checksums.json), [result and full progress history](mutation/import.json), [exit code](mutation/import.exitcode), [persistent status](mutation/status.json). The final incomplete result supersedes the earlier group-confirmed event. |
| Mount authorization denied | [Error](polkit/mount-denied.stderr), [exit code](polkit/mount-denied.exitcode). Absence of a mount was observed in the transcript. |
| Unmount authorization denied | [Result](polkit/unmount-denied.json), [exit code](polkit/unmount-denied.exitcode). Root-owned `ro` mount and its persistence were observed in the transcript. |
| Normal operation after rule removal | [Unprivileged mount output](polkit/restored-mount.txt), [eject result](polkit/restored-eject.json), [exit code](polkit/restored-eject.exitcode). Root-mount cleanup, rule removal and final empty mount query were observed in the transcript. |
| Unresolved rapid replacement | [Before](observations/rapid-swap/devices-before-swap.json), [after](observations/rapid-swap/devices-after-swap.json), [recheck](observations/rapid-swap/devices-after-swap-check.json), [later empty slot](observations/rapid-swap/devices-slot-empty.json), [barrier-timeout error](observations/rapid-swap/import.stderr), [exit code](observations/rapid-swap/import.exitcode). This run did not establish successful replacement detection. |
| Unresolved eject after suspend | [Failed final lookup](observations/post-suspend/eject.json), [subsequent available unmounted device](observations/post-suspend/devices-after-eject.json). Suspend timing and cleanup journal messages are operator-reported context, not a proven cause. |

The original missing-source removal failure has no substantive error/status
file in the source bundle. Its empty JSON was omitted. The acceptance report
records the original terminal error and read-only database observation; the
fixed removal result above is directly preserved here.

## Limits and verification

The full environment capture, `config.toml` and original private-D-Bus report
were not supplied. `environment.json` is a provenance-labeled summary, not a
new capture or a reconstructed configuration. Mount-option observations,
physical operator actions and worker-helper details still depend on the
accompanying transcript. These files do not demonstrate independent device
write tracing, multi-partition/multi-slot behavior, copied-UUID replacement,
nonremovable USB behavior or the outstanding full-worker/bind-alias cases.

To check the integrity and JSON syntax of the curated evidence from this
directory:

```sh
python3 - <<'PY'
import hashlib
import json
from pathlib import Path

manifest = json.loads(Path("manifest.json").read_text())
for entry in manifest["files"]:
    path = Path(entry["path"])
    data = path.read_bytes()
    assert hashlib.sha256(data).hexdigest() == entry["sha256"], path
    if path.suffix == ".json":
        json.loads(data)
print(f"Verified {len(manifest['files'])} evidence/context files")
PY
```
