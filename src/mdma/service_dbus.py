"""Session bus adapter for the durable import service; Gio is loaded lazily."""
from __future__ import annotations

import json
import logging
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict

from mdma.config import load_configured_device_profiles
from mdma.removable import DeviceError, InvalidDeviceError
from mdma.source_claim import SourceBusyError
from mdma.service_workers import _claim_free, _identity_state, _source_identity
from mdma.service_discovery import AsyncDiscovery
from mdma.service_scheduler import _identity

BUS = 'org.mdma.Importer1'
PATH = '/org/mdma/Importer1'
XML = '''<node><interface name="org.mdma.Importer1">
<method name="ListDevices"><arg type="u" direction="in"/><arg type="s" direction="out"/></method>
<method name="ListJobs"><arg type="u" direction="in"/><arg type="s" direction="out"/></method>
<method name="GetJob"><arg type="u" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="out"/></method>
<method name="StartImport"><arg type="u" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="out"/></method>
<method name="Cancel"><arg type="u" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="out"/></method>
<method name="Resume"><arg type="u" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="out"/></method>
<method name="Eject"><arg type="u" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="out"/></method>
<signal name="JobChanged"><arg type="u"/><arg type="s"/><arg type="t"/><arg type="s"/></signal>
<signal name="DevicesChanged"><arg type="u"/><arg type="s"/></signal>
</interface></node>'''


class RequestError(Exception):
    def __init__(self, name, message):
        super().__init__(message)
        self.name = name


class JobNotifications:
    """Notify once per actionable outcome transition during a daemon run."""

    def __init__(self, notifier, controller):
        self.notifier = notifier
        self.controller = controller
        self.sent = {}

    def observe(self, row):
        job_id, outcome = row['job_id'], row['outcome']
        state = (row.get('current_attempt'), outcome)
        if outcome not in ('waiting', 'failed', 'interrupted', 'incomplete',
                           'spawn_failed', 'completed', 'completed_with_issues'):
            self.sent.pop(job_id, None)
            return
        if self.sent.get(job_id) == state:
            return
        if outcome in ('waiting', 'failed', 'interrupted', 'incomplete', 'spawn_failed'):
            self.sent[job_id] = state
            self.notifier.notify_result(outcome)
        elif outcome in ('completed', 'completed_with_issues'):
            if self.controller._occupies_slot(row):
                return
            snapshot = job_snapshot(row)
            coverage = snapshot['coverage'] or {}
            # Only the core's receipt-backed confirmation authorizes the word saved.
            if coverage.get('selected_media_confirmed') is not True:
                return
            self.sent[job_id] = state
            self.notifier.notify_result(outcome,
                unknown_files=coverage.get('whole_card_covered') is not True)


class AutomationNotifications:
    """Report a device's actionable automation error once until it clears."""

    def __init__(self, notifier):
        self.notifier = notifier
        self.active = {}

    def observe(self, devices):
        current = {device['device_id']: device['automation_error']['code']
                   for device in devices if device.get('automation_error')}
        for device_id, code in current.items():
            if self.active.get(device_id) != code:
                self.notifier.notify_automation_error()
        self.active = current


