# Follow-up acceptance evidence

Collected on 2026-11-01 from operator runs during 2026-10-27 through
2026-10-31. This supplements the frozen [initial selection](../2026-10-27/README.md).
It does not establish complete acceptance of task 3.3.

The source bundle `mdma-acceptance-followup-evidence.tar.gz` has SHA-256
`1df36b41a8fc6c37314db32f7409b4fbb2e76a901c73ef677e1cafa0ddee4fa1`.
All 209 regular members were checked against the supplied index (208 indexed
files plus the index itself), including sizes and SHA-256. The selection
contains 195 sanitized evidence/context files. [manifest.json](manifest.json)
maps each file to its original member and records both hashes and transformations.
Retain the raw bundle separately for verification of original bytes.

| Directory | Evidence and limits |
| --- | --- |
| [readonly-counters.5OwPCV](readonly-counters.5OwPCV/) | Complete scan, mdma-created read-only mount, stable identity, raw block statistics and zero write/discard deltas. Scan JSON is a derived summary. |
| [bind-claim.mUgVyh](bind-claim.mUgVyh/) | Alternate bind path refused while claimed; claim available after release; alias removed while original mount remained. Empty refused-scan JSON retained alongside stderr/exit code. |
| [multipartition.3gRX6N](multipartition.3gRX6N/) | Preparation, ambiguity refusal, explicit partition selection, partial/busy eject and successful retry. Explicit scan JSON is a derived summary. |
| [uuid-replacement.yUwwx4](uuid-replacement.yUwwx4/) | Baseline import and complete progress history; initial replacement refused for missing old root; controlled same-UUID/same-path replacement refused for changed generation. Includes failed preparation attempt, serial restoration and label restoration records. |
| [transfer-worker.BG8rjK](transfer-worker.BG8rjK/) | Actual production worker retained source descriptor and claim after controller exit; eject blocked until worker exit. Local target, no NFS outage. The worker ended with BrokenPipeError after controller loss; partial staging was never an accepted import. |
| [usb-nonremovable.NcREEO](usb-nonremovable.NcREEO/) | Metadata-only discovery/selection and unchanged mount snapshots. Kernel RM=0, MediaRemovable=false, Drive.Removable=true; does not isolate the USB-only fallback. HDD identifiers replaced with roles. |
| [metadata](metadata/) | Operator checklist snapshot, original synthetic D-Bus report and packaging-time environment. |

The checklist snapshot contains six passed entries. Five shared UDisks
scenario IDs have no stored outcome, including the deferred multi-slot case;
absence is not a failure or a pass. The narrative coverage table additionally
uses the earlier evidence and transcript. Neither stored checklist snapshot
was filled in from inference.

The original D-Bus report confirms 11 passing synthetic scenarios at revision
`0dedc748c4b8468178495b91c85f65fddf4c5a40`. Its internal run ID is
`20261025T225746Z-4fec0068`, different from the outer report directory printed
in the transcript. Preserve both identifiers without treating the internal
run ID as a second execution. Packaging environment revision is
`16c9f5b75aa2d311934e4d0179379aae87bb0eb8` with a clean working tree;
this is not a per-run revision. Individual revision files remain alongside
case evidence.

Absolute home/repository paths, desktop username, reader serial and unrelated
HDD identifiers are replaced consistently. Scan plans omit configuration,
encoded paths, camera names and per-file metadata. Full import event histories,
exit codes, test UUIDs, job IDs, process/start-time identities, mount IDs and
media generations remain for correlation. The executed worker helper is
sanitized audit text (`helper.py.txt`), not an executable fixture. Other
helper snapshots were collected at packaging time and omitted because they
do not establish which version ran in earlier attempts. Media, staging,
state databases and complete configuration are excluded.

Verify the curated files from this directory:

```sh
python3 - <<'PY'
import hashlib, json
from pathlib import Path
for record in json.loads(Path('manifest.json').read_text())['files']:
    data = Path(record['path']).read_bytes()
    assert hashlib.sha256(data).hexdigest() == record['sha256'], record['path']
print('All curated evidence hashes match')
PY
```
