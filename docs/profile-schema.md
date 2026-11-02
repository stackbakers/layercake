# mdma profile schema

Configuration lives in `$XDG_CONFIG_HOME/mdma/config.toml` (fallback
`~/.config/mdma/config.toml`) or in a file passed with `--config`. Values are
resolved with this precedence, highest first:

1. explicit CLI options (`--target`, `--template`)
2. the selected `[profiles.<name>]` table
3. the `[global]` table
4. built-in defaults

Unknown keys, invalid types, invalid templates and impossible target
combinations are configuration errors (exit code 2). Every error names the
offending key.

## Example

```toml
version = 1

[global.transfer]
batch_files = 200
timeout_seconds = 30.0

[profiles.home.target]
kind = "local"
root = "/srv/media"

[profiles.home.naming]
template = "{taken:%Y/%m/%d}/{taken:%Y-%m-%dT%H-%M-%S}_{original_stem}.{ext}"

[profiles.home.time]
photo_priority = ["DateTimeOriginal", "CreateDate"]
video_priority = ["DateTimeOriginal", "CreationDate", "MediaCreateDate", "CreateDate"]
quicktime_utc = false
timezone_policy = "preserve"

[[profiles.home.time.overrides]]
match = 'DSC01234\.(ARW|JPG)'
taken = "2026-10-07 14:23:51"
offset = "+02:00"
```

## Schema

Top level: `version` (optional, must be `1`), `global` (table), `profiles`
(table of named profile tables). Any other top-level key is an error. Every
section below is valid inside `global` and inside each profile.

### `target`

| Key | Type | Default | Notes |
| --- | --- | --- | --- |
| `kind` | `local`, `ssh`, `nfs` | `local` | `local`, `ssh` and `nfs` all have implemented backends; an `nfs` target moves bytes through a validated NFS mount and commits through SSH. |
| `root` | string | `""` | required for `local`, `ssh` and `nfs`; local roots must be existing absolute non-symlink directories on a supported local filesystem and must be initialized with `mdma init-target` before importing; ssh roots are absolute paths on the server; nfs roots are the absolute client mount path |
| `host` | string | `""` | required for `ssh` and `nfs`; an SSH destination, normally a host alias from `~/.ssh/config`, and passed to `ssh` unchanged |
| `user` | string | `""` | `ssh` and `nfs`; optional SSH login name |
| `port` | integer 1–65535 | `22` | `ssh` and `nfs` |
| `export` | string `host:/path` | `""` | required for `nfs`; the expected NFS export as the kernel reports it in `mountinfo` |
| `server_root` | string | `""` | required for `nfs`; the same archive as an absolute path on the SSH server |
| `relative_root` | string | `""` | `nfs`; optional normalized relative subdirectory below both the mount path and the server root |

### SSH target notes

SSH profiles never carry shell fragments or extra SSH options. mdma enforces
`StrictHostKeyChecking=yes` and `BatchMode=yes`, so authentication must be
noninteractive (agent or key files) and unknown or changed host keys fail
before any source byte is sent. The server needs only a POSIX shell and the
mandatory GNU coreutils/findutils; no mdma, Python, rsync or helper is
installed remotely, and a missing utility is reported by name. See
`docs/mdma-cli.md` for the full capability list, initialization probes and
recovery behaviour.

### NFS target notes

An NFS profile names both routes to one archive: the client mount and the
SSH-accessible server path. All four mapping keys are required and describe a
single target:

```toml
[profiles.archive-nfs.target]
kind = "nfs"
root = "/mnt/archive"          # client mount path
export = "nfs-server:/srv/archive"  # expected export from mountinfo
host = "archive-host"          # SSH host alias for the same server
user = "archive"               # optional SSH login name
port = 22                      # optional SSH port
server_root = "/srv/archive"   # server-side root of the same archive
relative_root = ""             # optional subdirectory below both roots
```

`mdma init-target` proves both routes address one archive with a fresh
random probe in each direction before recording the shared target UUID, and
`doctor` re-reads the identity through both routes without writing. A mount
that exists only as a local directory is never treated as an export: mdma
parses `/proc/self/mountinfo` (with its escape conventions), requires an
`nfs`/`nfs4` filesystem with the exact configured export, and rejects `soft`
and `softerr` mounts before transferring. See `docs/mdma-cli.md` for the
supported mount policy, the per-run route challenge and recovery behaviour.


### `naming`

| Key | Type | Default |
| --- | --- | --- |
| `template` | string | `{taken:%Y/%m/%d}/{taken:%Y-%m-%dT%H-%M-%S}_{original_stem}.{ext}` |

Template fields: `taken` (optionally with a strftime format), `original_stem`,
`ext`, `source_key`, `sha256`. Only numeric, locale-independent date
directives are allowed (`%Y %m %d %H %M %S %y %j %f %%`). Attribute access,
nested braces and unknown fields fail validation. `original_stem` removes
only the final extension; `ext` is lowercase.

### `time`

| Key | Type | Default |
| --- | --- | --- |
| `photo_priority` | list of `DateTimeOriginal`, `CreateDate` | `["DateTimeOriginal", "CreateDate"]` |
| `video_priority` | list of `DateTimeOriginal`, `CreationDate`, `MediaCreateDate`, `CreateDate` | `["DateTimeOriginal", "CreationDate", "MediaCreateDate", "CreateDate"]` |
| `quicktime_utc` | bool | `false` — QuickTime times without an offset are preserved as camera wall time with recorded uncertainty; `true` interprets them as UTC |
| `timezone_policy` | `preserve`, `convert` | `preserve` — wall time and explicit offsets are kept as data; the host timezone is never used |
| `source_timezone` | IANA name | `""` — required when `timezone_policy = "convert"`; ambiguous or skipped DST times fall back to `_undated` |
| `overrides` | list of tables | `[]` — device fallbacks applied when metadata yields no time; each table has `match` (filename regex), `taken` (`YYYY-MM-DD HH:MM:SS`), optional `offset` (`+HH:MM`) |

### `rules`

| Key | Type | Default |
| --- | --- | --- |
| `exclude_globs` | list of strings | `[]` — fnmatch patterns against the relative path or the file name; excluded entries stay visible in the inventory |

### `transfer`

| Key | Type | Default |
| --- | --- | --- |
| `batch_files` | positive integer | `200` — ExifTool batch size bound |
| `timeout_seconds` | positive number | `30.0` — per-batch ExifTool timeout |

### `device`

| Key | Type | Default |
| --- | --- | --- |
| `automation` | bool | `false` — reserved for later device automation |
| `filesystem_uuid` | string | empty — explicit filesystem identifier for an automatic profile |
| `reader_serial` | string | empty — optional reader serial restriction |
| `auto_import` | bool | `false` — opt in this profile to automatic import |
| `auto_unmount` | bool | `false` — opt in to regular unmount after successful import |

Automatic selection requires `auto_import` and a nonempty `filesystem_uuid` in
the profile's own `device` table; global values do not authorize automatic
imports. Multiple matching automatic profiles are ambiguous and do not start
an import. These settings do not themselves start the daemon.

The optional session service is started with `mdma daemon`. The template
`packaging/systemd/user/mdma.service.in` can be rendered with the absolute
path of the installed `mdma` executable and installed as `mdma.service` in
the user's systemd unit directory. Installing the unit does not enable or
start it. Enable and start it explicitly only when automatic operation is
desired; automatic imports still require an opted-in matching profile.
