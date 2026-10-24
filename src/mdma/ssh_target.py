"""Helper-free SSH target backend over OpenSSH and standard Linux utilities.

Transport: the local ``ssh`` executable is invoked with argument arrays to
preserve host aliases, ``known_hosts``, ``ProxyJump`` and agent behavior.
Host-key validation is always strict (``StrictHostKeyChecking=yes``) and all
operations run noninteractively (``BatchMode=yes``): unavailable credentials
or unknown host keys fail visibly instead of prompting.

Remote operations are fixed, reviewed POSIX-shell scripts sent through one
``exec sh -c`` request. Every dynamic argument is POSIX-quoted by the single
encoder in this module; no ``eval``, no path interpolation inside script
bodies and no remote helper installation. Responses use a versioned
NUL-framed protocol with an operation identifier, a status and typed fields;
startup text or trailing bytes invalidate the response. Bulk byte values are
transported inside one NUL-delimited token, so they never need shell or
whitespace interpretation.

Streaming: stdin carries media bytes for write operations through a bounded
chunk pipeline with a concurrent stderr drainer, so large transfers cannot
deadlock on full pipes. Connection liveness uses SSH-level keepalives; a
healthy long-running remote hash is never cancelled for lacking byte
progress, and a lost response is reported as an indeterminate verification
result rather than a success.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import stat
import subprocess
import threading
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from mdma.local_target import (
    IDENTITY_NAME,
    METADATA_DIR,
    RECEIPTS_DIR,
    STAGING_DIR,
    TargetDiagnosis,
    parse_target_identity,
)
from mdma.sourceio import SourceChangedError, SourceSnapshot, iterate_source_chunks
from mdma.targets import (
    TargetCapabilities,
    TargetError,
    TargetIntegrityError,
)

PROTOCOL_NAME = b"mdma-ssh/1"
FRAME_END = b"end"

CHUNK_SIZE = 256 * 1024
STDOUT_CHUNK = 64 * 1024
DEFAULT_STDOUT_LIMIT = 64 * 1024 * 1024
STDERR_LIMIT = 16 * 1024
SERVER_ALIVE_INTERVAL = 15
SERVER_ALIVE_COUNT_MAX = 4

#: Mandatory remote utilities mapped to the operation they provide.
REMOTE_UTILITIES: dict[str, str] = {
    "cat": "byte streaming",
    "stat": "file inspection",
    "sha256sum": "hashing",
    "sync": "persistence",
    "mkdir": "directory creation",
    "ln": "no-replace publication",
    "rm": "staging cleanup",
    "test": "entry validation",
    "printf": "protocol responses",
    "find": "directory enumeration",
}


class SshProtocolError(TargetError):
    """Remote protocol output was malformed, unexpected or incomplete."""


class SshRemoteError(TargetError):
    """A remote operation reported a defined failure.

    ``code`` carries the optional machine-readable error code from the err
    frame (for example ``exists`` for a no-replace collision), so callers can
    map a defined remote failure onto the same exception the local backend
    raises.
    """

    def __init__(self, message: str, code: str = "") -> None:
        super().__init__(message)
        self.code = code


class SshConnectionError(TargetError, OSError):
    """The SSH transport failed before a defined result was observed.

    Carries ``errno.ETIMEDOUT`` so the shared retry policy classifies lost
    connections as transient. The remote operation may still have executed;
    callers must reconcile target state instead of assuming success.
    """

    def __init__(self, message: str) -> None:
        TargetError.__init__(self, message)
        OSError.__init__(self, errno.ETIMEDOUT, message)


def posix_quote(value: str | bytes) -> bytes:
    """Quote one argument for the POSIX shell so it stays a single datum.

    The returned bytes are wrapped in single quotes with embedded quotes
    rewritten to ``'\\''``. Newlines, leading dashes, byte values outside
    UTF-8, dollar signs, backticks and command-substitution text all remain
    literal data. NUL bytes cannot pass through a shell argument and are
    rejected.
    """
    raw = os.fsencode(value)
    if b"\x00" in raw:
        raise ValueError("NUL bytes cannot be transported as a shell argument")
    return b"'" + raw.replace(b"'", b"'\\''") + b"'"


def validate_host_value(kind: str, value: str) -> str:
    """Reject values that could become ssh options or command fragments."""
    if not value:
        raise TargetError(f"ssh target {kind} must not be empty")
    raw = value.encode("utf-8", "surrogateescape")
    if (
        value.startswith("-")
        or b"\x00" in raw
        or any(byte < 0x20 or byte == 0x7F for byte in raw)
        or b" " in raw
    ):
        raise TargetError(f"ssh target {kind} contains unsupported characters")
    return value


def validate_absolute_root(root: str | bytes) -> bytes:
    raw = os.fsencode(root)
    if not raw.startswith(b"/") or b"\x00" in raw:
        raise TargetError("ssh target root must be an absolute server path")
    if any(part in (b"", b".", b"..") for part in raw.split(b"/")[1:]):
        raise TargetError("ssh target root must not contain empty, '.' or '..' components")
    return raw


@dataclass(frozen=True)
class SshTargetProfile:
    """A validated remote target identified by host alias and absolute root."""

    host: str
    root: bytes
    user: str = ""
    port: int = 22

    def __post_init__(self) -> None:
        if (
            not isinstance(self.port, int)
            or isinstance(self.port, bool)
            or not 1 <= self.port <= 65535
        ):
            raise TargetError("ssh target port must be an integer in 1..65535")
        validate_host_value("host", self.host)
        if self.user:
            validate_host_value("user", self.user)
        validate_absolute_root(self.root)

    @classmethod
    def from_values(
        cls, host: str, root: str, user: str = "", port: int = 22
    ) -> SshTargetProfile:
        return cls(host=host, root=validate_absolute_root(root), user=user, port=port)

    def destination(self) -> str:
        return f"{self.user}@{self.host}" if self.user else self.host


# ---------------------------------------------------------------------------
# Remote script construction
# ---------------------------------------------------------------------------


def _operation_script(op_id: str, body: str) -> bytes:
    """Wrap a fixed operation body into the shared strict script skeleton."""
    if not re.fullmatch(r"[a-z0-9-]+", op_id):
        raise ValueError(f"invalid operation identifier {op_id!r}")
    header = (
        "set -eu\n"
        f"op={op_id}\n"
        "_fail() {\n"
        "  printf 'mdma-ssh/1\\0%s\\0err\\0message\\0%s\\0end\\0' \"$op\" \"$1\"\n"
        "  exit 0\n"
        "}\n"
        "_fail_exists() {\n"
        "  printf 'mdma-ssh/1\\0%s\\0err\\0code\\0exists\\0message\\0%s\\0end\\0' "
        "\"$op\" \"$1\"\n"
        "  exit 0\n"
        "}\n"
    )
    return header.encode("ascii") + body.encode("utf-8", "surrogateescape") + b"\nexit 0\n"


def _remote_command(script: bytes) -> bytes:
    """Wrap the script so any login shell delegates to a strict POSIX sh."""
    return b"exec sh -c " + posix_quote(script)


def _ok_frame(op_id: str) -> str:
    return f"printf 'mdma-ssh/1\\0{op_id}\\0ok\\0'\n"


def _ascii(value: bytes) -> str:
    return value.decode("ascii")


def _text(value: bytes) -> str:
    return value.decode("utf-8", "surrogateescape")


def _stat_tokens(path: bytes) -> str:
    """GNU stat command emitting pipe-separated fields with nanosecond times."""
    return (
        "stat -c " + _ascii(posix_quote(b"%d|%i|%f|%h|%u|%g|%s|%.9X|%.9Y|%.9Z"))
        + " -- " + _text(posix_quote(path))
    )


def _require_regular_file(path: bytes) -> str:
    quoted = _text(posix_quote(path))
    return (
        f"[ -f {quoted} ] && [ ! -L {quoted} ]"
        f" || _fail 'required file is missing or not a regular file'\n"
    )


def _require_real_directory(path: bytes) -> str:
    quoted = _text(posix_quote(path))
    return (
        f"[ -d {quoted} ] && [ ! -L {quoted} ]"
        f" || _fail 'required directory is missing or not a real directory'\n"
    )


def _sync_line(path: bytes) -> str:
    return "sync -- " + _text(posix_quote(path)) + "\n"


def _ancestor_paths(relative: bytes) -> list[bytes]:
    """Root-relative ancestor chain of a relative directory path.

    Ordered shallowest first. The target root itself is not included; it is
    addressed with the empty relative path.
    """
    ancestors: list[bytes] = []
    current = b""
    for component in relative.split(b"/")[:-1]:
        current = current + b"/" + component if current else component
        ancestors.append(current)
    return ancestors


def _deep_to_root(relative: bytes) -> list[bytes]:
    """Ancestors deepest first, then the empty path for the target root."""
    return [*reversed(_ancestor_paths(relative)), b""]


def _absolute_for(root: bytes, relative: bytes) -> bytes:
    return os.path.join(root, relative) if relative else root


# ---------------------------------------------------------------------------
# Framed response parsing
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RemoteResponse:
    op_id: str
    status: str
    fields: dict[bytes, bytes]
    #: Full token list after the protocol marker: op, status, ..., ``end``.
    tokens: list[bytes]

    def body_tokens(self) -> list[bytes]:
        return self.tokens[2:-1]


def parse_response(
    stdout: bytes, op_id: str, returncode: int, stderr_tail: str
) -> RemoteResponse:
    """Strictly parse one framed response; any deviation is an error."""
    prefix = PROTOCOL_NAME + b"\0"
    if not stdout.startswith(prefix):
        if returncode != 0:
            detail = _describe_ssh_failure(returncode, stderr_tail)
            raise SshConnectionError(
                "SSH connection failed before a defined remote result was "
                f"observed (exit {returncode}): {detail}"
            )
        raise SshProtocolError(
            "remote response did not start with the expected protocol marker; "
            "unexpected startup text invalidates the response"
        )
    tokens = stdout[len(prefix):].split(b"\0")
    if tokens and tokens[-1] == b"":
        tokens.pop()
    else:
        raise SshProtocolError("remote response frame was not NUL-terminated")
    if not tokens or tokens[0] != op_id.encode("ascii"):
        raise SshProtocolError("remote response operation identifier does not match the request")
    status = tokens[1]
    if status not in (b"ok", b"err"):
        raise SshProtocolError("remote response status is not a known value")
    if tokens[-1] != FRAME_END:
        raise SshProtocolError("remote response frame is truncated")

    fields: dict[bytes, bytes] = {}
    body = tokens[2:-1]
    index = 0
    while index < len(body):
        key = body[index]
        if index + 1 >= len(body):
            raise SshProtocolError("remote response field has no value")
        # Repeated keys are part of the protocol (probe results, enumerated
        # entries); the dict keeps the last value while raw pairs stay
        # available through ``body_tokens``.
        fields[key] = body[index + 1]
        index += 2

    if status == b"err":
        message = fields.get(b"message", b"remote operation failed").decode("utf-8", "replace")
        code = fields.get(b"code", b"").decode("utf-8", "replace")
        raise SshRemoteError(message, code)
    if returncode != 0:
        raise SshConnectionError(
            f"remote operation reported success but exited with status {returncode}"
        )
    return RemoteResponse(op_id=op_id, status="ok", fields=fields, tokens=tokens)


def _describe_ssh_failure(returncode: int, stderr_tail: str) -> str:
    if "Host key verification failed" in stderr_tail:
        return "host key verification failed; provision the server key through normal SSH setup"
    if "Permission denied" in stderr_tail:
        return "authentication failed; no interactive prompt was attempted"
    lines = [line for line in stderr_tail.strip().splitlines() if line.strip()]
    return lines[-1] if lines else f"ssh exited with status {returncode}"


# ---------------------------------------------------------------------------
# Bounded subprocess streaming
# ---------------------------------------------------------------------------


@dataclass
class _InvocationResult:
    stdout: bytes
    stderr_tail: bytes
    returncode: int
    stdout_overflow: bool


def _spawn(
    argv: list[bytes | str],
    stdin_source: Iterable[bytes] | None,
    stdout_limit: int,
) -> _InvocationResult:
    """Run one ssh invocation with bounded stdout, drained stderr and stdin.

    stdin is fed by a writer thread from bounded chunks, stderr is drained
    concurrently (only a bounded tail is kept) and stdout is read in the
    calling thread. Backpressure comes from the pipes themselves, so a large
    transfer cannot deadlock.
    """
    proc = subprocess.Popen(
        argv,
        stdin=subprocess.PIPE if stdin_source is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    stdin_error: list[BaseException] = []

    def _write_stdin() -> None:
        if proc.stdin is None:
            return
        try:
            for chunk in stdin_source or ():
                if not chunk:
                    continue
                proc.stdin.write(chunk)
                proc.stdin.flush()
            proc.stdin.close()
        except BaseException as exc:  # broken pipe when the peer dies early
            stdin_error.append(exc)
            try:
                proc.stdin.close()
            except OSError:
                pass

    def _drain_stderr() -> None:
        if proc.stderr is None:
            return
        tail = bytearray()
        while True:
            block = proc.stderr.read(STDOUT_CHUNK)
            if not block:
                break
            tail.extend(block)
            if len(tail) > STDERR_LIMIT:
                del tail[:-STDERR_LIMIT]
        stderr_holder.append(bytes(tail))

    stderr_holder: list[bytes] = []
    writer = threading.Thread(target=_write_stdin, daemon=True)
    drainer = threading.Thread(target=_drain_stderr, daemon=True)
    writer.start()
    drainer.start()
    stdout = bytearray()
    overflow = False
    assert proc.stdout is not None
    try:
        while True:
            block = proc.stdout.read(STDOUT_CHUNK)
            if not block:
                break
            if len(stdout) + len(block) <= stdout_limit:
                stdout.extend(block)
            else:
                overflow = True
    finally:
        returncode = proc.wait()
        writer.join()
        drainer.join()
        stderr_tail = stderr_holder[0] if stderr_holder else b""
        proc.stdout.close()
        try:
            proc.stderr.close()
        except OSError:
            pass
    if stdin_error:
        error = stdin_error[0]
        if not _is_pipe_failure(error):
            # The producer failed for its own reason (for example a changed
            # source). That cause must reach the caller instead of being
            # reported as a lost connection.
            raise error
        if returncode == 0:  # pragma: no cover - defensive
            raise SshConnectionError(
                f"failed to stream data to the remote operation: {error}"
            )
    return _InvocationResult(bytes(stdout), stderr_tail, returncode, overflow)


def _is_pipe_failure(error: BaseException) -> bool:
    """Whether a stdin write failed because the peer stopped reading."""
    if isinstance(error, BrokenPipeError):
        return True
    return isinstance(error, OSError) and error.errno in (
        errno.EPIPE,
        errno.EINVAL,
        errno.ECONNRESET,
    )


# ---------------------------------------------------------------------------
# Transport facade
# ---------------------------------------------------------------------------


class SshTarget:
    """Connection facade shared by the backend and the lifecycle helpers."""

    def __init__(
        self,
        profile: SshTargetProfile,
        timeout_seconds: float = 30.0,
        ssh_executable: str = "ssh",
        extra_options: tuple[tuple[str, str], ...] = (),
    ) -> None:
        self.profile = profile
        self.timeout_seconds = max(float(timeout_seconds), 1.0)
        self.ssh_executable = ssh_executable
        self.extra_options = tuple(extra_options)

    def _argv(self, command: bytes) -> list[bytes | str]:
        options: list[tuple[str, str]] = [
            # A reused master skips authentication and host-key verification.
            # Each operation must verify its own configured trust/credentials.
            ("ControlMaster", "no"),
            ("ControlPath", "none"),
            ("StrictHostKeyChecking", "yes"),
            ("BatchMode", "yes"),
            ("ConnectTimeout", str(int(self.timeout_seconds))),
            ("ServerAliveInterval", str(SERVER_ALIVE_INTERVAL)),
            ("ServerAliveCountMax", str(SERVER_ALIVE_COUNT_MAX)),
        ]
        options.extend(self.extra_options)
        argv: list[bytes | str] = [self.ssh_executable]
        for key, value in options:
            argv.extend(["-o", f"{key}={value}"])
        argv.extend(["-p", str(self.profile.port)])
        argv.append(self.profile.destination())
        argv.append(command)
        return argv

    def run(
        self,
        op_id: str,
        script: bytes,
        stdin_source: Iterable[bytes] | None = None,
        stdout_limit: int = DEFAULT_STDOUT_LIMIT,
    ) -> RemoteResponse:
        result = _spawn(self._argv(_remote_command(script)), stdin_source, stdout_limit)
        if result.stdout_overflow:
            raise SshProtocolError("remote response exceeded the supported size limit")
        stderr_tail = result.stderr_tail.decode("utf-8", "replace")
        return parse_response(result.stdout, op_id, result.returncode, stderr_tail)

    def run_lossless(
        self,
        op_id: str,
        script: bytes,
        stdin_source: Iterable[bytes] | None = None,
        stdout_limit: int = DEFAULT_STDOUT_LIMIT,
    ) -> RemoteResponse:
        """Run one operation, translating transport loss to SshConnectionError."""
        try:
            return self.run(op_id, script, stdin_source, stdout_limit)
        except SshProtocolError as exc:
            if "exceeded the supported size" in str(exc):
                raise
            raise SshConnectionError(
                f"remote response incomplete; operation result is indeterminate: {exc}"
            ) from exc


# ---------------------------------------------------------------------------
# stat handling
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RemoteStatRecord:
    """A remote stat observation with real nanosecond attributes.

    ``os.stat_result`` built from a Python sequence leaves the ``*_ns``
    fields unset, so the nanosecond values are carried explicitly and used
    for before/after identity comparisons.
    """

    entry: os.stat_result
    atime_ns: int
    mtime_ns: int
    ctime_ns: int

    def identity(self) -> tuple:
        return (
            self.entry.st_dev,
            self.entry.st_ino,
            self.entry.st_size,
            self.mtime_ns,
            self.ctime_ns,
        )


def parse_remote_stat(token: bytes) -> os.stat_result:
    """Parse one remote stat token into ``os.stat_result`` for callers."""
    return parse_stat_record(token).entry


def parse_stat_record(token: bytes) -> RemoteStatRecord:
    """Parse one pipe-separated remote stat token."""
    parts = token.split(b"|")
    if len(parts) != 10:
        raise SshProtocolError("remote stat record has an unexpected field count")
    try:
        dev = int(parts[0])
        ino = int(parts[1])
        mode = int(parts[2], 16)
        nlink = int(parts[3])
        uid = int(parts[4])
        gid = int(parts[5])
        size = int(parts[6])
        times_ns = []
        for part in parts[7:]:
            seconds_text, _, fraction = part.partition(b".")
            seconds = int(seconds_text)
            fraction = (fraction + b"000000000")[:9]
            times_ns.append(seconds * 1_000_000_000 + int(fraction or b"0"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise SshProtocolError("remote stat record is malformed") from exc
    atime_ns, mtime_ns, ctime_ns = times_ns
    entry = os.stat_result(
        (
            mode,
            ino,
            dev,
            nlink,
            uid,
            gid,
            size,
            atime_ns / 1_000_000_000,
            mtime_ns / 1_000_000_000,
            ctime_ns / 1_000_000_000,
        )
    )
    return RemoteStatRecord(
        entry=entry, atime_ns=atime_ns, mtime_ns=mtime_ns, ctime_ns=ctime_ns
    )


def _stat_identity(record: RemoteStatRecord) -> tuple:
    return record.identity()


def _find_pairs(tokens: list[bytes]) -> Iterator[tuple[bytes, bytes]]:
    """Iterate ``(type, path)`` pairs from a find-produced token body."""
    index = 0
    while index < len(tokens):
        if index + 1 >= len(tokens):
            raise SshProtocolError("directory enumeration response is truncated")
        yield tokens[index], tokens[index + 1]
        index += 2


# ---------------------------------------------------------------------------
# Remote operation builders
# ---------------------------------------------------------------------------


def _op_capabilities(absolute_root: bytes) -> tuple[str, bytes]:
    quoted_root = _text(posix_quote(absolute_root))
    lines: list[str] = [
        f"if [ ! -e {quoted_root} ] && [ ! -L {quoted_root} ]; then"
        " _fail 'target root does not exist on the server'; fi\n",
        _require_real_directory(absolute_root),
        "_mdma_utils=''\n_mdma_missing=''\n",
        "fstype=''\ndevice=''\n",
    ]
    for util in REMOTE_UTILITIES:
        lines.extend(
            [
                f"if command -v {util} >/dev/null 2>&1; then\n",
                "  _mdma_utils=\"$_mdma_utils " + util + "\"\n",
                "else\n",
                "  _mdma_missing=\"$_mdma_missing " + util + "\"\n",
                "fi\n",
            ]
        )
    # Optional enrichment: a missing utility is reported in the frame instead
    # of aborting the probe, so diagnostics can name every missing operation.
    lines.append(
        "if command -v stat >/dev/null 2>&1; then"
        f" fstype=$(stat -f -c %T -- {quoted_root} 2>/dev/null || :);"
        f" device=$(stat -c %d -- {quoted_root} 2>/dev/null || :);"
        " fi\n"
    )
    lines.append(_ok_frame("capabilities"))
    lines.append("for _u in $_mdma_utils; do printf 'util\\0%s\\0' \"$_u\"; done\n")
    lines.append(
        "for _m in $_mdma_missing; do printf 'missing\\0%s\\0' \"$_m\"; done\n"
    )
    lines.append("printf 'fstype\\0%s\\0device\\0%s\\0' \"$fstype\" \"$device\"\n")
    lines.append(
        f"if command -v find >/dev/null 2>&1; then"
        f" find {quoted_root} -maxdepth 0 -printf '%y\\0%p\\0'; fi\n"
    )
    lines.append("printf 'end\\0'\n")
    return "capabilities", _operation_script("capabilities", "\n".join(lines))


def _op_stat(absolute_path: bytes) -> tuple[str, bytes]:
    quoted = _text(posix_quote(absolute_path))
    body = (
        f"if [ -e {quoted} ] || [ -L {quoted} ]; then\n"
        + _ok_frame("stat")
        + "  printf 'entry\\0'\n"
        + "  " + _stat_tokens(absolute_path) + "\n"
        + "  printf '\\0end\\0'\n"
        + "else\n"
        + _ok_frame("stat")
        + "  printf 'missing\\0yes\\0end\\0'\n"
        + "fi\n"
    )
    return "stat", _operation_script("stat", body)


def _op_list(absolute_dir: bytes) -> tuple[str, bytes]:
    body = (
        _require_real_directory(absolute_dir)
        + _ok_frame("list")
        + f"find {_text(posix_quote(absolute_dir))} -mindepth 1 -maxdepth 1 -printf '%y\\0%p\\0'\n"
        + "printf 'end\\0'\n"
    )
    return "list", _operation_script("list", body)


def _op_receipts(absolute_root: bytes) -> tuple[str, bytes]:
    receipt_dir = os.path.join(absolute_root, METADATA_DIR, RECEIPTS_DIR)
    body = (
        f"if [ ! -e {_text(posix_quote(receipt_dir))} ]; then\n"
        + _ok_frame("receipts")
        + "  printf 'absent\\0yes\\0end\\0'\n"
        + "  exit 0\n"
        + "fi\n"
        + _require_real_directory(receipt_dir)
        + _ok_frame("receipts")
        + f"find {_text(posix_quote(receipt_dir))} -printf '%y\\0%p\\0'\n"
        + "printf 'end\\0'\n"
    )
    return "receipts", _operation_script("receipts", body)


def _op_read_receipt(absolute_path: bytes) -> tuple[str, bytes]:
    body = (
        _require_regular_file(absolute_path)
        + "before=$(" + _stat_tokens(absolute_path) + ")\n"
        + _ok_frame("read-receipt")
        + "printf 'data\\0'\n"
        + "cat -- " + _text(posix_quote(absolute_path)) + "\n"
        + "printf '\\0'\n"
        + "after=$(" + _stat_tokens(absolute_path) + ")\n"
        + "printf 'before\\0%s\\0after\\0%s\\0end\\0' \"$before\" \"$after\"\n"
    )
    return "read-receipt", _operation_script("read-receipt", body)


def _directory_chain(relative: bytes) -> list[bytes]:
    """Every prefix of a relative directory path, shallowest first."""
    chain: list[bytes] = []
    current = b""
    for component in relative.split(b"/"):
        current = current + b"/" + component if current else component
        chain.append(current)
    return chain


def _op_mkdirs(relative_dirs: list[bytes], absolute_root: bytes) -> tuple[str, bytes]:
    """Create each directory and its missing ancestors, then synchronize them."""
    lines: list[str] = []
    created: set[bytes] = set()
    for relative in relative_dirs:
        for ancestor in _directory_chain(relative):
            if ancestor in created:
                continue
            created.add(ancestor)
            absolute = _absolute_for(absolute_root, ancestor)
            quoted = _text(posix_quote(absolute))
            parent = (
                _absolute_for(absolute_root, ancestor.rsplit(b"/", 1)[0])
                if b"/" in ancestor
                else absolute_root
            )
            lines.extend(
                [
                    f"mkdir -- {quoted} 2>/dev/null || [ -d {quoted} ]\n",
                    f"[ ! -L {quoted} ] && [ -d {quoted} ]"
                    " || _fail 'refusing to use a non-directory path'\n",
                    _sync_line(absolute),
                    _sync_line(parent),
                ]
            )
    lines.append(_ok_frame("mkdirs"))
    lines.append("printf 'end\\0'\n")
    return "mkdirs", _operation_script("mkdirs", "\n".join(lines))


def _op_create_staging(
    absolute_root: bytes,
    job_dir_rel: bytes,
    attempt_dir_rel: bytes,
    owner_json: str,
) -> tuple[str, bytes]:
    job_abs = os.path.join(absolute_root, job_dir_rel)
    attempt_abs = os.path.join(absolute_root, attempt_dir_rel)
    owner_abs = os.path.join(attempt_abs, b"owner.json")
    data_abs = os.path.join(attempt_abs, b"data")
    metadata_abs = os.path.join(absolute_root, METADATA_DIR)
    staging_abs = os.path.join(absolute_root, METADATA_DIR, STAGING_DIR)
    body = (
        _require_real_directory(absolute_root)
        + f"mkdir -- {_text(posix_quote(metadata_abs))} 2>/dev/null"
        f" || [ -d {_text(posix_quote(metadata_abs))} ]\n"
        + _require_real_directory(metadata_abs)
        + f"mkdir -- {_text(posix_quote(staging_abs))} 2>/dev/null"
        f" || [ -d {_text(posix_quote(staging_abs))} ]\n"
        + _require_real_directory(staging_abs)
        + f"mkdir -- {_text(posix_quote(job_abs))} 2>/dev/null"
        f" || [ -d {_text(posix_quote(job_abs))} ]\n"
        + _require_real_directory(job_abs)
        + f"mkdir -- {_text(posix_quote(attempt_abs))}"
        " || _fail 'staging attempt already exists'\n"
        + "umask 077\n"
        + f"printf %s {_ascii(posix_quote(owner_json))}"
        f" > {_text(posix_quote(owner_abs))}\n"
        + f"if [ -e {_text(posix_quote(data_abs))} ]; then"
        " _fail 'staging data file already exists'; fi\n"
        + f": > {_text(posix_quote(data_abs))}\n"
        + _sync_line(attempt_abs)
        + _sync_line(job_abs)
        + _ok_frame("create-staging")
        + "printf 'end\\0'\n"
    )
    return "create-staging", _operation_script("create-staging", body)


def _op_write(absolute_path: bytes) -> tuple[str, bytes]:
    body = (
        _require_regular_file(absolute_path)
        + _ok_frame("write")
        + "cat -- >> " + _text(posix_quote(absolute_path)) + "\n"
        + "printf 'end\\0'\n"
    )
    return "write", _operation_script("write", body)


def _op_flush(absolute_root: bytes, relative: bytes) -> tuple[str, bytes]:
    absolute = _absolute_for(absolute_root, relative)
    lines = [_require_regular_file(absolute), _sync_line(absolute)]
    for ancestor in _deep_to_root(relative):
        lines.append(_sync_line(_absolute_for(absolute_root, ancestor)))
    lines.append(_ok_frame("flush"))
    lines.append("printf 'end\\0'\n")
    return "flush", _operation_script("flush", "\n".join(lines))


def _op_sync_existing(absolute_root: bytes, relative: bytes) -> tuple[str, bytes]:
    absolute = _absolute_for(absolute_root, relative)
    lines = [
        _require_regular_file(absolute),
        "before=$(" + _stat_tokens(absolute) + ")\n",
        _sync_line(absolute),
        # The file name may have become visible before its directory entry was
        # synchronized, so the whole ancestor chain is synchronized as well.
    ]
    for ancestor in _deep_to_root(relative):
        lines.append(_sync_line(_absolute_for(absolute_root, ancestor)))
    lines.append("after=$(" + _stat_tokens(absolute) + ")\n")
    lines.append(_ok_frame("sync"))
    lines.append(
        "printf 'before\\0%s\\0after\\0%s\\0end\\0' \"$before\" \"$after\"\n"
    )
    return "sync", _operation_script("sync", "\n".join(lines))


def _op_hash(absolute_root: bytes, relative: bytes) -> tuple[str, bytes]:
    absolute = _absolute_for(absolute_root, relative)
    lines: list[str] = [
        _require_real_directory(_absolute_for(absolute_root, ancestor))
        for ancestor in _ancestor_paths(relative)
    ]
    lines.append(_require_regular_file(absolute))
    lines.append("before=$(" + _stat_tokens(absolute) + ")\n")
    # ``sha256sum`` reads the file itself: a read error makes the command fail
    # and the frame is never completed, instead of a masked partial stream.
    lines.append("digest=$(sha256sum -- " + _text(posix_quote(absolute)) + ")\n")
    lines.append("after=$(" + _stat_tokens(absolute) + ")\n")
    lines.append(_ok_frame("hash"))
    lines.append(
        "printf 'digest\\0%s\\0before\\0%s\\0after\\0%s\\0end\\0'"
        " \"$digest\" \"$before\" \"$after\"\n"
    )
    return "hash", _operation_script("hash", "\n".join(lines))


def _op_publish(
    absolute_root: bytes,
    staging_rel: bytes,
    destination_rel: bytes,
) -> tuple[str, bytes]:
    staging_abs = os.path.join(absolute_root, staging_rel)
    dest_abs = os.path.join(absolute_root, destination_rel)
    lines: list[str] = [_require_regular_file(staging_abs)]
    for ancestor in _ancestor_paths(destination_rel):
        absolute = _absolute_for(absolute_root, ancestor)
        quoted = _text(posix_quote(absolute))
        parent = (
            _absolute_for(absolute_root, ancestor.rsplit(b"/", 1)[0])
            if b"/" in ancestor
            else absolute_root
        )
        lines.append(f"mkdir -- {quoted} 2>/dev/null || [ -d {quoted} ]\n")
        lines.append(
            f"[ ! -L {quoted} ] && [ -d {quoted} ]"
            " || _fail 'refusing to use a non-directory path'\n"
        )
        lines.append(_sync_line(absolute))
        lines.append(_sync_line(parent))
    quoted_dest = _text(posix_quote(dest_abs))
    lines.append(
        f"if [ -e {quoted_dest} ] || [ -L {quoted_dest} ]; then"
        " _fail_exists 'destination already exists'; fi\n"
    )
    lines.append(
        "ln -T -- " + _text(posix_quote(staging_abs)) + " " + quoted_dest
        + " || { if [ -e " + quoted_dest + " ] || [ -L " + quoted_dest + " ]; then"
        " _fail_exists 'destination already exists';"
        " else _fail 'publication failed'; fi; }\n"
    )
    lines.append(f"[ -f {quoted_dest} ] || _fail 'published entry is not a regular file'\n")
    for ancestor in _deep_to_root(destination_rel):
        lines.append(_sync_line(_absolute_for(absolute_root, ancestor)))
    lines.append(_ok_frame("publish"))
    lines.append("printf 'end\\0'\n")
    return "publish", _operation_script("publish", "\n".join(lines))


def _op_write_marker(attempt_abs: bytes, marker_json: str) -> tuple[str, bytes]:
    marker_abs = os.path.join(attempt_abs, b"complete.json")
    body = (
        f"if [ -e {_text(posix_quote(marker_abs))} ]; then"
        " _fail 'completion marker already exists'; fi\n"
        + f"printf %s {_ascii(posix_quote(marker_json))}"
        f" > {_text(posix_quote(marker_abs))}\n"
        + _sync_line(marker_abs)
        + _sync_line(attempt_abs)
        + _ok_frame("write-marker")
        + "printf 'end\\0'\n"
    )
    return "write-marker", _operation_script("write-marker", body)


def _op_cleanup(attempt_abs: bytes, job_abs: bytes, file_names: list[bytes]) -> tuple[str, bytes]:
    staging_abs = os.path.dirname(job_abs)
    file_list = " ".join(
        _text(posix_quote(os.path.join(attempt_abs, name))) for name in file_names
    )
    body = (
        _require_real_directory(attempt_abs)
        + f"rm -- {file_list}\n"
        + f"rm -d -- {_text(posix_quote(attempt_abs))}\n"
        + f"rm -d -- {_text(posix_quote(job_abs))} 2>/dev/null || :\n"
        + _sync_line(staging_abs)
        + _ok_frame("cleanup")
        + "printf 'end\\0'\n"
    )
    return "cleanup", _operation_script("cleanup", body)


def _op_identity_write(
    absolute_root: bytes, identity_json: str, scratch_name: bytes
) -> tuple[str, bytes]:
    metadata_abs = os.path.join(absolute_root, METADATA_DIR)
    identity_abs = os.path.join(metadata_abs, IDENTITY_NAME)
    scratch_abs = os.path.join(metadata_abs, scratch_name)
    # The scratch path travels through one shell variable: the trap body must
    # stay a constant string, because a quoted path embedded inside a quoted
    # trap would lose its protection and could be executed as shell code.
    body = (
        _require_real_directory(metadata_abs)
        + "_mdma_identity_scratch=" + _text(posix_quote(scratch_abs)) + "\n"
        + "trap 'rm -- \"$_mdma_identity_scratch\" 2>/dev/null || :' EXIT\n"
        + 'if [ -e "$_mdma_identity_scratch" ]; then'
        " _fail 'identity scratch file already exists'; fi\n"
        # The scratch file is unique to this call, so no concurrent
        # initializer can rewrite the inode that becomes ``target.json``.
        + f"printf %s {_ascii(posix_quote(identity_json))}"
        ' > "$_mdma_identity_scratch"\n'
        + 'sync -- "$_mdma_identity_scratch"\n'
        + 'ln -T -- "$_mdma_identity_scratch" ' + _text(posix_quote(identity_abs))
        + " || _fail 'target identity already exists'\n"
        + _sync_line(metadata_abs)
        + 'rm -- "$_mdma_identity_scratch"\n'
        + _sync_line(metadata_abs)
        + _ok_frame("identity")
        + "printf 'end\\0'\n"
    )
    return "identity", _operation_script("identity", body)


def _op_read_identity(absolute_root: bytes) -> tuple[str, bytes]:
    identity_abs = os.path.join(absolute_root, METADATA_DIR, IDENTITY_NAME)
    quoted = _text(posix_quote(identity_abs))
    body = (
        f"if [ ! -e {quoted} ]; then\n"
        + _ok_frame("identity")
        + "  printf 'absent\\0yes\\0end\\0'\n"
        + "  exit 0\n"
        + "fi\n"
        + f"[ -f {quoted} ] && [ ! -L {quoted } ]"
        " || _fail 'target identity is not a regular file'\n"
        + _ok_frame("identity")
        + "printf 'data\\0'\n"
        + "cat -- " + quoted + "\n"
        + "printf '\\0end\\0'\n"
    )
    return "identity", _operation_script("identity", body)


def _op_init_probe(absolute_root: bytes, probe_id: str) -> tuple[str, bytes]:
    staging_abs = os.path.join(absolute_root, METADATA_DIR, STAGING_DIR)
    probe_dir = os.path.join(staging_abs, f".probe-{probe_id}".encode("ascii"))
    probe_file = os.path.join(probe_dir, b"probe")
    probe_link = os.path.join(probe_dir, b"probe.link")
    body = (
        _require_real_directory(staging_abs)
        + f"mkdir -- {_text(posix_quote(probe_dir))}\n"
        + "printf %s 'mdma-target-capability-probe' > "
        + _text(posix_quote(probe_file)) + "\n"
        + _sync_line(probe_file)
        + "ln -T -- " + _text(posix_quote(probe_file))
        + " " + _text(posix_quote(probe_link)) + "\n"
        + "ino1=$(stat -c %i -- " + _text(posix_quote(probe_file)) + ")\n"
        + "ino2=$(stat -c %i -- " + _text(posix_quote(probe_link)) + ")\n"
        + "[ -n \"$ino1\" ] && [ \"$ino1\" = \"$ino2\" ]"
        " || _fail 'hardlink capability probe did not preserve file identity'\n"
        + _sync_line(probe_dir)
        + _sync_line(staging_abs)
        + "rm -- " + _text(posix_quote(probe_link))
        + " " + _text(posix_quote(probe_file)) + "\n"
        + "rm -d -- " + _text(posix_quote(probe_dir)) + "\n"
        + _sync_line(staging_abs)
        + _ok_frame("init-probe")
        + "printf 'end\\0'\n"
    )
    return "init-probe", _operation_script("init-probe", body)


# ---------------------------------------------------------------------------
# Capability diagnostics
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RemoteCapabilities:
    """Read-only view of the utilities a remote server provides."""

    filesystem_type: str
    device: int
    present: frozenset[str]
    missing: tuple[str, ...]

    def require_complete(self) -> None:
        """Reject the target when any mandatory operation is unsupported."""
        if self.missing:
            details = ", ".join(
                f"{utility} ({REMOTE_UTILITIES[utility]})" for utility in self.missing
            )
            raise TargetError(
                "remote server lacks required utilities; mdma installs no "
                f"helper automatically. missing: {details}"
            )


def parse_capabilities(response: RemoteResponse, expected_root: bytes) -> RemoteCapabilities:
    fields = response.fields
    present: set[str] = set()
    missing: list[str] = []
    body = response.body_tokens()
    index = 0
    while index + 1 < len(body) and body[index] in (b"util", b"missing"):
        key = body[index]
        value = body[index + 1].decode("ascii")
        if key == b"util":
            present.add(value)
        else:
            missing.append(value)
        index += 2
    # The root entry probe is emitted last and needs a working ``find``;
    # without one the root was still validated by the shell test.
    if len(body) >= 2 and body[-2] == b"d" and body[-1] != expected_root:
        raise SshProtocolError("capability response root entry is inconsistent")
    if not missing:
        if not fields.get(b"fstype") or not fields.get(b"device"):
            raise SshProtocolError("capability response is incomplete")
    try:
        device = int(fields.get(b"device", b"0") or b"0")
    except ValueError as exc:
        raise SshProtocolError("capability response device field is malformed") from exc
    return RemoteCapabilities(
        filesystem_type=fields.get(b"fstype", b"").decode("utf-8", "replace"),
        device=device,
        present=frozenset(present),
        missing=tuple(missing),
    )


# ---------------------------------------------------------------------------
# Backend
# ---------------------------------------------------------------------------


@dataclass
class _AttemptState:
    job_id: str
    attempt_id: str
    attempt_dir_rel: bytes
    data_rel: bytes
    written: bool = False
    #: True when a write operation ended with an observed remote result.
    write_observed: bool = False
    published: bool = False
    #: True when a lost acknowledgement makes the attempt result unknown.
    ambiguous: bool = False
    released: bool = False


class _StreamingHash:
    """Incremental SHA-256 over streamed bytes with a byte counter."""

    def __init__(self) -> None:
        self._digest = hashlib.sha256()
        self.byte_count = 0

    def update(self, block: bytes) -> None:
        self._digest.update(block)
        self.byte_count += len(block)

    def hexdigest(self) -> str:
        return self._digest.hexdigest()


class SshTargetBackend:
    """Backend implementing the verified-import target contract over SSH."""

    def __init__(
        self,
        profile: SshTargetProfile,
        timeout_seconds: float = 30.0,
        ssh_executable: str = "ssh",
        extra_options: tuple[tuple[str, str], ...] = (),
    ) -> None:
        self.profile = profile
        self.root = profile.root
        self._transport = SshTarget(profile, timeout_seconds, ssh_executable, extra_options)
        self._attempts: dict[str, _AttemptState] = {}

    # -- helpers ----------------------------------------------------------

    def normalized_root(self) -> bytes:
        return os.path.normpath(self.root)

    def root_matches(self, stored_root: bytes) -> bool:
        return os.path.normpath(stored_root) == self.normalized_root()

    def _absolute(self, relative_path: bytes) -> bytes:
        return os.path.join(self.root, self._relative_path(relative_path))

    def _relative_path(self, relative_path: bytes) -> bytes:
        if not isinstance(relative_path, bytes):
            raise TypeError("backend paths must be raw bytes")
        if (
            not relative_path
            or relative_path.startswith(b"/")
            or b"\x00" in relative_path
            or any(part in (b"", b".", b"..") for part in relative_path.split(b"/"))
        ):
            raise TargetError("backend path must be a normalized root-relative path")
        return relative_path

    def _run_op(
        self,
        op_id: str,
        script: bytes,
        stdin_source=None,
        stdout_limit: int = DEFAULT_STDOUT_LIMIT,
    ) -> RemoteResponse:
        return self._transport.run_lossless(op_id, script, stdin_source, stdout_limit)

    def _check_ancestors(self, relative_path: bytes) -> None:
        """Verify that every ancestor is a real directory on the server."""
        for ancestor in _ancestor_paths(relative_path):
            entry = self.stat_entry(ancestor)
            if entry is None:
                raise TargetError("required parent directory does not exist on the target")
            if stat.S_ISLNK(entry.st_mode) or not stat.S_ISDIR(entry.st_mode):
                raise TargetError("target path contains a symlink or non-directory component")

    # -- contract: validation ---------------------------------------------

    def capabilities(self) -> RemoteCapabilities:
        op_id, script = _op_capabilities(self.root)
        return parse_capabilities(self._run_op(op_id, script), self.root)

    def validate(self) -> TargetCapabilities:
        capabilities = self.capabilities()
        capabilities.require_complete()
        identity = self._read_identity()
        hardlinks = file_fsync = directory_fsync = None
        if identity is not None:
            caps = identity["capabilities"]
            hardlinks = bool(caps["hardlinks"])
            file_fsync = bool(caps["file_fsync"])
            directory_fsync = bool(caps["directory_fsync"])
        return TargetCapabilities(
            filesystem_type=capabilities.filesystem_type,
            device=capabilities.device,
            hardlinks=hardlinks,
            file_fsync=file_fsync,
            directory_fsync=directory_fsync,
        )

    # -- identity ---------------------------------------------------------

    def _read_identity(self) -> dict | None:
        op_id, script = _op_read_identity(self.root)
        response = self._run_op(op_id, script)
        if b"absent" in response.fields:
            return None
        data = response.fields.get(b"data")
        if data is None:
            raise SshProtocolError("identity response is missing its data field")
        return parse_target_identity(data)

    # -- contract: read-only observation -----------------------------------

    def stat_entry(self, relative_path: bytes) -> os.stat_result | None:
        relative_path = self._relative_path(relative_path)
        op_id, script = _op_stat(self._absolute(relative_path))
        response = self._run_op(op_id, script)
        if b"missing" in response.fields:
            return None
        data = response.fields.get(b"entry")
        if data is None:
            raise SshProtocolError("stat response is missing its entry field")
        return parse_remote_stat(data)

    def list_entries(self, relative_path: bytes = b"") -> list[bytes]:
        absolute = (
            self._absolute(self._relative_path(relative_path)) if relative_path else self.root
        )
        op_id, script = _op_list(absolute)
        response = self._run_op(op_id, script)
        names: list[bytes] = []
        for _entry_type, path in _find_pairs(response.body_tokens()):
            names.append(path.rsplit(b"/", 1)[-1])
        return sorted(names)

    def receipt_paths(self, job_id: str | None = None) -> list[bytes]:
        if job_id is not None:
            try:
                if str(uuid.UUID(job_id)) != job_id:
                    raise ValueError
            except (ValueError, AttributeError) as exc:
                raise TargetError("job identifier must be a canonical UUID") from exc
        receipt_root = os.path.join(self.root, METADATA_DIR, RECEIPTS_DIR)
        op_id, script = _op_receipts(self.root)
        response = self._run_op(op_id, script)
        if b"absent" in response.fields:
            return []
        pairs = list(_find_pairs(response.body_tokens()))
        if not pairs or pairs[0] != (b"d", receipt_root):
            raise SshProtocolError("receipt enumeration did not report its root")
        scan_root = (
            os.path.join(receipt_root, job_id.encode("ascii"))
            if job_id is not None
            else receipt_root
        )
        found: list[bytes] = []

        def walk(index: int, directory: bytes) -> int:
            while index < len(pairs):
                entry_type, path = pairs[index]
                parent = path.rsplit(b"/", 1)[0] if b"/" in path else path
                if parent != directory:
                    return index
                name = path.rsplit(b"/", 1)[-1]
                if entry_type == b"d":
                    # The recursive call returns the first pair outside the
                    # subtree, which is exactly where this loop continues.
                    index = walk(index + 1, path)
                elif entry_type == b"f":
                    if not name.endswith(b".json"):
                        raise TargetError("receipt tree contains an unsupported entry")
                    found.append(os.path.relpath(path, self.root))
                    index += 1
                else:
                    raise TargetError("receipt tree contains a symlink or unsupported entry")
            return index

        start = next((k for k, (_t, p) in enumerate(pairs) if p == scan_root), None)
        if start is None:
            return []
        if pairs[start][0] != b"d":
            raise TargetError("receipt scan root is not a real directory")
        walk(start + 1, scan_root)
        return sorted(found)

    def read_receipt(self, relative_path: bytes) -> bytes:
        relative_path = self._relative_path(relative_path)
        if not relative_path.startswith(b".mdma/receipts/"):
            raise TargetError("receipt path is outside the owned receipt directory")
        self._check_ancestors(relative_path)
        op_id, script = _op_read_receipt(self._absolute(relative_path))
        response = self._run_op(op_id, script)
        data = response.fields.get(b"data")
        if data is None:
            raise SshProtocolError("receipt response is missing its data field")
        before = parse_stat_record(response.fields[b"before"])
        after = parse_stat_record(response.fields[b"after"])
        if _stat_identity(before) != _stat_identity(after) or before.entry.st_size != len(data):
            raise TargetError("receipt changed while it was being read")
        return data

    def read_receipts(self, job_id: str | None = None) -> list[bytes]:
        return [self.read_receipt(path) for path in self.receipt_paths(job_id)]

    # -- contract: staging --------------------------------------------------

    def _validate_identifiers(self, job_id: str, attempt_id: str) -> None:
        for identifier in (job_id, attempt_id):
            try:
                if str(uuid.UUID(identifier)) != identifier:
                    raise ValueError
            except (ValueError, AttributeError) as exc:
                raise TargetError("job and attempt identifiers must be canonical UUIDs") from exc

    def create_staging(self, job_id: str, attempt_id: str) -> bytes:
        self._validate_identifiers(job_id, attempt_id)
        if attempt_id in self._attempts:
            raise TargetError("staging attempt is already owned by this backend")
        job_dir_rel = os.path.join(METADATA_DIR, STAGING_DIR, job_id.encode("ascii"))
        attempt_dir_rel = os.path.join(job_dir_rel, attempt_id.encode("ascii"))
        owner = {
            "schema": "mdma.staging-owner",
            "version": 1,
            "job_id": job_id,
            "attempt_id": attempt_id,
            "pid": os.getpid(),
        }
        owner_json = json.dumps(owner, sort_keys=True, separators=(",", ":"))
        op_id, script = _op_create_staging(self.root, job_dir_rel, attempt_dir_rel, owner_json)
        self._run_op(op_id, script)
        state = _AttemptState(
            job_id=job_id,
            attempt_id=attempt_id,
            attempt_dir_rel=attempt_dir_rel,
            data_rel=os.path.join(attempt_dir_rel, b"data"),
        )
        self._attempts[attempt_id] = state
        return self._absolute(state.data_rel)

    def _attempt_for_staging(self, staging_path: bytes) -> _AttemptState:
        absolute = os.path.abspath(staging_path)
        try:
            relative = os.path.relpath(absolute, self.root)
        except ValueError as exc:
            raise TargetError("staging path is outside the target root") from exc
        relative = self._relative_path(relative)
        if not relative.startswith(b".mdma/staging/"):
            raise TargetError("staging path is outside the owned staging directory")
        parts = relative.split(b"/")
        if len(parts) != 5 or parts[4] != b"data":
            raise TargetError("staging path does not reference an attempt data file")
        attempt_id = parts[3].decode("ascii", "replace")
        state = self._attempts.get(attempt_id)
        if state is None or state.data_rel != relative:
            raise TargetError("staging attempt is not owned by this backend")
        return state

    def release_staging(self, staging_path: bytes) -> None:
        state = self._attempt_for_staging(staging_path)
        state.released = True

    # -- contract: writes ----------------------------------------------------

    def write(self, staging_path: bytes, data: bytes) -> int:
        state = self._attempt_for_staging(staging_path)
        if state.ambiguous:
            raise TargetError("staging attempt has an ambiguous result and must not be reused")
        op_id, script = _op_write(self._absolute(state.data_rel))
        view = memoryview(data)

        def chunks() -> Iterator[bytes]:
            for offset in range(0, len(view), CHUNK_SIZE):
                yield view[offset:offset + CHUNK_SIZE]

        try:
            self._run_op(op_id, script, stdin_source=chunks())
        except SshConnectionError:
            state.ambiguous = True
            raise
        state.written = True
        state.write_observed = True
        return len(data)

    def stage_from_source(
        self,
        staging_path: bytes,
        source_path: bytes,
        expected: SourceSnapshot,
        mode: int = 0o644,
    ) -> tuple[str, int]:
        """Stream one source file into staging and hash the transferred bytes.

        Returns ``(sha256_hex, byte_count)`` of the bytes handed to the remote
        writer. Remote content is verified separately by a complete
        server-side read; the local send digest or the SSH exit status alone
        never constitutes verification. The shared source checks apply here
        too: the path is opened without following a symlink and its complete
        snapshot is re-checked before and after the stream, so a replaced or
        modified source raises ``SourceChangedError`` instead of transferring
        different files. ``mode`` is accepted for parity with the local
        backend because ``chmod`` is not a mandatory remote utility.
        """
        del mode
        state = self._attempt_for_staging(staging_path)
        if state.ambiguous:
            raise TargetError("staging attempt has an ambiguous result and must not be reused")
        op_id, script = _op_write(self._absolute(state.data_rel))
        digest = _StreamingHash()

        def chunks() -> Iterator[bytes]:
            for block in iterate_source_chunks(source_path, expected, CHUNK_SIZE):
                digest.update(block)
                yield block

        try:
            self._run_op(op_id, script, stdin_source=chunks())
        except SshConnectionError:
            state.ambiguous = True
            raise
        state.written = True
        state.write_observed = True
        actual = digest.hexdigest()
        if actual != expected.sha256 or digest.byte_count != expected.size:
            raise SourceChangedError("source bytes differ from the initial full-file hash")
        return actual, digest.byte_count

    def flush(self, staging_path: bytes) -> None:
        state = self._attempt_for_staging(staging_path)
        if state.ambiguous:
            raise TargetError("staging attempt has an ambiguous result and must not be reused")
        op_id, script = _op_flush(self.root, state.data_rel)
        self._run_op(op_id, script)

    # -- contract: verification -----------------------------------------------

    def hash(self, relative_path: bytes) -> tuple[str, int, os.stat_result, os.stat_result]:
        relative_path = self._relative_path(relative_path)
        op_id, script = _op_hash(self.root, relative_path)
        try:
            response = self._run_op(op_id, script)
        except SshConnectionError as exc:
            raise SshConnectionError(
                "remote hash did not complete; verification result is "
                f"indeterminate: {exc.strerror or exc}"
            ) from exc
        digest_text = response.fields.get(b"digest", b"")
        # ``sha256sum`` prefixes the whole line with a backslash when the file
        # name needs escaping; the digest is still the first whitespace-separated
        # field after an optional leading backslash.
        if digest_text.startswith(b"\\"):
            digest_text = digest_text[1:]
        digest_parts = digest_text.split()
        if not digest_parts or len(digest_parts[0]) != 64:
            raise SshProtocolError("remote hash response does not contain a valid digest")
        digest = digest_parts[0].decode("ascii", "replace").lower()
        if any(char not in "0123456789abcdef" for char in digest):
            raise SshProtocolError("remote hash response contains an invalid digest")
        before = parse_stat_record(response.fields[b"before"])
        after = parse_stat_record(response.fields[b"after"])
        if _stat_identity(before) != _stat_identity(after):
            raise TargetIntegrityError("target file changed while it was being hashed")
        if not stat.S_ISREG(before.entry.st_mode):
            raise TargetError("target hash path is not a regular file")
        return digest, before.entry.st_size, before.entry, after.entry

    def sync_existing(self, relative_path: bytes) -> None:
        relative_path = self._relative_path(relative_path)
        entry = self.stat_entry(relative_path)
        if entry is None:
            raise TargetError("existing target candidate parent does not exist")
        if stat.S_ISLNK(entry.st_mode) or not stat.S_ISREG(entry.st_mode):
            raise TargetError("existing target candidate is not a regular file")
        op_id, script = _op_sync_existing(self.root, relative_path)
        response = self._run_op(op_id, script)
        before = parse_stat_record(response.fields[b"before"])
        after = parse_stat_record(response.fields[b"after"])
        if _stat_identity(before) != _stat_identity(after):
            raise TargetError("existing target candidate changed during synchronization")

    # -- contract: publication -------------------------------------------------

    def publish_no_replace(self, staging_path: bytes, destination: bytes) -> None:
        state = self._attempt_for_staging(staging_path)
        if state.ambiguous:
            raise TargetError("staging attempt has an ambiguous result and must not be reused")
        destination = self._relative_path(destination)
        op_id, script = _op_publish(self.root, state.data_rel, destination)
        try:
            self._run_op(op_id, script)
        except SshConnectionError:
            state.ambiguous = True
            raise
        except SshRemoteError as exc:
            state.write_observed = True
            if exc.code == "exists":
                # The local backend raises FileExistsError from its no-replace
                # link; the import classifies collisions by that exception, so
                # the same signal is produced here.
                raise FileExistsError(
                    f"destination already exists: {os.fsdecode(destination)}"
                ) from exc
            raise
        state.published = True
        state.write_observed = True
        self._write_completion_marker(state)

    def _write_completion_marker(self, state: _AttemptState) -> None:
        """Record completion only after the writer process has been observed."""
        marker = {
            "schema": "mdma.staging-completion",
            "version": 1,
            "job_id": state.job_id,
            "attempt_id": state.attempt_id,
            "published": True,
        }
        marker_json = json.dumps(marker, sort_keys=True, separators=(",", ":"))
        op_id, script = _op_write_marker(self._absolute(state.attempt_dir_rel), marker_json)
        try:
            self._run_op(op_id, script)
        except (TargetError, OSError):
            # A missing marker keeps an attempt ambiguous for later cleanup
            # decisions; data is never deleted based on a missing record.
            pass

    # -- contract: receipts ------------------------------------------------------

    def write_receipt(self, job_id: str, group_id: str, attempt_id: str, data: bytes) -> bytes:
        self._validate_identifiers(job_id, attempt_id)
        try:
            parsed = json.loads(data)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise TargetError(f"receipt payload is not valid JSON: {exc}") from exc
        if not isinstance(parsed, dict):
            raise TargetError("receipt payload must be a JSON object")

        group_key = hashlib.sha256(group_id.encode("utf-8")).hexdigest().encode("ascii")
        receipt_directory = os.path.join(
            METADATA_DIR, RECEIPTS_DIR, job_id.encode("ascii"), group_key
        )
        op_id, script = _op_mkdirs([receipt_directory], self.root)
        self._run_op(op_id, script)

        staging_path = self.create_staging(job_id, attempt_id)
        try:
            self.write(staging_path, data)
            self.flush(staging_path)
            staged_rel = self._attempt_for_staging(staging_path).data_rel
            staged_hash, staged_size, _before, _after = self.hash(staged_rel)
            expected = hashlib.sha256(data).hexdigest()
            if staged_hash != expected or staged_size != len(data):
                raise TargetError("staged receipt failed full-content verification")
            receipt_path = os.path.join(receipt_directory, attempt_id.encode("ascii") + b".json")
            self.publish_no_replace(staging_path, receipt_path)
            readback = self.read_receipt(receipt_path)
            if readback != data:
                raise TargetError("published receipt readback differs from the written payload")
            return receipt_path
        finally:
            self.release_staging(staging_path)

    # -- contract: cleanup ---------------------------------------------------------

    def cleanup_owned_staging(self, job_id: str, attempt_id: str) -> None:
        self._validate_identifiers(job_id, attempt_id)
        state = self._attempts.get(attempt_id)
        if state is None or state.job_id != job_id:
            raise TargetError(
                "staging attempt is not owned by this process; leaving it untouched"
            )
        if state.ambiguous or not state.write_observed:
            raise TargetError(
                "staging attempt writer result is unproven; leaving it untouched"
            )
        if not state.released:
            raise TargetError("staging attempt is still active; leaving it untouched")
        allowed = {b"data", b"owner.json", b"complete.json"}
        present = self.list_entries(state.attempt_dir_rel)
        if not set(present) <= allowed or b"data" not in present or b"owner.json" not in present:
            raise TargetError(
                "staging attempt contains unrecognized entries; leaving it untouched"
            )
        attempt_abs = self._absolute(state.attempt_dir_rel)
        job_abs = self._absolute(
            os.path.join(METADATA_DIR, STAGING_DIR, job_id.encode("ascii"))
        )
        op_id, script = _op_cleanup(attempt_abs, job_abs, present)
        try:
            self._run_op(op_id, script)
        except SshConnectionError:
            state.ambiguous = True
            raise
        self._attempts.pop(attempt_id, None)

    def cleanup_job_staging(self, job_id: str) -> list[str]:
        """Clean owned, proven attempts; retain anything uncertain."""
        try:
            if str(uuid.UUID(job_id)) != job_id:
                raise ValueError
        except (ValueError, AttributeError) as exc:
            raise TargetError("job identifier must be a canonical UUID") from exc
        job_rel = os.path.join(METADATA_DIR, STAGING_DIR, job_id.encode("ascii"))
        job_entry = self.stat_entry(job_rel)
        if job_entry is None:
            return []
        if stat.S_ISLNK(job_entry.st_mode) or not stat.S_ISDIR(job_entry.st_mode):
            raise TargetError("job staging path is not a real directory")
        unresolved: list[str] = []
        for name in self.list_entries(job_rel):
            try:
                attempt_id = name.decode("ascii")
                if str(uuid.UUID(attempt_id)) != attempt_id:
                    raise ValueError
            except (ValueError, UnicodeDecodeError, AttributeError):
                unresolved.append(f"unrecognized staging entry {name!r}")
                continue
            state = self._attempts.get(attempt_id)
            if state is None or state.ambiguous or not state.write_observed or not state.released:
                unresolved.append(
                    f"{attempt_id}: retained; the attempt is not owned by this "
                    "process or its writer result is unproven"
                )
                continue
            try:
                self.cleanup_owned_staging(job_id, attempt_id)
            except (OSError, TargetError) as exc:
                unresolved.append(f"{attempt_id}: {exc}")
        return unresolved


# ---------------------------------------------------------------------------
# Lifecycle: initialize and diagnose
# ---------------------------------------------------------------------------


def initialize_ssh_target(
    profile: SshTargetProfile,
    timeout_seconds: float = 30.0,
    ssh_executable: str = "ssh",
    extra_options: tuple[tuple[str, str], ...] = (),
) -> TargetDiagnosis:
    """Initialize a remote target with owned write probes; never replace identity."""
    backend = SshTargetBackend(profile, timeout_seconds, ssh_executable, extra_options)
    initial = backend.capabilities()
    initial.require_complete()

    metadata_dirs = [
        METADATA_DIR,
        os.path.join(METADATA_DIR, STAGING_DIR),
        os.path.join(METADATA_DIR, RECEIPTS_DIR),
    ]
    op_id, script = _op_mkdirs(metadata_dirs, backend.root)
    backend._run_op(op_id, script)

    probe_id = uuid.uuid4().hex
    op_id, script = _op_init_probe(backend.root, probe_id)
    backend._run_op(op_id, script)

    identity = backend._read_identity()
    if identity is None:
        record = {
            "schema": "mdma.target",
            "version": 1,
            "target_uuid": str(uuid.uuid4()),
            "filesystem_type": initial.filesystem_type,
            "capabilities": {
                "hardlinks": True,
                "file_fsync": True,
                "directory_fsync": True,
            },
        }
        identity_json = json.dumps(record, sort_keys=True, separators=(",", ":"))
        scratch_name = b"." + uuid.uuid4().hex.encode("ascii") + b".target.json.new"
        op_id, script = _op_identity_write(backend.root, identity_json, scratch_name)
        try:
            backend._run_op(op_id, script)
        except SshRemoteError as exc:
            if "target identity already exists" not in str(exc):
                raise
            identity = backend._read_identity()
            if identity is None:
                raise TargetError("target identity appeared but could not be read") from None
        else:
            # Read the published identity back: a concurrent initializer must
            # never leave a foreign identity behind this call.
            published = backend._read_identity()
            if published is None or published["target_uuid"] != record["target_uuid"]:
                raise TargetError(
                    "published target identity does not match the one this "
                    "initialization created"
                )
            identity = published
    return TargetDiagnosis(
        root=backend.root,
        filesystem_type=identity["filesystem_type"],
        initialized=True,
        target_uuid=identity["target_uuid"],
        hardlinks=True,
        file_fsync=True,
        directory_fsync=True,
    )


def diagnose_ssh_target(
    profile: SshTargetProfile,
    timeout_seconds: float = 30.0,
    ssh_executable: str = "ssh",
    extra_options: tuple[tuple[str, str], ...] = (),
) -> TargetDiagnosis:
    """Inspect a remote target read-only without creating or modifying files."""
    backend = SshTargetBackend(profile, timeout_seconds, ssh_executable, extra_options)
    capabilities = backend.capabilities()
    capabilities.require_complete()
    identity = backend._read_identity()
    initialized = identity is not None
    if initialized:
        for name in (
            os.path.join(METADATA_DIR, STAGING_DIR),
            os.path.join(METADATA_DIR, RECEIPTS_DIR),
        ):
            entry = backend.stat_entry(name)
            if entry is None:
                raise TargetError(f"initialized target directory is unavailable: {name!r}")
            if stat.S_ISLNK(entry.st_mode) or not stat.S_ISDIR(entry.st_mode):
                raise TargetError("initialized target directory is not a real directory")
        hardlinks = bool(identity["capabilities"]["hardlinks"])
        file_fsync = bool(identity["capabilities"]["file_fsync"])
        directory_fsync = bool(identity["capabilities"]["directory_fsync"])
        target_uuid = identity["target_uuid"]
        filesystem_type = identity.get("filesystem_type") or capabilities.filesystem_type
    else:
        hardlinks = file_fsync = directory_fsync = None
        target_uuid = None
        filesystem_type = capabilities.filesystem_type
    return TargetDiagnosis(
        root=backend.root,
        filesystem_type=filesystem_type,
        initialized=initialized,
        target_uuid=target_uuid,
        hardlinks=hardlinks,
        file_fsync=file_fsync,
        directory_fsync=directory_fsync,
    )


# ---------------------------------------------------------------------------
# Shared API used by CLI and jobs
# ---------------------------------------------------------------------------


def backend_for_target_values(
    target_kind: str,
    root: str,
    host: str = "",
    user: str = "",
    port: int = 22,
    timeout_seconds: float = 30.0,
    *,
    export: str = "",
    server_root: str = "",
    relative_root: str = "",
):
    """Construct the backend matching a configured target kind."""
    if target_kind == "local":
        from mdma.targets import LocalTargetBackend

        return LocalTargetBackend(root)
    if target_kind == "ssh":
        profile = SshTargetProfile.from_values(host=host, root=root, user=user, port=port)
        return SshTargetBackend(profile, timeout_seconds=timeout_seconds)
    if target_kind == "nfs":
        from mdma.nfs_target import NfsTargetBackend, NfsTargetProfile

        profile = NfsTargetProfile.from_values(
            mount_path=root,
            expected_export=export,
            server_root=server_root,
            ssh_host=host,
            relative_root=relative_root,
            ssh_user=user,
            ssh_port=port,
        )
        return NfsTargetBackend(profile, timeout_seconds=timeout_seconds)
    raise TargetError(f"target kind {target_kind!r} has no backend in this change")


def backend_from_saved_config(effective_configuration: dict, timeout_seconds: float = 30.0):
    """Rebuild the backend recorded in a saved job plan."""
    target = effective_configuration.get("target", {})
    return backend_for_target_values(
        target.get("kind", "local"),
        target.get("root", ""),
        host=target.get("host", ""),
        user=target.get("user", ""),
        port=target.get("port", 22),
        timeout_seconds=timeout_seconds,
        export=target.get("export", ""),
        server_root=target.get("server_root", ""),
        relative_root=target.get("relative_root", ""),
    )


def diagnose_backend(backend) -> TargetDiagnosis:
    """Dispatch read-only diagnosis by backend type."""
    from mdma.local_target import diagnose_local_target
    from mdma.targets import LocalTargetBackend

    if _is_ssh_backend(backend):
        return diagnose_ssh_target(
            backend.profile,
            timeout_seconds=backend._transport.timeout_seconds,
            ssh_executable=backend._transport.ssh_executable,
            extra_options=backend._transport.extra_options,
        )
    if _is_nfs_backend(backend):
        from mdma.nfs_target import diagnose_nfs_target

        return diagnose_nfs_target(
            backend.profile,
            timeout_seconds=backend._ssh._transport.timeout_seconds,
            ssh_executable=backend._ssh._transport.ssh_executable,
            extra_options=backend._ssh._transport.extra_options,
            mountinfo_reader=backend._mountinfo_reader,
        )
    if isinstance(backend, LocalTargetBackend):
        return diagnose_local_target(backend.root)
    raise TargetError("unsupported target backend")


def initialize_backend(backend) -> TargetDiagnosis:
    """Dispatch initialization by backend type."""
    from mdma.local_target import initialize_local_target
    from mdma.targets import LocalTargetBackend

    if _is_ssh_backend(backend):
        return initialize_ssh_target(
            backend.profile,
            timeout_seconds=backend._transport.timeout_seconds,
            ssh_executable=backend._transport.ssh_executable,
            extra_options=backend._transport.extra_options,
        )
    if _is_nfs_backend(backend):
        from mdma.nfs_target import initialize_nfs_target

        return initialize_nfs_target(
            backend.profile,
            timeout_seconds=backend._ssh._transport.timeout_seconds,
            ssh_executable=backend._ssh._transport.ssh_executable,
            extra_options=backend._ssh._transport.extra_options,
            mountinfo_reader=backend._mountinfo_reader,
        )
    if isinstance(backend, LocalTargetBackend):
        return initialize_local_target(backend.root)
    raise TargetError("unsupported target backend")


def _is_ssh_backend(backend) -> bool:
    return isinstance(backend, SshTargetBackend)


def _is_nfs_backend(backend) -> bool:
    # Imported lazily to avoid a circular import at module load time.
    from mdma.nfs_target import NfsTargetBackend

    return isinstance(backend, NfsTargetBackend)