class AutoRemoval:
    """One durable, identity-bound removal attempt after confirmed completion."""

    def __init__(self, controller, notifier, submit, dispatch):
        self.controller, self.notifier = controller, notifier
        self.submit, self.dispatch = submit, dispatch
        self.pending = False
        self.reported_intents = set()

    def _eligible(self, row):
        if row['outcome'] != 'completed' or row.get('cancel_requested'):
            return None
        try:
            request = json.loads(row['request'])
            device = request['device']
            identity = _source_identity(device)
            if not device['uuid'] or not any(device['media_generation'][:2]):
                return None
            profiles = load_configured_device_profiles(self.controller.config.config_path)
            if not any(p.name == row['profile'] and p.auto_unmount and
                       p.filesystem_uuid == device['uuid'] and
                       (not p.reader_serial or p.reader_serial == device['reader_serial'])
                       for p in profiles):
                return None
            result = json.loads(row['snapshot'])['result']
            coverage = result['backup_coverage']
            if (result['status'] != 'completed' or result['job_id'] != row['core_job_id'] or
                    coverage['selected_media_confirmed'] is not True or
                    result['selected_media']['confirmed'] != result['selected_media']['total'] or
                    result['groups']['confirmed'] != result['groups']['total'] or
                    result.get('backend_errors')):
                return None
            with self.controller.store.transaction() as db:
                attempt = db.execute('SELECT boot_id,pid,start_ticks,lifecycle FROM worker_attempts WHERE attempt_id=? AND job_id=?',
                                     (row['current_attempt'], row['job_id'])).fetchone()
                if not attempt or attempt[3] not in ('finished', 'exited'):
                    return None
                if attempt[3] != 'exited' and _identity_state(*attempt[:3]) != 'dead':
                    return None
                core = db.execute('SELECT status,target_uuid FROM jobs WHERE job_id=?', (row['core_job_id'],)).fetchone()
                if not core or core[0] != 'completed':
                    return None
                groups = db.execute('SELECT group_id,state,receipt_path,confirmed_at FROM groups WHERE job_id=?', (row['core_job_id'],)).fetchall()
                if len(groups) != result['groups']['total']:
                    return None
                for group, state, receipt, confirmed in groups:
                    if state != 'confirmed' or not receipt or not confirmed or not db.execute(
                            'SELECT 1 FROM receipts WHERE receipt_path=? AND job_id=? AND group_id=? AND target_uuid=?',
                            (receipt, row['core_job_id'], group, core[1])).fetchone():
                        return None
                if db.execute("SELECT 1 FROM inventory_entries WHERE job_id=? AND group_id IS NOT NULL AND state!='confirmed' LIMIT 1", (row['core_job_id'],)).fetchone():
                    return None
                # A different active or uncertain service worker can own this reader.
                if db.execute("SELECT 1 FROM service_jobs WHERE device_number=? AND job_id<>? AND outcome IN ('prepared','running','ownership_pending','identity_unknown','cancellation_pending')", (row['device_number'], row['job_id'])).fetchone():
                    return None
                others = db.execute("SELECT w.boot_id,w.pid,w.start_ticks,w.lifecycle FROM service_jobs s JOIN worker_attempts w ON w.attempt_id=s.current_attempt WHERE s.device_number=? AND s.job_id<>?", (row['device_number'], row['job_id'])).fetchall()
                if any(lifecycle not in ('exited', 'spawn_failed') and
                       _identity_state(boot, pid, ticks) != 'dead'
                       for boot, pid, ticks, lifecycle in others):
                    return None
            return identity, device['object_path'], coverage.get('whole_card_covered') is not True
        except (KeyError, TypeError, ValueError, IndexError):
            return None

    def observe(self, row):
        if self.pending:
            return
        with self.controller.store.transaction() as db:
            uncertain = db.execute("SELECT 1 FROM service_removals WHERE job_id=? AND status='intent'", (row['job_id'],)).fetchone()
        if uncertain:
            if row['job_id'] not in self.reported_intents:
                coverage = job_snapshot(row)['coverage'] or {}
                if row['outcome'] == 'completed' and coverage.get('selected_media_confirmed') is True:
                    self.reported_intents.add(row['job_id'])
                    self.notifier.notify_result('completed', unknown_files=coverage.get('whole_card_covered') is not True, removal='uncertain')
            return
        eligible = self._eligible(row)
        if eligible is None:
            return
        identity, selector, unknown = eligible
        job = row['job_id']
        if not self.controller.store.begin_removal(job, identity):
            with self.controller.store.transaction() as db:
                existing = db.execute('SELECT status FROM service_removals WHERE job_id=? AND identity=?',
                    (job, json.dumps(identity, ensure_ascii=True, separators=(',', ':')))).fetchone()
            if existing and existing[0] == 'intent' and job not in self.reported_intents:
                self.reported_intents.add(job)
                self.notifier.notify_result('completed', unknown_files=unknown, removal='uncertain')
            return
        self.pending = True

        def check_current():
            # Recheck durable state immediately before the identity-bound eject;
            # eject itself obtains all source claims before its final identity check.
            with self.controller.store.transaction() as db:
                db.row_factory = __import__('sqlite3').Row
                saved = db.execute('SELECT * FROM service_jobs WHERE job_id=?', (job,)).fetchone()
                current = dict(saved) if saved else None
            return current is not None and self._eligible(current) == eligible

        def run():
            return self.controller.udisks.eject(selector, expected_identity=identity,
                                                claimed_check=check_current)

        try:
            future = self.submit(run)
        except Exception:
            self.pending = False
            self.controller.store.finish_removal(job, identity, 'failed', {'error': 'Unable to schedule removal'})
            self.notifier.notify_result('completed', unknown_files=unknown, removal='failed')
            return

        def done():
            self.pending = False
            try:
                result = future.result()
                removal = result.get('removal', {})
                status = 'unmounted' if removal.get('status') == 'unmounted' and removal.get('ready') is True else 'failed'
            except Exception:
                result, status = {'error': 'Removal operation failed'}, 'failed'
            if self.controller.store.finish_removal(job, identity, status, result):
                self.notifier.notify_result('completed', unknown_files=unknown, removal=status)
            return False
        future.add_done_callback(lambda _future: self.dispatch(done))


