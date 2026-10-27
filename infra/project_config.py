"""Read the project's JSONC Dev Container configuration without extra dependencies."""
import json
from pathlib import Path
import re
import sys


def jsonc_text(source):
    # Blank comments rather than deleting them: preserve token boundaries and
    # line numbers, and never treat comment markers inside strings as comments.
    chars = list(source.lstrip('\ufeff'))
    index = 0
    in_string = False
    while index < len(chars):
        char = chars[index]
        if in_string:
            if char == '\\':
                index += 2
                continue
            if char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char == '/' and index + 1 < len(chars) and chars[index + 1] in '/*':
            start = index
            block = chars[index + 1] == '*'
            index += 2
            if block:
                while index + 1 < len(chars) and chars[index:index + 2] != ['*', '/']:
                    index += 1
                if index + 1 >= len(chars):
                    raise ValueError('Unterminated JSONC block comment')
                index += 2
            else:
                while index < len(chars) and chars[index] not in '\r\n':
                    index += 1
            for position in range(start, index):
                if chars[position] not in '\r\n':
                    chars[position] = ' '
            continue
        index += 1
    # JSONC also permits trailing commas. Skip escaped string content here too.
    index = 0
    in_string = False
    while index < len(chars):
        char = chars[index]
        if in_string:
            if char == '\\':
                index += 2
                continue
            if char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char == ',':
            following = index + 1
            while following < len(chars) and chars[following].isspace():
                following += 1
            if following < len(chars) and chars[following] in ']}':
                chars[index] = ' '
        index += 1
    return ''.join(chars)


def loads_jsonc(source):
    return json.loads(jsonc_text(source))


def read_devcontainer(root):
    return loads_jsonc((root / '.devcontainer/devcontainer.json').read_text())


def compose_files(root, docker_access=False):
    document = read_devcontainer(root)
    paths = document.get('dockerComposeFile', '../docker-compose.yml')
    if isinstance(paths, str):
        paths = [paths]
    if not isinstance(paths, list) or not paths or not all(isinstance(path, str) and path for path in paths):
        raise ValueError('dockerComposeFile must name one or more local Compose files')
    result = []
    for value in paths:
        if '${' in value:
            raise ValueError('Variables in dockerComposeFile are not supported; use local relative paths')
        path = (root / '.devcontainer' / value).resolve()
        # This override grants access to the host daemon. Ordinary Make targets
        # use the base container even though VS Code explicitly selects it.
        if path == (root / 'docker-compose.dev.yml').resolve() and not docker_access:
            continue
        if not path.is_file():
            raise ValueError('Compose file not found: ' + str(path))
        result.append(str(path))
    if not result:
        raise ValueError('No Compose files selected; Docker access requires DOCKER_ACCESS=1')
    return result


def initialize_service(root, name):
    """Rename the conventional template; custom Compose service names stay stable."""
    document = read_devcontainer(root)
    files = compose_files(root)
    if files != [str((root / 'docker-compose.yml').resolve())]:
        return
    old = document['service']
    path = root / 'docker-compose.yml'
    source = path.read_text()
    pattern = re.compile(r'^(  )' + re.escape(old) + r':(?=\s|$)', re.MULTILINE)
    if not pattern.search(source):
        return  # Custom YAML layout: service names need not match project names.
    path.write_text(pattern.sub(lambda match: match[1] + name + ':', source))
    path = root / '.devcontainer/devcontainer.json'
    source = path.read_text()
    # Comment stripping preserves offsets. Replace string tokens only, retaining
    # comments, whitespace, escaping and the rest of the JSONC document.
    offset = len(source) - len(source.lstrip('\ufeff'))
    tokens = re.finditer(r'"(?:[^"\\]|\\.)*"', jsonc_text(source))
    spans = [(token.start() + offset, token.end() + offset) for token in tokens
             if json.loads(token.group()) == old]
    for start, end in reversed(spans):
        source = source[:start] + json.dumps(name) + source[end:]
    path.write_text(source)


if __name__ == '__main__':
    try:
        root = Path.cwd()
        document = read_devcontainer(root)
        if not isinstance(document.get('service'), str) or not document['service']:
            raise ValueError('Service in .devcontainer/devcontainer.json nicht gefunden.')
        compose_files(root)
        if len(sys.argv) == 3 and sys.argv[1] == 'init':
            initialize_service(root, sys.argv[2])
        elif sys.argv[1:] != ['check']:
            raise ValueError('Usage: project_config.py check | init NAME')
    except (ValueError, OSError, KeyError, TypeError) as exc:
        sys.exit(str(exc))
