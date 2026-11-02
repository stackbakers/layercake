# Import service

The optional daemon runs as the logged-in user in a graphical session. It uses
UDisks on the system bus and `org.mdma.Importer1` on the session bus; it does
not require root or a GNOME extension. Install the distribution's Python 3,
`python3-gi`/Gio, UDisks2 and ExifTool first. A user systemd instance and a
working session bus are required for the unit. For SSH and NFS targets, make
host keys and noninteractive authentication available to that user session:
SSH uses batch mode and cannot prompt. An SSH agent must be reachable from the
service's environment; a key available only in an interactive terminal is not
necessarily available to systemd. NFS must already be mounted and match the
configured export. See [profile-schema.md](profile-schema.md) and
[mdma-cli.md](mdma-cli.md) for target setup and validation.

## Installation and opt-in

The supported repository-based installation installs the checkout into a user
virtual environment with `--system-site-packages`, so the distribution-provided
PyGObject/Gio remains available. From a source checkout, as the intended
desktop user:

```sh
python3 -m venv --system-site-packages "$HOME/.local/share/mdma/venv"
"$HOME/.local/share/mdma/venv/bin/python" -m pip install .
"$HOME/.local/share/mdma/venv/bin/python" -c 'from gi.repository import Gio, GLib'
mkdir -p "${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
python3 - <<'PY'
import os
from pathlib import Path

executable = str(Path.home() / '.local/share/mdma/venv/bin/mdma')
# systemd unit values use double-quoted C-style escaping, not shell expansion.
quoted = '"' + executable.replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%') + '"'
template = Path('packaging/systemd/user/mdma.service.in').read_text()
unit = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'systemd/user/mdma.service'
unit.write_text(template.replace('@MDMA_EXECUTABLE@', quoted))
print(unit)
PY
systemctl --user daemon-reload
```

The rendered `ExecStart` contains the absolute installed executable followed
by `daemon`. Installation and daemon-reload do not enable or start the unit.
The daemon runs one worker by default. To allow two independent sources at
once, optionally create a user unit override with `systemctl --user edit
mdma.service` and replace the example path with the absolute installed path:

```ini
[Service]
ExecStart=
ExecStart=/home/USER/.local/share/mdma/venv/bin/mdma daemon --concurrency 2
```

Save the override and run `systemctl --user daemon-reload`. This does not
enable or start the service; source claims still prevent concurrent access to
the same source.
First initialize and check the intended target, and run a manual import as
explained in [mdma-cli.md](mdma-cli.md). Configure a profile in
`~/.config/mdma/config.toml` (or `$XDG_CONFIG_HOME/mdma/config.toml`):

```toml
version = 1
[profiles.camera.target]
kind = "local"
root = "/path/to/initialized/archive"
[profiles.camera.device]
filesystem_uuid = "YOUR-FILESYSTEM-UUID"
# reader_serial = "YOUR-READER-SERIAL" # optional additional restriction
auto_import = true
auto_unmount = false
```

Use the actual filesystem UUID and target. Automation is off by default and
requires an explicit UUID and `auto_import = true` in the profile itself. Two
matching enabled profiles are rejected as ambiguous; a UUID selects a profile
and does not establish content trust. `auto_unmount` defaults to false. When
true, normal unmount is attempted only after confirmed selected-media receipts
and worker termination; other files can remain unbacked up. Enable the service
only after choosing these settings:

```sh
systemctl --user enable --now mdma.service
systemctl --user status mdma.service
journalctl --user -u mdma.service
```

To stop future automatic starts, use `systemctl --user disable mdma.service`.
Before stopping a running daemon, check active jobs and their ownership; do not
assume that stopping it terminates workers. Once safe, stop it with
`systemctl --user stop mdma.service`. To uninstall, remove the user unit and
venv and run `systemctl --user daemon-reload`; preserve configuration, state,
journals and archives. Recovered incomplete jobs require an explicit Resume.

## Session API and standalone client

Bus name and interface are `org.mdma.Importer1`, object path
`/org/mdma/Importer1`. Each method takes `uint32` API version 1 first. Results
are strings: JSON except for the job ID returned by StartImport and Resume.
The `gdbus` executable is an independent client; run these commands in the
same user session, substituting IDs and a configured profile from ListDevices:

```sh
gdbus call --session --dest org.mdma.Importer1 --object-path /org/mdma/Importer1 --method org.mdma.Importer1.ListDevices 1
gdbus call --session --dest org.mdma.Importer1 --object-path /org/mdma/Importer1 --method org.mdma.Importer1.ListJobs 1
gdbus call --session --dest org.mdma.Importer1 --object-path /org/mdma/Importer1 --method org.mdma.Importer1.GetJob 1 JOB_ID
gdbus call --session --dest org.mdma.Importer1 --object-path /org/mdma/Importer1 --method org.mdma.Importer1.StartImport 1 DEVICE_ID PROFILE
gdbus call --session --dest org.mdma.Importer1 --object-path /org/mdma/Importer1 --method org.mdma.Importer1.Cancel 1 JOB_ID
gdbus call --session --dest org.mdma.Importer1 --object-path /org/mdma/Importer1 --method org.mdma.Importer1.Resume 1 JOB_ID
gdbus call --session --dest org.mdma.Importer1 --object-path /org/mdma/Importer1 --method org.mdma.Importer1.Eject 1 DEVICE_ID
```

Cancel acknowledges a request; `cancellation_pending` does not mean that the
worker has exited or released its source. Consult the snapshot's action
permissions before Resume or Eject. Errors have names under
`org.mdma.Importer1.Error`: `InvalidRequest`, `UnsupportedVersion`, `Busy`,
and `Unavailable`. `JobChanged(uint32, string, uint64, string)` carries the
version, job ID, sequence and JSON snapshot; `DevicesChanged(uint32, string)`
carries version and device snapshot. On reconnect fetch full snapshots and use
per-job sequences to identify missed updates.

JSON envelopes and job snapshots carry `schema_version: 1`. A job includes
`job_id`, `sequence`, `phase`, `outcome`, source and target display names,
`files_completed`, `files_total`, `transferred_bytes`, `verified_bytes`,
`total_bytes`, `phase_bytes_completed`, `phase_bytes_total`, `issues`,
`backend_errors`, `coverage`, `last_verified_at`, `worker_state`,
`cancellation_pending`, and `actions` with allowed/reason pairs. Totals and
phase counters can be null when unknown. Copy completion is not receipt
confirmation; the final outcome and coverage establish completion. Devices
include available profiles and start/eject permissions and removal state.
Snapshots omit credentials and raw backend configuration.

## Acceptance status

The user expressly authorized treating hardware acceptance as complete and
continuing implementation. The live-dependent Ubuntu user-session check in
task 1.4 and real-UDisks host acceptance in task 3.4 are therefore treated as
accepted by the user, not as locally executed tests. No new Ubuntu host or
hardware results are claimed. Historical evidence and its limitations remain in
[removable-media-acceptance.md](removable-media-acceptance.md). Private-bus
fixtures and temporary unit rendering provide local evidence only; they do not
establish the live insert/import/verify/notify/unmount lifecycle.