def job_snapshot(row):
    """Expose only selected fields, never the saved request or backend configuration."""
    try:
        event = json.loads(row.get('snapshot') or '{}')
        if not isinstance(event, dict):
            event = {}
    except (ValueError, TypeError):
        event = {}
    try:
        request = json.loads(row.get('request') or '{}')
        if not isinstance(request, dict):
            request = {}
    except (ValueError, TypeError):
        request = {}
    result = event.get('result') if isinstance(event.get('result'), dict) else {}
    device = request.get('device') if isinstance(request.get('device'), dict) else {}
    coverage = result.get('backup_coverage')
    if not isinstance(coverage, dict):
        coverage = None
    else:
        coverage = {key: coverage.get(key) for key in
                    ('status', 'selected_media_confirmed', 'whole_card_covered')}
    # Issue text may contain paths or backend diagnostics. Expose the presence
    # of issues without copying arbitrary worker or configuration strings.
    issues = []
    if event.get('issues') or result.get('issues'):
        issues.append({'code': 'import_issues', 'message': 'The import reported issues.'})
    if result.get('backend_errors') or result.get('error'):
        issues.append({'code': 'backend_error', 'message': 'The backend needs attention.'})
    safe_errors = {
        'ownership_pending': ('waiting', 'A backend worker is still accessing the source.'),
        'source_changed': ('failed', 'The source changed during import.'),
        'integrity_error': ('failed', 'An integrity check failed.'),
        'target_unavailable': ('waiting', 'The configured target is unavailable.'),
        'ssh_connection_unavailable': ('waiting', 'SSH connection or noninteractive authentication is unavailable.'),
        'ssh_protocol_error': ('failed', 'The SSH backend protocol failed.'),
        'backend_unavailable': ('waiting', 'The backend is temporarily unavailable.'),
        'backend_error': ('failed', 'A backend operation failed.'),
    }
    errors = []
    for error in result.get('backend_errors', event.get('backend_errors', [])) or []:
        if isinstance(error, dict) and error.get('code') in safe_errors:
            code = error['code']
            status, message = safe_errors[code]
            errors.append({'code': code, 'outcome': status, 'message': message,
                           'retryable': code in ('target_unavailable', 'ssh_connection_unavailable', 'backend_unavailable')})
    outcome = row['outcome']
    if outcome == 'completed' and coverage and coverage.get('selected_media_confirmed') is True and coverage.get('whole_card_covered') is False:
        outcome = 'completed_with_issues'
    active = outcome in ('prepared', 'running', 'ownership_pending', 'identity_unknown', 'cancellation_pending')
    resumable = outcome in ('interrupted', 'failed', 'waiting', 'incomplete', 'spawn_failed', 'cancelled')
    result = {'schema_version': 1, 'job_id': row['job_id'], 'sequence': row['sequence'],
              'phase': row['phase'], 'outcome': outcome,
              'source': device.get('label') or device.get('object_path'),
              'target': row.get('profile'),
              'files_completed': event.get('files_completed', 0), 'files_total': event.get('files_total'),
              'transferred_bytes': event.get('transferred_bytes', 0),
              'verified_bytes': event.get('verified_bytes', 0), 'total_bytes': event.get('total_bytes'),
              'phase_bytes_completed': event.get('phase_bytes_completed'),
              'phase_bytes_total': event.get('phase_bytes_total'),
              'issues': issues, 'backend_errors': errors, 'coverage': coverage,
              'last_verified_at': result.get('last_verified_at'),
              'worker_state': outcome, 'cancellation_pending': outcome == 'cancellation_pending',
              'actions': {'cancel': {'allowed': active, 'reason': None if active else 'Job is not active'},
                          'resume': {'allowed': resumable, 'reason': None if resumable else 'Job is not resumable'}}}
    return result


