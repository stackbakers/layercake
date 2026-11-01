"""External harness argv, capability probes and conservative event normalization."""
import json
from .recovery import provider_failure
import os
from pathlib import Path
import shutil
import tempfile
from .config import DeliveryError, SKILL, atomic_json, read_json
from .process import SANDBOX_HOME, execute

HARNESS_BINARIES = {'codex': 'codex', 'claude-code': 'claude', 'deepseek-harness': 'dsh'}


def environment():
    # Do not pass socket endpoints, arbitrary startup hooks or agent configuration.
    names = ('PATH', 'LANG', 'LC_ALL', 'HOME', 'SSL_CERT_FILE', 'SSL_CERT_DIR',
             'HTTPS_PROXY', 'HTTP_PROXY', 'NO_PROXY', 'CODEX_API_KEY', 'OPENAI_API_KEY',
             'ANTHROPIC_API_KEY', 'CLAUDE_CODE_OAUTH_TOKEN', 'DEEPSEEK_API_KEY')
    env = {k: os.environ[k] for k in names if k in os.environ}
    env.update(DISABLE_AUTOUPDATER='1', CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1',
               AGENT_DELIVERY_WORKER='1', GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null')
    return env


def probe(harness):
    name = HARNESS_BINARIES[harness]
    binary = shutil.which(name)
    result = {'installed': bool(binary), 'version': None,
              'auth': 'unknown', 'capabilities': [], 'diagnostics': []}
    if not binary:
        return result
    out = execute([binary, '--version'], '/', timeout=15, env=environment())
    if out['exit_code'] or not out['stdout'].strip():
        result['diagnostics'].append('version-probe-failed')
        return result
    version = out['stdout'].strip()
    result['version'] = version
    args = ['exec', '--help'] if harness == 'codex' else ['--profile', 'headless', '--help'] if harness == 'deepseek-harness' else ['--help']
    with tempfile.TemporaryDirectory(prefix='delivery-probe-') as tmp:
        env = environment()
        env['DSH_HOME'] = tmp
        help_result = execute([binary, *args], '/', timeout=20, env=env)
    expected = {'codex': ['--json', '--output-schema', '--sandbox'],
                'claude-code': ['--json-schema', '--permission-mode', '--tools'],
                'deepseek-harness': ['--json', '--session-id']}[harness]
    if help_result['exit_code'] or not all(x in help_result['stdout'] for x in expected):
        result['diagnostics'].append('missing-headless-flags')
        return result
    result['capabilities'] = ['headless', 'structured-output', 'resume', 'external-sandbox']
    if harness == 'deepseek-harness':
        result['auth'] = 'present' if os.environ.get('DEEPSEEK_API_KEY') else 'missing'
    else:
        auth_args = ['login', 'status'] if harness == 'codex' else ['auth', 'status', '--json']
        auth = execute([binary, *auth_args], '/', timeout=15, env=environment())
        result['auth'] = 'present' if auth['exit_code'] == 0 else 'missing'
    # present means a local credential, not a live provider acceptance.
    return result


def prepare_home(home):
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    for dirname, filenames in (('.codex', ['auth.json']), ('.claude', ['.credentials.json'])):
        target = home / dirname
        target.mkdir(exist_ok=True, mode=0o700)
        source_root = Path(os.environ.get('CODEX_HOME', str(Path.home() / dirname))) if dirname == '.codex' else Path(os.environ.get('CLAUDE_CONFIG_DIR', str(Path.home() / dirname)))
        for name in filenames:
            source = source_root / name
            if source.is_file() and not (target / name).exists():
                shutil.copyfile(source, target / name)
                (target / name).chmod(0o600)


def codex_schema(schema):
    """Translate optional object fields to Codex's required nullable wire form."""
    if isinstance(schema, list):
        return [codex_schema(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    # Keep action-dependent validation local; the wire uses the previously
    # established object/nullable subset rather than conditional keywords.
    local_only={'allOf','if','then','else','not','uniqueItems'}
    result = {key: codex_schema(value) for key, value in schema.items() if key not in local_only}
    if 'const' in result:
        constant=result.pop('const')
        result['enum']=[constant]
        result.setdefault('type','boolean' if isinstance(constant,bool) else 'integer' if isinstance(constant,int) else 'string')
    if schema.get('type') == 'object':
        required = set(schema.get('required', []))
        result['properties'] = {
            key: value if key in required else {'anyOf': [value, {'type': 'null'}]}
            for key, value in result.get('properties', {}).items()
        }
        result['required'] = list(result['properties'])
        result['additionalProperties'] = False
    return result


def normalize_codex_optional(value, schema):
    """Remove only nullable placeholders for originally optional fields."""
    if isinstance(value, dict):
        properties = schema.get('properties', {})
        required = set(schema.get('required', []))
        return {key: normalize_codex_optional(item, properties.get(key, {}))
                for key, item in value.items()
                if not (key in properties and key not in required and item is None)}
    if isinstance(value, list):
        return [normalize_codex_optional(item, schema.get('items', {})) for item in value]
    return value


def argv(resource, role, home, session=None, schema=None, direct=False):
    harness = resource['harness']
    effective_home = str(home) if direct else SANDBOX_HOME
    binary = shutil.which(HARNESS_BINARIES[harness])
    if not binary:
        raise DeliveryError('RESOURCE_UNAVAILABLE: Harness fehlt', 4)
    model = resource['model_id']
    if not model or resource['availability'] != 'ready':
        raise DeliveryError('RESOURCE_UNAVAILABLE: konkrete Modell-ID/Bestätigung fehlt', 4)
    write = role == 'implementer'
    schema = schema or read_json(SKILL / 'contracts/report.schema.json')
    if harness == 'codex':
        atomic_json(home / 'report.schema.json', codex_schema(schema))
        command = [binary, 'exec', '--json', '--ignore-user-config', '--skip-git-repo-check',
                   '-c', 'approval_policy="never"', '-c', 'features.multi_agent=false',
                   '--model', model,
                   '--output-schema', effective_home + '/report.schema.json']
        command += ['--dangerously-bypass-approvals-and-sandbox'] if direct else ['--sandbox', 'workspace-write' if write else 'read-only']
        if resource['reasoning']:
            command += ['-c', 'model_reasoning_effort=' + json.dumps(resource['reasoning'])]
        if session:
            command += ['resume', session]
        return command + ['-']
    if harness == 'claude-code':
        command = [binary, '-p', '--output-format', 'json', '--model', model,
                   '--json-schema', json.dumps(schema), '--permission-mode', 'bypassPermissions' if direct else 'dontAsk',
                   '--permission-prompts', 'none', '--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}',
                   '--setting-sources', '', '--tools', 'Read,Glob,Grep,Bash,Edit,Write' if write else 'Read,Glob,Grep,Bash',
                   '--allowedTools', 'Read,Glob,Grep,Bash,Edit,Write' if write else 'Read,Glob,Grep,Bash',
                   '--disallowedTools', 'Agent,Task', '--settings', '{"disableAllHooks":true}']
        if resource['reasoning']:
            command += ['--effort', resource['reasoning']]
        if session:
            command += ['--resume', session]
        return command
    patches = [{'id': 'agent-default-model', 'config': {'provider': 'deepseek-official', 'model': model}}]
    if resource['reasoning']:
        patches.append({'id': 'llm-deepseek', 'config': {'reasoningEffort': resource['reasoning']}})
    # Disable unbudgeted child agents, auxiliary LLM calls and mutation of profiles.
    for plugin in ('tool-subagent', 'tool-subagent-fork', 'tool-subagent-control', 'tool-subagent-list-agents',
                   'session-title-llm', 'plugin-manager', 'config-editor', 'settings'):
        patches.append({'id': plugin, 'disabled': True})
    atomic_json(home / 'delivery.patch.json', patches)  # JSON is valid YAML; no executable tags.
    command = [binary, '--profile', 'headless', '--patch', effective_home + '/delivery.patch.json', '--json']
    if session:
        command += ['--session-id', session]
    return command + ['-']


def parse(harness, output):
    outcome = {'report': None, 'session_id': None, 'usage': {'input_tokens': None, 'output_tokens': None,
               'cached_input_tokens': None, 'cost': None, 'currency': None, 'source': 'unknown'}, 'native_error': False}
    final = None
    completed = False
    try:
        events = [json.loads(output)]
    except ValueError:
        events = []
        for line in output.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            events.append(event)
    for event in events:
        if not isinstance(event, dict):
            continue
        kind = event.get('type')
        if harness == 'codex':
            if kind == 'thread.started':
                outcome['session_id'] = event.get('thread_id')
            elif kind == 'turn.completed':
                completed = True
                native = event.get('usage', {})
                for key in ('input_tokens', 'output_tokens', 'cached_input_tokens'):
                    outcome['usage'][key] = native.get(key)
                outcome['usage']['source'] = 'harness'
            elif kind == 'item.completed' and event.get('item', {}).get('type') == 'agent_message':
                final = event['item'].get('text')
            elif kind in ('turn.failed', 'error'):
                outcome['native_error'] = True
                outcome['failure_kind'] = provider_failure(event)
        elif harness == 'claude-code' and kind == 'result':
            completed = not event.get('is_error', False) and event.get('subtype') == 'success'
            outcome['native_error'] = not completed
            outcome['session_id'] = event.get('session_id')
            final = event.get('structured_output', event.get('result'))
            native = event.get('usage', {})
            outcome['usage'].update(input_tokens=native.get('input_tokens'), output_tokens=native.get('output_tokens'),
                                    cached_input_tokens=native.get('cache_read_input_tokens'), cost=event.get('total_cost_usd'),
                                    currency='USD', source='harness')
        elif harness == 'deepseek-harness':
            if kind == 'session':
                outcome['session_id'] = event.get('sessionId')
            elif kind == 'final':
                final, completed = event.get('text'), True
            # Step usage is intentionally not claimed to be a complete run cost.
    if completed and final is not None and not outcome['native_error']:
        try:
            outcome['report'] = json.loads(final) if isinstance(final, str) else final
        except ValueError:
            pass
    for key, value in outcome['usage'].items():
        if key in ('input_tokens', 'output_tokens', 'cached_input_tokens', 'cost') and (isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0):
            outcome['usage'][key] = None
    return outcome
