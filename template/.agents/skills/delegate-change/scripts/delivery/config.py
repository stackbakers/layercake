"""Configuration merging, validation and explicit repository-local consent."""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

SKILL = Path(__file__).resolve().parents[2]


class DeliveryError(Exception):
    def __init__(self, message, code=2):
        super().__init__(message)
        self.code = code


def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        raise DeliveryError(f'{path}: ungültig/unlesbar; Datei reparieren, kein automatischer Reset ({type(exc).__name__})') from exc


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix='.write-')
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def merge(base, overlay):
    result = copy.deepcopy(base)
    for key, value in overlay.items():
        result[key] = merge(result[key], value) if isinstance(value, dict) and isinstance(result.get(key), dict) else copy.deepcopy(value)
    return result


def schema_check(value, relative):
    try:
        from jsonschema import Draft202012Validator
    except ImportError as exc:
        raise DeliveryError('python3-jsonschema fehlt; Container neu bauen.', 4) from exc
    errors = sorted(Draft202012Validator(read_json(SKILL / relative)).iter_errors(value), key=lambda e: str(e.path))
    if errors:
        error = errors[0]
        # Do not echo instance values: an invalid imported value may contain a secret.
        raise DeliveryError(f'Schemafehler {".".join(map(str, error.path)) or "/"}: {error.validator}')


def within(root, relative):
    if not isinstance(relative, str) or Path(relative).is_absolute() or '..' in Path(relative).parts:
        raise DeliveryError('Pfad muss relativ und ohne .. sein')
    candidate = (root / relative).resolve()
    if not candidate.is_relative_to(root.resolve()) or '.git' in Path(relative).parts:
        raise DeliveryError('Pfad verlässt erlaubten Arbeitsbereich')
    return candidate


class Repository:
    def __init__(self, cwd=None):
        def git(*args):
            p = subprocess.run(['git', *args], cwd=cwd, capture_output=True, text=True)
            if p.returncode:
                raise DeliveryError('Nicht in einem unterstützten Git-Arbeitsverzeichnis')
            return p.stdout.strip()
        if git('rev-parse', '--is-bare-repository') == 'true':
            raise DeliveryError('Bare-Repositories werden nicht unterstützt')
        self.root = Path(git('rev-parse', '--show-toplevel')).resolve()
        self.common = Path(git('rev-parse', '--path-format=absolute', '--git-common-dir')).resolve()
        self.git_dir = Path(git('rev-parse', '--absolute-git-dir')).resolve()
        self.data = self.common / 'agent-delivery'
        self.migration_complete = self.data / 'config-migration-complete.json'
        self.migration_pending = self.git_dir / 'agent-delivery-config-migration-pending.json'
        self.config_path = self.root / '.agent-delivery/config.json'
        self.local_config_path = self.root / '.agent-delivery/config.local.json'
        self.legacy_config_path = self.data / 'config.json'

    def config(self, require_consent=True):
        if self.migration_pending.exists() or (self.legacy_config_path.exists()
                and not self.migration_complete.exists()
                and not (self.config_path.exists() and self.local_config_path.exists())):
            raise DeliveryError('CONFIG_REQUIRED: alte Konfiguration mit agent-delivery config migrate übernehmen', 3)
        config = read_json(SKILL / 'config/defaults.json')
        sources = {'defaults': str(SKILL / 'config/defaults.json')}
        if self.config_path.exists():
            policy = read_json(self.config_path)
            schema_check(policy, 'config/project.schema.json')
            config = merge(config, policy)
            sources['team'] = str(self.config_path)
        local = {}
        if self.local_config_path.exists():
            local = read_json(self.local_config_path)
            schema_check(local, 'config/local.schema.json')
            sources['local'] = str(self.local_config_path)
        config['configured'] = local.get('configured', False)
        for resource in config['resources']:
            resource['availability'] = local.get('availability', {}).get(resource['id'], 'unverified')
        broker = config['verification'].get('broker')
        if broker is not None:
            broker['program'] = local.get('broker_program')
        # Validate policy independently of host availability and consent for show/setup.
        validate(config, self.root, check_brokers=False)
        broker_checks = [c for c in config['verification']['checks'] if c.get('executor') == 'broker']
        if require_consent and broker_checks:
            verification = local.get('verification', {})
            if (verification.get('broker') != broker or
                    any(c not in verification.get('checks', []) for c in broker_checks)):
                raise DeliveryError('Prüf-Broker benötigt explizite lokale Zustimmung')
        if require_consent and config['execution'].get('mode', 'sandbox') == 'direct':
            if local.get('execution', {}).get('mode') != 'direct':
                raise DeliveryError('Direkte Ausführung benötigt explizite lokale Zustimmung')
        if require_consent:
            check_local_target(self)
            validate(config, self.root)
        return config, sources