class SessionAdapter:
    def __init__(self, controller, devices):
        self.controller = controller
        self._devices = devices
        self.removal_pending = lambda: False
        self.removal_changed = lambda: None
        self.service_error = lambda: None

    def _select(self, selector):
        from mdma.removable import ROOT
        devices = self._devices()
        if not selector.startswith(ROOT + '/'):
            raise InvalidDeviceError('invalid device')
        exact = [device for device in devices if device.object_path == selector]
        matches = exact or [device for device in devices if device.reader == selector]
        if len(matches) != 1:
            raise InvalidDeviceError('unknown or ambiguous device')
        return matches[0]

    def _policy(self, *, row=None, device=None, profiles=None, reserved_removal=False):
        """Compute the same ownership and action decisions for reads and writes."""
        rows = self.controller.snapshots()
        number = row['device_number'] if row is not None else device.device_number
        claimed = not _claim_free(number)
        removal = self.removal_pending() and not reserved_removal
        def attempt_state(candidate):
            with self.controller.store.transaction() as db:
                attempt = db.execute('SELECT boot_id,pid,start_ticks,lifecycle FROM worker_attempts WHERE attempt_id=? AND job_id=?',
                                     (candidate.get('current_attempt'), candidate['job_id'])).fetchone()
            if not attempt:
                return 'unknown' if candidate.get('current_attempt') else 'dead'
            if attempt[3] in ('exited', 'spawn_failed'):
                return 'dead'
            state = _identity_state(*attempt[:3])
            # A terminal outcome is recorded while its worker is still alive.
            # Only reconciliation may publish its exit and release actions.
            if state == 'dead' and candidate['outcome'] not in (
                    'prepared', 'running', 'ownership_pending', 'identity_unknown', 'cancellation_pending'):
                return 'live'
            return state

        state = attempt_state(row) if row is not None else 'dead'
        occupied_numbers = {r['device_number'] for r in rows
                            if self.controller._occupies_slot(r) or attempt_state(r) != 'dead'}
        occupied = number in occupied_numbers
        capacity = max(len(occupied_numbers), self.controller._occupied_slots()) >= self.controller.config.concurrency
        source_busy = occupied or claimed or state != 'dead'
        resumable = ('interrupted', 'incomplete', 'failed', 'waiting', 'spawn_failed', 'cancelled')
        requires_resume = False
        if device is not None:
            for previous in rows:
                if previous['device_number'] != number or previous['outcome'] not in resumable:
                    continue
                try:
                    requires_resume = (_source_identity(json.loads(previous['request'])['device']) ==
                                       _source_identity(asdict(device)))
                except (ValueError, TypeError, KeyError, AttributeError):
                    requires_resume = True
                if requires_resume:
                    break

        def decision(reason=None, error='Busy'):
            return {'allowed': reason is None, 'reason': reason, 'error': error if reason else None}

        common = ('A removal operation is in progress' if removal else
                  'Source is busy' if source_busy else None)
        start_reason = (common or ('Worker concurrency limit reached' if capacity else None) or
                        ('Explicit resume required' if requires_resume else None) or
                        ('No matching profile' if profiles is not None and not profiles else None))
        result = {'start': decision(start_reason, 'InvalidRequest' if start_reason in
                                    ('Explicit resume required', 'No matching profile') else 'Busy'),
                  'eject': decision(common)}
        if row is not None:
            result['worker_state'] = ('running' if state == 'live' else
                                      'identity_unknown' if state == 'unknown' else
                                      'ownership_pending' if claimed and self.controller._occupies_slot(row) else 'stopped')
            cancellable = row['outcome'] in ('prepared', 'running', 'ownership_pending', 'identity_unknown', 'cancellation_pending') and state == 'live'
            result['cancel'] = decision(None if cancellable else 'Job has no running cancellable attempt', 'InvalidRequest')
            reason = ('Job is not resumable' if row['outcome'] not in resumable else common or
                      ('Worker concurrency limit reached' if capacity else None))
            result['resume'] = decision(reason, 'InvalidRequest' if reason == 'Job is not resumable' else 'Busy')
        return result

    @staticmethod
    def _enforce(policy, action):
        decision = policy[action]
        if not decision['allowed']:
            raise RequestError(decision['error'], decision['reason'])

    def _snapshot(self, row):
        snapshot = job_snapshot(row)
        try:
            projection = json.loads(row.get('snapshot') or '{}').get('_public_projection')
        except (ValueError, TypeError, AttributeError):
            projection = None
        if isinstance(projection, dict):
            snapshot.update(projection)
            return snapshot
        return self._project(row, snapshot)

    def _project(self, row, snapshot=None):
        snapshot = job_snapshot(row) if snapshot is None else snapshot
        policy = self._policy(row=row)
        snapshot['worker_state'] = policy['worker_state']
        for action in ('cancel', 'resume'):
            snapshot['actions'][action] = {key: policy[action][key] for key in ('allowed', 'reason')}
        snapshot['target'] = None
        try:
            with self.controller.store.transaction() as db:
                saved = db.execute('SELECT saved_plan FROM jobs WHERE job_id=?', (row.get('core_job_id'),)).fetchone()
            target = json.loads(saved[0])['effective_configuration']['target'] if saved else None
            if target:
                # Show the configured location without user, port, or raw backend settings.
                kind = target.get('kind')
                root = target.get('root', '')
                snapshot['target'] = root if kind in ('local', 'nfs') else ('SSH: ' + os.path.basename(root.rstrip('/')) if kind == 'ssh' and root else None)
        except (ValueError, TypeError, KeyError):
            snapshot['target'] = None
        return snapshot

    def refresh_projections(self):
        """Journal changes in public policy using the worker's sequence stream."""
        from mdma.state import StateStore
        if not isinstance(self.controller.store, StateStore):
            return
        store = self.controller.store
        # A worker can commit between policy evaluation and publication. Retry
        # against its new sequence rather than overwriting its progress event.
        for _ in range(20):
            with store.transaction() as db:
                db.row_factory = __import__('sqlite3').Row
                rows = [dict(r) for r in db.execute('SELECT * FROM service_jobs ORDER BY rowid')]
            self.controller._rows = rows
            changed = False
            for row in rows:
                projected = self._project(row)
                projection = {key: projected[key] for key in ('worker_state', 'actions', 'target')}
                try:
                    event = json.loads(row.get('snapshot') or '{}')
                    if not isinstance(event, dict):
                        event = {}
                except (ValueError, TypeError):
                    event = {}
                if event.get('_public_projection') == projection:
                    continue
                event['_public_projection'] = projection
                event['sequence'] = row['sequence'] + 1
                event['_service_outcome'] = row['outcome']
                event['phase'] = row['phase']
                encoded = json.dumps(event)
                with store.transaction() as db:
                    updated = db.execute('UPDATE service_jobs SET sequence=?,snapshot=? WHERE job_id=? AND sequence=?',
                        (event['sequence'], encoded, row['job_id'], row['sequence'])).rowcount
                    if updated:
                        db.execute('INSERT INTO service_events(job_id,sequence,snapshot) VALUES (?,?,?)',
                                   (row['job_id'], event['sequence'], encoded))
                changed = True
                if not updated:
                    break
            if not changed:
                return
        raise RuntimeError('Could not stabilize job policy projections')

    def _job(self, job_id):
        for row in self.controller.snapshots():
            if row['job_id'] == job_id:
                return row
        raise RequestError('InvalidRequest', 'Unknown job')

    def devices(self):
        profiles = load_configured_device_profiles(self.controller.config.config_path)
        rows = self.controller.snapshots()
        result = []
        for device in self._devices():
            options = [{'name': p.name, 'label': p.name} for p in profiles if p.matches(device)]
            policy = self._policy(device=device, profiles=options)
            scheduling_error = None
            if _identity(device) in getattr(getattr(self.controller, 'scheduler', None), 'errors', {}):
                scheduling_error = {'code': 'profile_configuration', 'message': 'Automatic profile configuration is invalid.'}
            identity_key = json.dumps(_identity(device), separators=(',', ':'))
            if identity_key in getattr(self.controller, 'errors', {}):
                scheduling_error = {'code': 'start_failed', 'message': 'Automatic import could not be started.'}
            removal_state = 'unknown'
            try:
                identity = json.dumps(_source_identity(asdict(device)), ensure_ascii=True, separators=(',', ':'))
                with self.controller.store.transaction() as db:
                    removal = db.execute('SELECT status FROM service_removals WHERE identity=? ORDER BY rowid DESC LIMIT 1', (identity,)).fetchone()
                if removal:
                    removal_state = 'uncertain' if removal[0] == 'intent' else removal[0]
            except (AttributeError, TypeError, KeyError):
                pass
            result.append({'device_id': device.object_path, 'label': device.label,
                           'available_profiles': options, 'can_start': policy['start']['allowed'],
                           'can_eject': policy['eject']['allowed'], 'removal_state': removal_state,
                           'automation_error': scheduling_error,
                           'start_reason': policy['start']['reason'],
                           'eject_reason': policy['eject']['reason']})
        value = {'schema_version': 1, 'devices': result}
        if self.service_error():
            value['error'] = self.service_error()
        return value

    def call(self, method, version, *args, reserved_removal=False):
        if version != 1:
            raise RequestError('UnsupportedVersion', 'Only API version 1 is supported')
        try:
            if method == 'ListDevices':
                value = self.devices()
            elif method == 'ListJobs':
                self.refresh_projections()
                value = {'schema_version': 1, 'jobs': [self._snapshot(r) for r in self.controller.snapshots()]}
            elif method == 'GetJob':
                self.refresh_projections()
                value = self._snapshot(self._job(args[0]))
            elif method == 'StartImport':
                device = self._select(args[0])
                profiles = load_configured_device_profiles(self.controller.config.config_path)
                if not any(p.name == args[1] and p.matches(device) for p in profiles):
                    raise RequestError('InvalidRequest', 'Unknown or nonmatching profile')
                self.controller._rows = self.controller.manager.poll()
                self._enforce(self._policy(device=device, profiles=[args[1]]), 'start')
                job = self.controller.manager.start({'device': asdict(device), 'profile': args[1],
                                                       'config_path': self.controller.config.config_path})
                self.controller._rows = self.controller.manager.poll()
                return job
            elif method == 'Cancel':
                self._job(args[0])
                self.controller._rows = self.controller.manager.poll()
                row = self._job(args[0])
                self._enforce(self._policy(row=row), 'cancel')
                row = self.controller.cancel(args[0])
                self.refresh_projections()
                value = self._snapshot(self._job(args[0]) if hasattr(self.controller, '_rows') else row)
            elif method == 'Resume':
                self._job(args[0])
                self.controller._rows = self.controller.manager.poll()
                row = self._job(args[0])
                self._enforce(self._policy(row=row), 'resume')
                return self.controller.resume(args[0])
            elif method == 'Eject':
                device = self._select(args[0])
                self._enforce(self._policy(device=device, reserved_removal=reserved_removal), 'eject')
                identity = _source_identity(asdict(device))
                action = str(uuid.uuid4())
                self.controller.store.begin_manual_removal(action, identity)
                self.removal_changed()
                try:
                    value = self.controller.udisks.eject(args[0], expected_identity=identity)
                except Exception:
                    self.controller.store.finish_manual_removal(action, 'failed', {'error': 'Removal operation failed'})
                    self.removal_changed()
                    raise
                removal = value.get('removal', {}) if isinstance(value, dict) else {}
                status = 'unmounted' if removal.get('status') == 'unmounted' and removal.get('ready') is True else 'failed'
                self.controller.store.finish_manual_removal(action, status, value)
                self.removal_changed()
                # Backend error strings may contain private paths or diagnostics.
                if isinstance(value, dict):
                    for item in [value.get('removal', {})] + value.get('filesystems', []):
                        if isinstance(item, dict) and 'error' in item:
                            item.pop('error')
                            item['error_code'] = 'unmount_failed'
            else:
                raise RequestError('InvalidRequest', 'Unknown method')
            return json.dumps(value, ensure_ascii=True, separators=(',', ':'))
        except SourceBusyError as exc:
            raise RequestError('Busy', str(exc)) from exc
        except InvalidDeviceError as exc:
            raise RequestError('InvalidRequest', 'Unknown or invalid device') from exc
        except DeviceError as exc:
            raise RequestError('Unavailable', 'Device unavailable') from exc
        except ValueError as exc:
            raise RequestError('InvalidRequest', str(exc)) from exc



