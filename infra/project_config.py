"""Read the project's JSONC Dev Container configuration without extra dependencies."""
import json


def loads_jsonc(source):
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
    return json.loads(''.join(chars))


def read_devcontainer(root):
    return loads_jsonc((root / '.devcontainer/devcontainer.json').read_text())


def compose_files(root):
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
        if not path.is_file():
            raise ValueError('Compose file not found: ' + str(path))
        result.append(str(path))
    return result
