"""Safe, typed summaries of failures crossing the service boundary."""
from __future__ import annotations

import errno


def classify_backend_error(exc, backend='unknown', operation='unknown'):
    # Imports are local so that the classifier can be used by all backends.
    from mdma.nfs_worker import NfsWorkerPendingError
    from mdma.sourceio import SourceChangedError
    from mdma.ssh_target import SshConnectionError, SshProtocolError
    from mdma.targets import TargetIntegrityError, TargetUnavailableError
    from mdma.transfer import VerificationError

    retryable = False
    if isinstance(exc, NfsWorkerPendingError):
        code, outcome, message = 'ownership_pending', 'waiting', 'A backend worker is still accessing the source.'
    elif isinstance(exc, SourceChangedError):
        code, outcome, message = 'source_changed', 'failed', 'The source changed during import.'
    elif isinstance(exc, (TargetIntegrityError, VerificationError)):
        code, outcome, message = 'integrity_error', 'failed', 'An integrity check failed.'
    elif isinstance(exc, TargetUnavailableError):
        code, outcome, message = 'target_unavailable', 'waiting', 'The configured target is unavailable.'
        retryable = True
    elif isinstance(exc, SshConnectionError):
        code, outcome, message = 'ssh_connection_unavailable', 'waiting', 'SSH connection or noninteractive authentication is unavailable.'
        retryable = True
    elif isinstance(exc, SshProtocolError):
        code, outcome, message = 'ssh_protocol_error', 'failed', 'The SSH backend protocol failed.'
    elif isinstance(exc, OSError) and exc.errno in {errno.EINTR, errno.EAGAIN, errno.EBUSY, errno.ETIMEDOUT, getattr(errno, 'ESTALE', -1)}:
        code, outcome, message = 'backend_unavailable', 'waiting', 'The backend is temporarily unavailable.'
        retryable = True
    else:
        code, outcome, message = 'backend_error', 'failed', 'A backend operation failed.'
    return dict(code=code, outcome=outcome, backend=backend, operation=operation,
                retryable=retryable, message=message)
