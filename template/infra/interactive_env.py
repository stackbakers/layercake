"""Resolve project-owned interactive Exec rules, without evaluating shell text."""
import json
import re

DEFAULTS = {
    'TZ': {'mode': 'host', 'missing': 'omit', 'empty': 'omit'},
    'TERM': {'mode': 'host', 'missing': 'empty', 'empty': 'empty'},
    'VTE_VERSION': {'mode': 'host', 'missing': 'empty', 'empty': 'empty'},
    'DISPLAY': {'mode': 'host', 'missing': 'empty', 'empty': 'empty'},
    'COLORTERM': {'mode': 'value', 'value': 'truecolor'},
}


def unique_object(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError('Duplicate interactive environment rule/key: ' + name)
        result[name] = value
    return result


def exec_environment(root, host):
    path = root / 'project/interactive-env.json'
    rules = dict(DEFAULTS)
    if path.exists():
        try:
            custom = json.loads(path.read_text(), object_pairs_hook=unique_object)
        except ValueError as exc:
            raise ValueError(str(path) + ': ' + str(exc)) from exc
        if not isinstance(custom, dict):
            raise ValueError(str(path) + ': expected an object of variable rules')
        rules.update(custom)
    # Validate every rule before producing arguments or invoking Docker.
    for name, rule in rules.items():
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name):
            raise ValueError('Invalid interactive environment variable name: ' + name)
        prefix = 'Invalid interactive environment rule for ' + name + ': '
        if not isinstance(rule, dict):
            raise ValueError(prefix + 'expected an object')
        mode = rule.get('mode')
        fields = {'host': {'mode', 'missing', 'empty'},
                  'value': {'mode', 'value'}, 'disabled': {'mode'}}
        if not isinstance(mode, str) or mode not in fields:
            raise ValueError(prefix + 'mode must be host, value or disabled')
        if set(rule) != fields[mode]:
            raise ValueError(prefix + 'expected exactly ' + ', '.join(sorted(fields[mode])))
        if mode == 'host' and any(not isinstance(rule[key], str) or rule[key] not in ('omit', 'empty')
                                  for key in ('missing', 'empty')):
            raise ValueError(prefix + 'missing and empty must be omit or empty')
        if mode == 'value' and (not isinstance(rule['value'], str) or '\0' in rule['value']):
            raise ValueError(prefix + 'value must be a string without NUL')
    arguments = []
    for name, rule in rules.items():
        mode = rule['mode']
        if mode == 'disabled':
            continue
        if mode == 'value':
            value = rule['value']
        else:
            value = host.get(name)
            if value is None or value == '':
                state = 'missing' if value is None else 'empty'
                if rule[state] == 'omit':
                    continue
                value = ''
        arguments.extend(('-e', name + '=' + value))
    return arguments
