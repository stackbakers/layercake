"""Harness-independent user and attached-supervisor command interface."""
import argparse
import copy
import json
import os
from pathlib import Path
import signal
import sys
import time
import uuid
from . import adapters
from .config import DeliveryError, Repository, SKILL, atomic_json, read_json, setup, set_value, validate, merge, within
from .process import Sandbox
from .runner import Runner, new_state, run_guarded
from .storage import Journal, RepoLock, alive, snapshot, files


def emit(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def public_state(s):
    keys = ('run_id', 'cwd', 'status', 'reason', 'snapshot', 'counters', 'seconds', 'known_cost',
            'unknown_cost_calls', 'cost_gap', 'checks', 'next_phase', 'feedback', 'versions')
    return {k: s.get(k) for k in keys}


def exit_status(s):
    return {'PASSED': 0, 'NEEDS_SUPERVISOR': 5, 'BLOCKED': s.get('exit_code', 5),
            'BUDGET_EXHAUSTED': 6, 'FAILED': 7, 'INTERRUPTED': 130, 'CANCELLED': 130}.get(s['status'], 5)


def parser():
    p = argparse.ArgumentParser(prog='agent-delivery', description='Rollenbasierte Delegation mit geprüften Budgets und Snapshots.')
    commands = p.add_subparsers(dest='command', required=True)
    help_p = commands.add_parser('help'); help_p.add_argument('topic', nargs='?')
    config = commands.add_parser('config')
    config.add_argument('--file'); config.add_argument('--accept-defaults', action='store_true')
    sub = config.add_subparsers(dest='operation')
    show = sub.add_parser('show'); show.add_argument('--json', action='store_true')
    set_p = sub.add_parser('set'); set_p.add_argument('key'); set_p.add_argument('value')
    sub.add_parser('validate')
    profile = sub.add_parser('profile')
    profile.add_argument('name', choices=['autonomous'])
    profile.add_argument('--supervisor-resource', required=True)
    reset = sub.add_parser('reset'); reset.add_argument('--yes', action='store_true')
    doctor = commands.add_parser('doctor'); doctor.add_argument('--live', action='store_true')
    doctor.add_argument('--accept-cost', action='store_true'); doctor.add_argument('--resource')
    run = commands.add_parser('run')
    source = run.add_mutually_exclusive_group(required=True)
    source.add_argument('--change'); source.add_argument('--task-file')
    run.add_argument('--config-file'); run.add_argument('--accept-defaults', action='store_true')
    status = commands.add_parser('status'); status.add_argument('run_id', nargs='?')
    resume = commands.add_parser('resume'); resume.add_argument('run_id')
    resume.add_argument('--decision'); resume.add_argument('--use-current-config', action='store_true')
    cancel = commands.add_parser('cancel'); cancel.add_argument('run_id')
    return p


def configure(repo, args):
    config, sources = repo.config(require_consent=False)
    if args.operation == 'show':
        # All schema fields are nonsecret; unknown fields are rejected before printing.
        provenance = {}
        def walk(value, prefix=''):
            for key, item in value.items():
                path = prefix + key
                if isinstance(item, dict):
                    walk(item, path + '.')
                else:
                    provenance[path] = 'defaults'
        walk(config)
        for source in ('team', 'local'):
            if source in sources:
                overlay = read_json(sources[source])
                for key in provenance:
                    node = overlay
                    for part in key.split('.'):
                        if not isinstance(node, dict) or part not in node:
                            break
                        node = node[part]
                    else:
                        provenance[key] = source
        emit({'effective': config, 'sources': sources, 'provenance': provenance})
    elif args.operation == 'validate':
        repo.config()
        emit({'valid': True, 'configured': config['configured']})
    elif args.operation == 'set':
        # An unrelated edit must not approve inherited broker settings.
        repo.config()
        updated = set_value(config, args.key, json.loads(args.value))
        if args.key == 'review.final_repair_max':
            reserve = 1 + 2 * updated['review']['final_repair_max']
            updated['budget']['final_reserve_calls'] = max(
                updated['budget']['final_reserve_calls'], reserve)
        validate(updated, repo.root)
        atomic_json(repo.config_path, updated)
        print('Konfiguration atomar aktualisiert; aktive Runs behalten ihren Snapshot.')
    elif args.operation == 'profile':
        repo.config()
        resource = next((r for r in config['resources'] if r['id'] == args.supervisor_resource), None)
        if not resource or not resource['enabled'] or 'supervisor' not in resource['supported_roles']:
            raise DeliveryError('Autonomieprofil benötigt eine aktivierte Supervisor-Ressource')
        config['supervisor']['mode'] = 'detached'
        config['roles']['supervisor']['candidates'] = [resource['id']]
        config['budget'].update(max_calls=80, max_wall_minutes=2880, max_call_minutes=60,
                                final_reserve_calls=16, final_reserve_minutes=720)
        config['repair'].update(regular_soft=15, regular_hard=15, max_total=15)
        config['review']['final_repair_max'] = 5
        validate(config, repo.root)
        atomic_json(repo.config_path, config)
        print('Autonomieprofil lokal gespeichert; bestehende Runs unverändert.')
    elif args.operation == 'reset':
        if not args.yes and (not sys.stdin.isatty() or input('Lokale Konfiguration zurücksetzen? [ja/NEIN] ').strip().lower() != 'ja'):
            raise DeliveryError('Reset benötigt ausdrückliche Bestätigung')
        atomic_json(repo.config_path, read_json(SKILL / 'config/defaults.json'))
        print('Konfiguration zurückgesetzt; Laufdaten erhalten.')
    elif args.file:
        if not args.accept_defaults:
            raise DeliveryError('--file benötigt --accept-defaults als ausdrückliche Annahme')
        proposed = merge(config, read_json(args.file))
        proposed['configured'] = True
        validate(proposed, repo.root)
        atomic_json(repo.config_path, proposed)
        print('Explizite Konfiguration lokal übernommen.')
    elif not sys.stdin.isatty():
        raise DeliveryError('CONFIG_REQUIRED: TTY oder config --file DATEI --accept-defaults erforderlich', 3)
    else:
        setup(repo, config)


def load_task(repo, args, config):
    if args.task_file:
        return read_json(args.task_file)
    change = args.change
    if not change or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_' for c in change):
        raise DeliveryError('Ungültige Change-ID')
    path = within(repo.root, 'openspec/changes/' + change)
    if not path.is_dir():
        raise DeliveryError('OpenSpec-Change nicht gefunden')
    # Native OpenSpec requirements remain context; no LLM or guessed task selection.
    context = sorted(p.relative_to(repo.root).as_posix() for p in path.rglob('*.md'))
    if not context:
        raise DeliveryError('Change enthält keine Anforderungsdokumente')
    return {'task_id': change, 'run_id': 'new', 'role': 'implementer',
            'goal': f'OpenSpec-Change {change} vollständig umsetzen',
            'acceptance_criteria': [f'Alle Anforderungen und Tasks des Changes {change} sind nachweisbar erfüllt'],
            'dependencies': [], 'context_files': context, 'write_scope': ['.'],
            'non_goals': ['Keine Commits, Pushes, Deployments; keine Abschwächung der OpenSpec-Anforderungen'],
            'check_ids': [c['id'] for c in config['verification']['checks'] if c['required']],
            'base_snapshot': snapshot(repo.root), 'max_minutes': config['budget']['max_call_minutes'],
            'premium_exception_reason': None}


def start(repo, args):
    if os.environ.get('AGENT_DELIVERY_WORKER'):
        raise DeliveryError('Rekursive Worker-Delegation ist deaktiviert', 4)
    config, _ = repo.config(require_consent=False)
    if args.config_file:
        configure(repo, argparse.Namespace(operation=None, file=args.config_file, accept_defaults=args.accept_defaults))
        config, _ = repo.config()
    if not config['configured']:
        if not sys.stdin.isatty():
            raise DeliveryError('CONFIG_REQUIRED: agent-delivery config oder explizite --config-file/--accept-defaults', 3)
        config = setup(repo, config)
    # Execute only after full validation and local broker consent.
    config, _ = repo.config()
    task = load_task(repo, args, config)
    run_id = uuid.uuid4().hex
    with RepoLock(repo, run_id):
        journal = Journal(repo, run_id)
        s = new_state(repo, config, task, run_id)
        journal.save(s)
        state = run_guarded(Runner(repo, journal, s))
        if state['status'] == 'NEEDS_SUPERVISOR' and not state['tasks']:
            proposal = {'action': 'plan', 'snapshot': state['snapshot'],
                        'reason': 'Durch Supervisor prüfen: kohärentes einzelnes Arbeitspaket', 'packages': [task]}
            atomic_json(journal.path / 'plan.proposal.json', proposal)
        emit(public_state(state))
        return exit_status(state)


def resume(repo, args):
    if os.environ.get('AGENT_DELIVERY_WORKER'):
        raise DeliveryError('Rekursive Delegation deaktiviert', 4)
    journal = Journal(repo, args.run_id)
    with RepoLock(repo, args.run_id):
        s = journal.load()
        if s['cwd'] != str(repo.root):
            raise DeliveryError('Resume muss im ursprünglichen Worktree erfolgen')
        if s['status'] == 'CANCELLED' or (s['status'] == 'PASSED' and s['snapshot'] == snapshot(repo.root)):
            emit(public_state(s)); return exit_status(s)
        if alive(s.get('active_process')):
            raise DeliveryError('BLOCKED: Agent noch aktiv', 5)
        runner = Runner(repo, journal, s)
        if s.get('reserved_seconds'):
            s['seconds'] += s.pop('reserved_seconds')
        invalidated = False
        current = snapshot(repo.root)
        if current != s['snapshot'] or s.get('pending_import') or s.get('inflight_phase'):
            s.update(snapshot=current, review_snapshot=None, final_snapshot=None, checks=[], sessions={},
                     pending_import=None, inflight_phase=None)
            s['brief']['snapshot'] = current
            invalidated = True
        if args.use_current_config:
            c, _ = repo.config()
            previous_config = copy.deepcopy(s['config'])
            next_config = copy.deepcopy(c)
            for value in (previous_config, next_config):
                value.pop('budget', None)
                value.pop('repair', None)
                value.get('review', {}).pop('final_repair_max', None)
            s['config'] = c; runner.c = c
            invalidated = invalidated or previous_config != next_config
        for harness, version in list(s['versions'].items()):
            actual = adapters.probe(harness)
            if actual['version'] != version:
                invalidated = True
        if invalidated:
            s['tasks'] = []
            s['task_index'] = 0
            s['sessions'] = {}
            s['final_repair_task'] = None
            if s.get('final_context'):
                s['after_check'] = 'FINAL_REVIEW'
            runner.handoff('Externe Änderung/Konfiguration/Version: Neuplanung; alle Budgets erhalten',
                           'CHECK' if s.get('final_context') else 'IMPLEMENT')
        elif s['status'] in ('INTERRUPTED', 'FAILED', 'BLOCKED', 'BUDGET_EXHAUSTED'):
            runner.handoff('Unterbrochene Arbeit prüfen; kein blinder Neustart eines Schreibers', s.get('next_phase', 'IMPLEMENT'))
        runner.preflight()
        if args.decision:
            runner.decision(read_json(args.decision))
        state = run_guarded(runner)
        emit(public_state(state))
        return exit_status(state)


def cancel(repo, args):
    journal = Journal(repo, args.run_id)
    s = journal.load()
    if s['status'] in ('PASSED', 'CANCELLED'):
        emit(public_state(s)); return 0
    lock_path = repo.data / 'lock'
    owner = read_json(lock_path) if lock_path.exists() and lock_path.stat().st_size else None
    atomic_json(journal.path / 'cancel-request.json', {'requested': True})
    if owner and owner['run_id'] == args.run_id and alive(owner):
        os.kill(owner['pid'], signal.SIGTERM)
        until = time.monotonic() + 5
        while alive(owner) and time.monotonic() < until:
            time.sleep(.05)
        if alive(owner):
            raise DeliveryError('BLOCKED: Runner beendet sich noch; erneut Status prüfen', 5)
    child = s.get('active_process')
    if alive(child) and os.getpgid(child['pid']) == child['pid']:
        os.killpg(child['pid'], signal.SIGTERM)
        time.sleep(.1)
        if alive(child):
            os.killpg(child['pid'], signal.SIGKILL)
    with RepoLock(repo, args.run_id):
        s = journal.load()
        s.update(status='CANCELLED', active_process=None, reason='Explizit abgebrochen')
        journal.save(s); journal.event('cancelled')
    emit(public_state(s)); return 0


def main(argv=None):
    os.umask(0o077)
    args = parser().parse_args(argv)
    try:
        if args.command == 'help':
            print((SKILL / 'references/help.md').read_text())
            return 0
        if args.command == 'doctor':
            probes = {h: adapters.probe(h) for h in adapters.HARNESS_BINARIES}
            try:
                direct = Repository().config()[0]['execution'].get('mode', 'sandbox') == 'direct'
            except DeliveryError as exc:
                if 'Nicht in einem' not in str(exc):
                    raise
                direct = False
            sandbox = {'available': True, 'mode': 'direct', 'reason': None} if direct else Sandbox().diagnose()
            emit({'harnesses': probes, 'filesystem_sandbox': sandbox['available'], 'sandbox_diagnostics': sandbox,
                  'auth_note': 'present = lokale Anmeldung, keine bestätigte Provider-Nutzbarkeit'})
            if args.live:
                if not args.accept_cost or not args.resource:
                    raise DeliveryError('Live-Smoke benötigt --accept-cost --resource ID (höchstens ein 60s-Aufruf)')
                return live_probe(Repository(), args)
            return 0 if sandbox['available'] and all(p['capabilities'] for p in probes.values()) else 4
        repo = Repository()
        if args.command == 'config':
            configure(repo, args); return 0
        if args.command == 'run':
            return start(repo, args)
        if args.command == 'resume':
            return resume(repo, args)
        if args.command == 'cancel':
            return cancel(repo, args)
        if args.command == 'status':
            if args.run_id:
                journal = Journal(repo, args.run_id)
            else:
                runs = sorted((repo.data / 'runs').glob('*/state.json'), key=lambda p: p.stat().st_mtime)
                if not runs:
                    raise DeliveryError('Keine Läufe vorhanden')
                journal = Journal(repo, runs[-1].parent.name)
            emit(public_state(journal.load())); return 0
    except (DeliveryError, ValueError, OSError) as exc:
        if isinstance(exc, DeliveryError):
            print(str(exc), file=sys.stderr); return exc.code
        print(f'Fehler: {type(exc).__name__}; Eingaben/Pfade prüfen', file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print('Abgebrochen', file=sys.stderr); return 130


def live_probe(repo, args):
    """Explicit one-call smoke through the same sandbox, state and budget path."""
    config, _ = repo.config()
    resources = [r for r in config['resources'] if r['id'] == args.resource]
    if not resources or not resources[0]['model_id']:
        raise DeliveryError('Live-Smoke benötigt eine konkrete Modell-ID')
    resource = copy.deepcopy(resources[0]); resource['availability'] = 'ready'
    config = copy.deepcopy(config)
    config['configured'] = True
    config['resources'] = [resource]
    resource['supported_roles'] = list(config['roles'])
    for binding in config['roles'].values():
        binding['candidates'] = [resource['id']]
    task = {'task_id': 'live-smoke', 'run_id': 'new', 'role': 'implementer',
            'goal': 'Lies AGENTS.md falls vorhanden mit einem Dateitool. Keine Änderungen. Liefere einen gültigen Bericht.',
            'acceptance_criteria': ['Mindestens eine Repositorydatei mit einem Tool gelesen und Inhalt im Bericht belegt'],
            'dependencies': [], 'context_files': [], 'write_scope': ['.'], 'non_goals': ['Keine Änderungen'],
            'check_ids': [], 'base_snapshot': snapshot(repo.root), 'max_minutes': 1, 'premium_exception_reason': None}
    run_id = 'smoke-' + uuid.uuid4().hex
    with RepoLock(repo, run_id):
        journal = Journal(repo, run_id)
        state = new_state(repo, config, task, run_id)
        runner = Runner(repo, journal, state)
        if not runner.direct and not runner.sandbox.probe():
            raise DeliveryError('RESOURCE_UNAVAILABLE: Sandbox fehlt', 4)
        journal.save(state)
        report = runner.invoke('reviewer', task)
        ok = runner.approved(report, task)
        runner.transition('PASSED' if ok else 'FAILED', 'Live-Smoke, keine Qualitätsfreigabe eines Changes')
        emit({'run_id': run_id, 'report': report, 'model': resource['model_id'], 'usage': state['known_cost'], 'cost_unknown': state['unknown_cost_calls']})
        if ok:
            original, _ = repo.config()
            for r in original['resources']:
                if r['id'] == args.resource:
                    r['availability'] = 'ready'
            atomic_json(repo.config_path, original)
        return 0 if ok else 7