class WorkerEventBridge:
    """Forward the durable journal, using worker pipes only as wakeups."""

    def __init__(self, controller, adapter, glib, emit, observe):
        self.controller, self.adapter, self.glib = controller, adapter, glib
        self.emit, self.observe = emit, observe
        self.watches, self.cursor, self.last_state = {}, {}, {}
        self.last_routine, self.pending, self.timers = {}, {}, {}

    def sync(self):
        manager = self.controller.manager
        for fd in manager.reader_fds():
            if fd not in self.watches:
                self.watches[fd] = self.glib.io_add_watch(
                    fd, self.glib.IO_IN | self.glib.IO_HUP | self.glib.IO_ERR, self._ready)
            # A worker may have written before its watch was installed.
            manager.drain_events(fd)
            if fd not in manager.reader_fds():
                self.glib.source_remove(self.watches.pop(fd))
        self.replay()

    def _ready(self, fd, condition):
        self.controller.manager.drain_events(fd)
        self.replay()
        if fd not in self.controller.manager.reader_fds():
            self.watches.pop(fd, None)
            return False
        return True

    def replay(self):
        # Reads must see worker commits even before the next reconciliation tick.
        refresh = getattr(self.adapter, 'refresh_projections', None)
        if refresh:
            refresh()
        with self.controller.store.transaction() as db:
            db.row_factory = __import__('sqlite3').Row
            rows = [dict(row) for row in db.execute('SELECT * FROM service_jobs ORDER BY rowid')]
        self.controller._rows = rows
        for row in rows:
            job = row['job_id']
            for event in self.controller.manager.list_events_since(job, self.cursor.get(job, 0)):
                seq = event['sequence']
                historical = dict(row, sequence=seq, phase=event.get('phase', row['phase']),
                                  outcome=event.get('_service_outcome') or event.get('outcome') or 'running', snapshot=json.dumps(event))
                snapshot = self.adapter._snapshot(historical)
                if refresh and '_public_projection' not in event:
                    # Historical lifecycle/legacy events lack their original
                    # policy. Never infer permission or ownership from today's
                    # worker state; the reconciled event will follow in order.
                    snapshot['worker_state'] = 'identity_unknown'
                    for action in ('cancel', 'resume'):
                        snapshot['actions'][action] = {'allowed': False, 'reason': 'Historical worker state is unavailable'}
                state = (snapshot['phase'], snapshot['outcome'], json.dumps(snapshot['issues'], sort_keys=True),
                         json.dumps(snapshot['backend_errors'], sort_keys=True), snapshot['worker_state'],
                         json.dumps(snapshot['actions'], sort_keys=True))
                self.cursor[job] = seq
                if state != self.last_state.get(job):
                    self.pending.pop(job, None)
                    self._emit(job, seq, snapshot)
                else:
                    now = time.monotonic()
                    if now - self.last_routine.get(job, 0) >= .25:
                        self.pending.pop(job, None)
                        self._emit(job, seq, snapshot)
                        self.last_routine[job] = now
                    else:
                        self.pending[job] = (seq, snapshot)
                        if job not in self.timers:
                            delay = max(1, int((.25 - (now - self.last_routine[job])) * 1000) + 1)
                            self.timers[job] = self.glib.timeout_add(delay, self._flush, job)
                self.last_state[job] = state
            # Side effects use the current authoritative row, never historical results.
            self.observe(row)

    def _emit(self, job, sequence, snapshot):
        self.emit(job, sequence, json.dumps(snapshot, separators=(',', ':')))

    def _flush(self, job):
        self.timers.pop(job, None)
        item = self.pending.pop(job, None)
        if item:
            self._emit(job, *item)
            self.last_routine[job] = time.monotonic()
        return False

    def close(self):
        for source in list(self.watches.values()) + list(self.timers.values()):
            self.glib.source_remove(source)
        self.watches.clear()
        self.timers.clear()