def split_config(config):
    """Separate effective policy from machine state and exact consent receipts."""
    policy = copy.deepcopy(config)
    local = {'configured': policy.pop('configured', False), 'availability': {}}
    for resource in policy['resources']:
        local['availability'][resource['id']] = resource.pop('availability', 'unverified')
    broker = policy['verification'].get('broker')
    if broker is not None:
        local['broker_program'] = broker.pop('program')
    local['execution'] = {'mode': config['execution'].get('mode', 'sandbox')}
    local['verification'] = {
        'broker': copy.deepcopy(config['verification'].get('broker')),
        'checks': [copy.deepcopy(c) for c in config['verification']['checks'] if c.get('executor') == 'broker']}
    schema_check(policy, 'config/project.schema.json')
    schema_check(local, 'config/local.schema.json')
    return policy, local


def check_local_target(repo):
    tracked = subprocess.run(['git', 'ls-files', '--error-unmatch', '--', '.agent-delivery/config.local.json'],
                             cwd=repo.root, capture_output=True)
    if tracked.returncode == 0:
        raise DeliveryError('Lokale Konfiguration ist bereits versioniert; zuerst bewusst aus Git entfernen')


def save_local(repo, local):
    schema_check(local, 'config/local.schema.json')
    check_local_target(repo)
    ignore = repo.root / '.gitignore'
    rule = '/.agent-delivery/config.local.json'
    text = ignore.read_text() if ignore.exists() else ''
    if rule not in text.splitlines():
        # Ignore is installed before any local data is written.
        ignore.write_text(text + ('\n' if text and not text.endswith('\n') else '') + rule + '\n')
    atomic_json(repo.local_config_path, local)


def save_config(repo, config, approve=False):
    validate(config, repo.root, check_brokers=approve)
    policy, local = split_config(config)
    if approve:
        check_local_target(repo)
    atomic_json(repo.config_path, policy)
    if approve:
        save_local(repo, local)


def validate(c, root, check_brokers=True):
    schema_check(c, 'config/config.schema.json')
    resources = {r['id']: r for r in c['resources']}
    if len(resources) != len(c['resources']):
        raise DeliveryError('Doppelte Ressourcen-ID')
    for role, binding in c['roles'].items():
        for rid in binding['candidates']:
            if rid not in resources or role not in resources[rid]['supported_roles']:
                raise DeliveryError(f'Ungültige Rollenbindung: {role}')
    for r in c['resources']:
        if r['harness'] not in ('codex', 'claude-code', 'deepseek-harness'):
            raise DeliveryError('Unbekannter Harness')
    for name in ('regular', 'escalated'):
        if c['repair'][name + '_soft'] > c['repair'][name + '_hard']:
            raise DeliveryError('Soft-Limit überschreitet Hard-Limit')
    b = c['budget']
    if b['final_reserve_calls'] < 1 + 2 * c['review']['final_repair_max'] or b['final_reserve_calls'] >= b['max_calls']:
        raise DeliveryError('Unzureichende Abschlussreserve/Aufrufbudget')
    if b['final_reserve_minutes'] < b.get('final_check_minutes',0):
        raise DeliveryError('Unzureichende Abschlusszeit für konfigurierte Prüfkapazität')
    if b['final_reserve_minutes'] >= b['max_wall_minutes']:
        raise DeliveryError('Zeitreserve muss kleiner als Gesamtbudget sein')
    if b['mode'] != 'calls_and_time':
        if not b['max_cost'] or b['final_reserve_cost'] is None or not 0 <= b['final_reserve_cost'] < b['max_cost']:
            raise DeliveryError('Geldbudget und Abschlussreserve erforderlich')
        for r in c['resources']:
            if r['enabled'] and r['pricing']['currency'] != b['currency']:
                raise DeliveryError('Preiswährung stimmt nicht mit Budget überein')
    required_checks=[check for check in c['verification']['checks'] if check['required']]
    if required_checks and not any('final_verify' in check.get('phases',['package','final_verify']) for check in required_checks):
        raise DeliveryError('Pflichtprüfung für frische finale Verifikation fehlt')
    ids = set()
    for check in c['verification']['checks']:
        if check['id'] in ids:
            raise DeliveryError('Doppelte Prüf-ID')
        ids.add(check['id'])
        within(root, check['cwd'])
        if check_brokers and check.get('executor', 'sandbox') == 'broker':
            validate_broker(c['verification'].get('broker'), root)
    if c['execution']['allow_parallel_writers_in_worktrees']:
        raise DeliveryError('Parallele Schreiber werden in Version 1 nicht unterstützt')


