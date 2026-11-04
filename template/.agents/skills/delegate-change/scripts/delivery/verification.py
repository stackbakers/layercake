"""Conservative same-run receipts; only approved complete boundaries are eligible.

Configuration declares the boundary; the executor measures bytes and environment.
Unknown dependencies, secret state and external services never establish equivalence.
"""
import hashlib
import math
import os
from pathlib import Path
import shutil
import stat
import time

from .config import DeliveryError, within
from .evidence import verify_artifacts
from .storage import digest

POLICY = 3


def measured_paths(paths):
    """Measure declared inputs and toolchains with the same recursive identity."""
    measured = {}
    for path in paths:
        path = Path(path)
        candidates = [path]
        while candidates:
            item = candidates.pop()
            mode = item.lstat().st_mode
            if stat.S_ISDIR(mode):
                measured[str(item)] = {'kind': 'directory', 'mode': stat.S_IMODE(mode)}
                # glob/walk defaults can silently omit inaccessible subtrees.
                # Listing failures must invalidate the entire measured boundary.
                with os.scandir(item) as entries:
                    candidates.extend(sorted((Path(entry.path) for entry in entries), reverse=True))
            elif stat.S_ISREG(mode):
                measured[str(item)] = {'kind': 'file', 'hash': hashlib.sha256(item.read_bytes()).hexdigest(),
                                       'mode': stat.S_IMODE(mode)}
            else:
                raise ValueError('unknown-input')
    return measured


def extra_inputs(root, check):
    """Declared ignored inputs are copied and hashed, including excluded directories."""
    result = {}
    for name in check.get('reuse', {}).get('inputs', []):
        current = root
        for part in Path(name).parts:
            current = current / part
            if current.is_symlink():
                raise ValueError('unknown-input')
        path = within(root, name)
        for item, measurement in measured_paths([path]).items():
            result[Path(item).relative_to(root).as_posix()] = measurement
    return result


def identity(root, check, manifest, env, execution):
    policy = check.get('reuse', {})
    if not policy.get('enabled', False):
        return None, 'not-opted-in'
    if (not policy.get('complete') or policy.get('external', True)
            or policy.get('secret_dependent', True)):
        return None, 'unknown-or-external-inputs'
    if any(('TOKEN' in k.upper() or 'SECRET' in k.upper() or 'KEY' in k.upper()) for k in env):
        return None, 'secret-environment'
    if not policy.get('coverage') or not policy.get('toolchain') or not policy.get('policy_version'):
        return None, 'incomplete-boundary'
    if check.get('executor', 'sandbox') == 'broker':
        return None, 'unmeasured-executor'
    # Source enumeration measures link text, not the bytes a check follows.
    # Even in-repository targets may be ignored or otherwise unmeasured.
    if any(entry.get('kind') == 'symlink' for entry in manifest.values()):
        return None, 'unmeasured-symlink'
    try:
        program = shutil.which(check['program'], path=env.get('PATH', os.defpath))
        if not program:
            return None, 'unknown-toolchain'
        tools = [Path(program).resolve(), *[Path(p) for p in policy['toolchain']]]
        key = {'policy': POLICY, 'manifest': manifest, 'check': check,
               'execution': execution, 'toolchain': measured_paths(tools),
               'environment': env}
        return digest(key), None
    except (OSError, ValueError):
        return None, 'unknown-input'


def fresh(outcome, maximum, now=None):
    """Apply explicit age limits to both executed and reused evidence."""
    now = time.time() if now is None else now
    try:
        age = now - outcome.get('finished_at', float('inf'))
        return math.isfinite(age) and math.isfinite(maximum) and 0 <= age <= maximum
    except (TypeError, ValueError):
        return False


def accept(journal, check, key, phase, now=None, evidence_path=None):
    if not key or journal.backend != 'sqlite':
        return None, 'no-measured-key'
    journal.store.load(journal.path.name)  # Tombstones cannot authorize reuse.
    now = time.time() if now is None else now
    policy = check['reuse']
    if phase in policy.get('fresh_phases', []):
        return None, 'fresh-phase'
    reason = 'identity-mismatch-or-missing'
    # Attempt IDs are unique, not chronological. Search in a stable order and
    # skip rejected candidates: another receipt may satisfy this exact phase.
    for attempt in sorted(journal.store.attempts(journal.path.name),
                          key=lambda a: a['attempt_id']):
        outcome, receipt = attempt['outcome'], attempt['receipt']
        if not outcome or outcome.get('check_id') != check['id']:
            continue
        if outcome.get('reuse_key') != key:
            continue
        if evidence_path is not None and outcome.get('evidence_path') != evidence_path:
            continue
        if (attempt['status'] != 'published' or not receipt or outcome.get('status') != 'passed' or outcome.get('exit_code') != 0
                or outcome.get('phase') != phase or outcome.get('coverage') != policy['coverage']):
            reason = 'coverage-or-outcome'
            continue
        if not fresh(outcome, policy.get('max_age_seconds', 0), now):
            reason = 'freshness'
            continue
        try:
            verify_artifacts(journal.path, receipt['artifacts'])
        except DeliveryError:
            reason = 'artifact-integrity'
            continue
        return outcome, None
    return None, reason