def run_daemon(config_path=None, concurrency=1):
    if not isinstance(concurrency, int) or isinstance(concurrency, bool) or concurrency < 1:
        raise ValueError('concurrency must be a positive integer')
    try:
        import gi
        gi.require_version('Gio', '2.0')
        from gi.repository import Gio, GLib
    except (ImportError, ValueError) as exc:
        raise RuntimeError('daemon requires python3-gi and Gio') from exc
    from mdma.removable import UDisks
    from mdma.service_controller import ServiceConfig, ServiceController
    from mdma.service_notifications import DesktopNotifier
    from mdma.state import StateStore

    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    reply = bus.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
                          'RequestName', GLib.Variant('(su)', (BUS, 4)), GLib.VariantType.new('(u)'),
                          Gio.DBusCallFlags.NONE, 3000, None).unpack()[0]
    if reply != 1:
        raise RuntimeError('another mdma daemon owns the session bus name')
    udisks = UDisks()
    discovery = None
    def cached_devices():
        snapshot = discovery.snapshot()
        if not snapshot.ready:
            raise RequestError('Unavailable', 'Device discovery is unavailable')
        return snapshot.devices
    controller = ServiceController(ServiceConfig(config_path=config_path, concurrency=concurrency), StateStore(), udisks,
                                   devices=cached_devices)
    adapter = SessionAdapter(controller, cached_devices)
    notifier = DesktopNotifier(bus)
    automation_notifications = AutomationNotifications(notifier)
    node = Gio.DBusNodeInfo.new_for_xml(XML)
    eject_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mdma-eject')
    eject_pending = False
    refresh_timer = None
    devices = None
    def emit_devices():
        nonlocal devices
        try:
            value = adapter.devices()
            automation_notifications.observe(value['devices'])
        except Exception:
            value = {'schema_version': 1, 'devices': [],
                     'error': {'code': 'unavailable', 'message': 'Device discovery is unavailable'}}
        current = json.dumps(value, sort_keys=True, separators=(',', ':'))
        if current != devices:
            devices = current
            bus.emit_signal(None, PATH, BUS, 'DevicesChanged', GLib.Variant('(us)', (1, current)))

    def discovered(snapshot):
        if snapshot.ready:
            controller.scheduler.changed(controller.clock() - controller.scheduler.debounce)
        emit_devices()

    discovery = AsyncDiscovery(udisks, GLib.idle_add, discovered)
    def refresh_later():
        nonlocal refresh_timer
        refresh_timer = None
        discovery.request_refresh()
        return False

    def changed(*_args):
        nonlocal refresh_timer
        discovery.invalidate()
        emit_devices()
        if refresh_timer is not None:
            GLib.source_remove(refresh_timer)
        refresh_timer = GLib.timeout_add(500, refresh_later)
    def method_call(_connection, _sender, _path, _interface, method, parameters, invocation):
        nonlocal eject_pending
        arguments = parameters.unpack()
        if arguments[0] != 1:
            invocation.return_dbus_error(BUS + '.Error.UnsupportedVersion', 'Only API version 1 is supported')
            return
        if method == 'Eject':
            if arguments[0] != 1:
                invocation.return_dbus_error(BUS + '.Error.UnsupportedVersion', 'Only API version 1 is supported')
                return
            if eject_pending or auto_removal.pending:
                invocation.return_dbus_error(BUS + '.Error.Busy', 'A removal operation is already in progress')
                return
            eject_pending = True
            future = eject_executor.submit(adapter.call, method, *arguments, reserved_removal=True)
            def complete():
                nonlocal eject_pending
                eject_pending = False
                try:
                    invocation.return_value(GLib.Variant('(s)', (future.result(),)))
                except RequestError as exc:
                    invocation.return_dbus_error(BUS + '.Error.' + exc.name, str(exc))
                except Exception:
                    invocation.return_dbus_error(BUS + '.Error.Unavailable', 'Service operation unavailable')
                changed()
                return False
            future.add_done_callback(lambda _future: GLib.idle_add(complete))
            return
        try:
            if method in ('ListJobs', 'GetJob'):
                bridge.replay()
            try:
                value = adapter.call(method, *arguments)
            finally:
                if method in ('StartImport', 'Resume', 'Cancel'):
                    bridge.sync()
            invocation.return_value(GLib.Variant('(s)', (value,)))
        except RequestError as exc:
            invocation.return_dbus_error(BUS + '.Error.' + exc.name, str(exc))
        except Exception:
            invocation.return_dbus_error(BUS + '.Error.Unavailable', 'Service operation unavailable')
    registration = bus.register_object(PATH, node.interfaces[0], method_call, None, None)
    system = controller.udisks.transport.bus
    subscription = system.signal_subscribe('org.freedesktop.UDisks2', None, None, None, None,
                                           Gio.DBusSignalFlags.NONE, changed)
    discovery.request_refresh()
    # Reconcile workers while the initial discovery is still in flight.
    controller._rows = controller.manager.reconcile()
    notifications = JobNotifications(notifier, controller)
    def removal_dispatch(done):
        def finish():
            try:
                return done()
            finally:
                changed()
        GLib.idle_add(finish)
    auto_removal = AutoRemoval(controller, notifier, eject_executor.submit, removal_dispatch)
    adapter.removal_pending = lambda: eject_pending or auto_removal.pending
    def removal_changed():
        def publish():
            bridge.sync()
            emit_devices()
            return False
        GLib.idle_add(publish)
    adapter.removal_changed = removal_changed
    def observe_job(row):
        notifications.observe(row)
        if not eject_pending:
            auto_removal.observe(row)
    bridge = WorkerEventBridge(controller, adapter, GLib,
        lambda job, seq, snapshot: bus.emit_signal(None, PATH, BUS, 'JobChanged',
            GLib.Variant('(usts)', (1, job, seq, snapshot))), observe_job)
    bridge.sync()
    last_error = None
    service_error = None
    adapter.service_error = lambda: service_error
    def tick():
        nonlocal last_error, service_error
        try:
            if eject_pending or auto_removal.pending or not discovery.snapshot().ready:
                controller._rows = controller.manager.poll()
            else:
                controller.tick()
            bridge.sync()
            last_error = None
            service_error = None
            emit_devices()
        except Exception as exc:
            code = type(exc).__name__
            if code != last_error:
                logging.getLogger(__name__).error('Service tick failed (%s)', code)
                last_error = code
            service_error = {'code': 'service_unavailable', 'message': 'Automatic import service needs attention.'}
            emit_devices()
        return True
    GLib.timeout_add(250, tick)
    try:
        GLib.MainLoop().run()
    finally:
        bridge.close()
        system.signal_unsubscribe(subscription)
        bus.unregister_object(registration)
        if refresh_timer is not None:
            GLib.source_remove(refresh_timer)
        discovery.close()
        eject_executor.shutdown(wait=False, cancel_futures=True)
    return 0