def validate_broker(broker, root):
    """Only an explicitly configured, pinned entrypoint outside the source tree."""
    if not broker:
        raise DeliveryError('Prüf-Broker muss ausdrücklich lokal konfiguriert sein')
    if not broker.get('program'):
        raise DeliveryError('Prüf-Broker benötigt lokalen broker_program-Pfad')
    path = Path(broker['program'])
    if not path.is_absolute() or path.resolve().is_relative_to(root.resolve()):
        raise DeliveryError('Prüf-Broker muss außerhalb des Repositorys installiert sein')
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise DeliveryError('Prüf-Broker fehlt oder ist nicht lesbar', 4) from exc
    if hashlib.sha256(data).hexdigest() != broker['sha256']:
        raise DeliveryError('Prüf-Broker stimmt nicht mit freigegebenem Hash überein', 4)
    return data


def attached_config(value):
    """Remove obsolete Attached wiring without changing limits or permissions."""
    result = copy.deepcopy(value)
    if result.get('supervisor', {}).get('mode', 'attached') != 'attached':
        raise DeliveryError('Detached-Konfiguration wird nicht unterstützt')
    result.pop('supervisor', None)
    result.get('roles', {}).pop('supervisor', None)
    result.get('budget', {}).pop('final_supervisor_calls', None)
    for resource in result.get('resources', []):
        resource['supported_roles'] = [r for r in resource['supported_roles'] if r != 'supervisor']
    return result


def migration_shape(value):
    """Reject malformed containers before filling optional legacy fields."""
    if not isinstance(value, dict):
        raise DeliveryError('Migrationskonfiguration muss ein Objekt sein')
    resources = value.get('resources', [])
    verification = value.get('verification', {})
    if not isinstance(resources, list) or any(not isinstance(r, dict) for r in resources):
        raise DeliveryError('Migrationsressourcen müssen eine Liste von Objekten sein')
    if not isinstance(verification, dict):
        raise DeliveryError('Migrationsprüfungen müssen ein Objekt sein')
    broker = verification.get('broker')
    if broker is not None and not isinstance(broker, dict):
        raise DeliveryError('Migrationsbroker muss ein Objekt sein')


def migration_effective(policy, local):
    schema_check(policy, 'config/project.schema.json')
    schema_check(local, 'config/local.schema.json')
    effective = merge(read_json(SKILL / 'config/defaults.json'), policy)
    effective['configured'] = local.get('configured', False)
    for resource in effective['resources']:
        resource['availability'] = local.get('availability', {}).get(resource['id'], 'unverified')
    if effective['verification'].get('broker') is not None:
        effective['verification']['broker']['program'] = local.get('broker_program')
    return effective


