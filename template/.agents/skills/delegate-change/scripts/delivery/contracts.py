"""Version negotiation without changing persisted authorization or accounting."""
import copy
from .config import DeliveryError, schema_check, attached_config

STATE_VERSION = 2
CONTEXT_VERSION = 2
DECISION_VERSION = 2


def version(value, key, supported):
    if not isinstance(value, dict):
        raise DeliveryError('CONTRACT_INVALID: expected object')
    actual = value.get(key, 1)
    if type(actual) is not int or actual not in supported:
        raise DeliveryError('CONTRACT_VERSION_UNSUPPORTED: migration required', 4)
    return actual


def normalize_state(value):
    version(value, 'state_version', (1, STATE_VERSION))
    result = copy.deepcopy(value)
    result['state_version'] = STATE_VERSION
    if 'supervisor' in result.get('config', {}):
        result['config'] = attached_config(result['config'])
        result.get('prompts', {}).pop('supervisor', None)
    return result


def normalize_decision(value):
    actual = version(value, 'schema_version', (1, DECISION_VERSION))
    result = copy.deepcopy(value)
    if actual == 1:
        result.pop('schema_version', None)
        schema_check(result, 'contracts/decision.schema.json')
    else:
        schema_check(result, 'contracts/decision-v2.schema.json')
    return result


def validate_context(value):
    version(value, 'schema_version', (CONTEXT_VERSION,))
    schema_check(value, 'contracts/context-v2.schema.json')


def expand_decision(value, state):
    """Expand compact data without mutating the run before semantic validation."""
    normalized = normalize_decision(value)
    if normalized.get('schema_version') != DECISION_VERSION:
        return normalized, None
    normalized.pop('schema_version')
    if normalized['action'] != 'plan':
        return normalized, None
    original = state['task']
    index = state.get('obligation_index', {}).get('obligations', [])
    obligations = {entry['id']: entry for entry in index}
    completed = set(state.get('completed_obligations', []))
    ledger = {}
    packages = []
    seen = set(state['completed_tasks'])
    for package in normalized['packages']:
        pid = package['package_id']
        refs = package['obligation_ids']
        if pid in seen or not set(package['dependencies']).issubset(seen):
            raise DeliveryError('PLAN_INVALID: duplicate package or unordered dependency')
        if not set(refs).issubset(obligations):
            raise DeliveryError('PLAN_INVALID: unknown obligation reference')
        checks = package.get('check_ids', original['check_ids'])
        if not set(original['check_ids']).issubset(checks):
            raise DeliveryError('PLAN_INVALID: required checks removed')
        task = copy.deepcopy(original)
        task.update(task_id=pid, goal=package['goal'], dependencies=package['dependencies'],
                    write_scope=package['write_scope'], check_ids=checks,
                    base_snapshot=state['snapshot'], run_id=state['run_id'],
                    max_minutes=min(original['max_minutes'], state['config']['budget']['max_call_minutes']))
        # Original text remains reviewable; supplemental conditions add obligations.
        criteria = [obligations[ref]['text'] for ref in refs]
        task['acceptance_criteria'] = list(dict.fromkeys(criteria + package['success_conditions']))
        ledger[pid] = list(refs)
        packages.append(task)
        seen.add(pid)
    coverage = completed | {ref for refs in ledger.values() for ref in refs}
    if not set(obligations).issubset(coverage):
        raise DeliveryError('PLAN_INVALID: original obligations omitted')
    normalized['packages'] = packages
    return normalized, ledger