def migrate(repo):
    if not repo.legacy_config_path.exists():
        raise DeliveryError('Keine alte Konfiguration zur Übernahme vorhanden')
    if repo.migration_pending.exists():
        pending = read_json(repo.migration_pending)
        if not isinstance(pending, dict) or set(pending) != {'policy', 'local'}:
            raise DeliveryError('Unvollständiger Migrationsnachweis: ursprüngliche Teamdatei aus Sicherung wiederherstellen')
        policy, local = pending['policy'], pending['local']
        effective = migration_effective(policy, local)
        validate(effective, repo.root)
    else:
        legacy = read_json(repo.legacy_config_path)
        if not isinstance(legacy, dict):
            raise DeliveryError('Alte Konfiguration muss ein Objekt sein')
        defaults = read_json(SKILL / 'config/defaults.json')
        defaults['supervisor'] = {'mode': 'attached'}
        defaults['roles']['supervisor'] = {'candidates': [], 'fresh_context': False}
        team = read_json(repo.config_path) if repo.config_path.exists() else {}
        migration_shape(team)
        effective = merge(merge(defaults, team), legacy)
        effective['configured'] = legacy.get('configured', False)
        migration_shape(effective)
        previous_local = {}
        if repo.migration_complete.exists() and repo.local_config_path.exists():
            previous_local = read_json(repo.local_config_path)
            schema_check(previous_local, 'config/local.schema.json')
        for resource in effective.get('resources', []):
            if not isinstance(resource.get('id'), str):
                raise DeliveryError('Migrationsressource benötigt eine gültige ID')
            resource.setdefault('availability', previous_local.get('availability', {}).get(resource.get('id'), 'unverified'))
        broker = effective.get('verification', {}).get('broker')
        if broker is not None and 'program' not in broker and previous_local.get('broker_program'):
            broker['program'] = previous_local['broker_program']
        schema_check(effective, 'config/legacy.schema.json')
        effective = attached_config(effective)
        validate(effective, repo.root)
        policy, local = split_config(effective)
        # Team rules alone never granted host-side execution consent in the old format.
        local['execution'] = {'mode': legacy.get('execution', {}).get('mode', 'sandbox')}
        approved = legacy.get('verification', {})
        approved_broker = approved.get('broker')
        if approved_broker != effective['verification'].get('broker'):
            approved_broker = None
        local['verification'] = {'broker': approved_broker,
                                 'checks': [c for c in approved.get('checks', []) if c.get('executor') == 'broker']}
        schema_check(local, 'config/local.schema.json')
    # Check every target before touching any file. Partial identical writes resume safely.
    for path, target, schema in ((repo.config_path, policy, 'project'),
                                 (repo.local_config_path, local, 'local')):
        if path.exists():
            existing = read_json(path)
            if schema == 'project':
                migration_shape(existing)
                # Validate the overlay after merging it with the complete target.
                candidate = merge(effective, existing)
                legacy_wiring = ('supervisor' in candidate
                    or (isinstance(candidate.get('budget'), dict) and 'final_supervisor_calls' in candidate['budget'])
                    or (isinstance(candidate.get('roles'), dict) and 'supervisor' in candidate['roles'])
                    or any(isinstance(r.get('supported_roles'), list) and 'supervisor' in r['supported_roles']
                           for r in candidate.get('resources', [])))
                if legacy_wiring:
                    legacy_base = copy.deepcopy(effective)
                    legacy_base['supervisor'] = {'mode': 'attached'}
                    legacy_base['roles']['supervisor'] = {'candidates': [], 'fresh_context': False}
                    candidate = merge(legacy_base, existing)
                    schema_check(candidate, 'config/legacy.schema.json')
                else:
                    for resource in candidate.get('resources', []):
                        resource.setdefault('availability', 'unverified')
                    validate(candidate, repo.root, check_brokers=False)
                existing = attached_config(existing)
                existing.pop('configured', None)
                for resource in existing.get('resources', []):
                    resource.pop('availability', None)
                broker = existing.get('verification', {}).get('broker')
                if broker is not None:
                    broker.pop('program', None)
            schema_check(existing, 'config/' + schema + '.schema.json')
            if merge(target, existing) != target:
                raise DeliveryError('Migrationskonflikt: ' + str(path))
    check_local_target(repo)
    atomic_json(repo.migration_pending, {'policy': policy, 'local': local})
    atomic_json(repo.config_path, policy)
    save_local(repo, local)
    atomic_json(repo.migration_complete, {'completed': True})
    repo.migration_pending.unlink()
    return effective


def set_value(config, key, value):
    result = copy.deepcopy(config)
    keys = key.split('.')
    target = result
    for part in keys[:-1]:
        if not isinstance(target, dict) or part not in target:
            raise DeliveryError('Unbekannter Konfigurationspfad')
        target = target[part]
    if not isinstance(target, dict) or keys[-1] not in target or key in ('configured', 'schema_version'):
        raise DeliveryError('Unbekannter oder geschützter Konfigurationspfad')
    target[keys[-1]] = value
    return result


def setup(repo, config, ask=input):
    """Four groups; each complete JSON value editable, final explicit confirmation."""
    draft = copy.deepcopy(config)
    if not draft['configured']:
        draft['verification']['schedule'] = 'optimized'
    groups = [('Ressourcen/Rollen', ['resources', 'roles', 'selection']),
              ('Autonomie/Reviews', ['execution', 'repair', 'premium_implementation', 'review', 'permissions', 'learning', 'language']),
              ('Budgets', ['budget']), ('Projektprüfungen', ['verification'])]
    print('Schema-Version:', draft['schema_version'])
    package = repo.root / 'package.json'
    if package.exists():
        scripts = read_json(package).get('scripts', {})
        print('Prüfvorschläge aus package.json:', ', '.join(k for k in scripts if k in ('test', 'lint', 'typecheck', 'build')))
    print('CI-Dateien prüfen:', ', '.join(str(p.relative_to(repo.root)) for p in (repo.root / '.github/workflows').glob('*')) or '(keine)')
    try:
        for title, keys in groups:
            print('\n' + title)
            for key in keys:
                print(key + ' = ' + json.dumps(draft[key], ensure_ascii=False, indent=2))
                reply = ask('Enter übernimmt; sonst JSON-Ersatz: ').strip()
                if reply:
                    draft[key] = json.loads(reply)
        validate(draft, repo.root)
        print(json.dumps(draft, ensure_ascii=False, indent=2))
        if ask('Alle gezeigten Werte lokal übernehmen? [ja/NEIN] ').strip().lower() != 'ja':
            raise DeliveryError('CONFIG_REQUIRED: Einrichtung nicht bestätigt', 3)
    except (EOFError, KeyboardInterrupt) as exc:
        raise DeliveryError('CONFIG_REQUIRED: Einrichtung abgebrochen', 3) from exc
    draft['configured'] = True
    save_config(repo, draft, approve=True)
    return draft
