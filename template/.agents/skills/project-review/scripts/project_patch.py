"""Attribute changed project lines without shifting their endpoint coordinates."""

from difflib import SequenceMatcher
import json


def lines(entry):
    if entry is None:
        return []
    if entry.mode == '160000':
        return None
    if b'\0' in entry.data:
        return None
    try:
        # Git counts LF only. Retain the ending in comparisons to distinguish
        # a change confined to the final newline.
        text = entry.data.decode('utf-8')
    except UnicodeDecodeError:
        return None
    pieces = text.split('\n')
    return [part + '\n' for part in pieces[:-1]] + (pieces[-1:] if pieces[-1] else [])


def compare(before, after):
    return SequenceMatcher(None, before, after, autojunk=False)


def line_origin(baseline, project):
    custom = set()
    omitted = set()
    removed = set()
    inherited = {}
    for tag, i, j, k, end in compare(baseline, project).get_opcodes():
        if tag == 'equal':
            inherited.update(zip(range(k, end), range(i, j)))
        else:
            custom.update(range(k, end))
            omitted.update(range(i, j))
            if tag == 'delete':
                removed.update(range(i, j))
    return custom, omitted, removed, inherited


def spans(values):
    ordered = iter(sorted(values))
    first = last = next(ordered, None)
    if first is None:
        return
    for value in ordered:
        if value != last + 1:
            yield [first + 1, last + 1]
            first = value
        last = value
    yield [first + 1, last + 1]


def changed_metadata(before, after, base_old, base_new, raw):
    def identity(entry):
        if not entry:
            return None
        return entry.fingerprint if raw else entry.mode

    current = [identity(item) for item in (before, after)]
    generated = [identity(item) for item in (base_old, base_new)]
    if current[0] == current[1]:
        return False
    if current == generated:
        return False
    if generated[0] != generated[1] and any(
            actual is not None and actual != expected for actual, expected in zip(current, generated)) and all(generated):
        raise ValueError('Inherited metadata and a project customization both changed; attribution is ambiguous.')
    return True


def text_changes(before, after, base_old, base_new, *, bounded):
    difference = compare(before, after)
    if not bounded:
        # Default reviews compare the effective generation directly with the
        # working tree, so every changed line in this diff is attributed.
        return difference, set(range(len(before))), set(range(len(after)))
    old_custom, old_omitted, old_removed, old_inherited = line_origin(base_old, before)
    new_custom, new_omitted, _, new_inherited = line_origin(base_new, after)
    if before == base_old and after == base_new:
        return difference, set(), set()
    old_to_new = {}
    new_to_old = {}
    for tag, i, j, k, end in compare(base_old, base_new).get_opcodes():
        if tag == 'equal' or (tag == 'replace' and j - i == end - k == 1):
            old_to_new.update(zip(range(i, j), range(k, end)))
            new_to_old.update(zip(range(k, end), range(i, j)))
        elif tag == 'replace' and (old_omitted.intersection(range(i, j)) or new_omitted.intersection(range(k, end))):
            raise ValueError('A removed project default overlaps a rewritten inherited range with no verified line mapping.')
    # Match omitted inherited lines across the two renders. A prior override
    # has its location on the old project side. Restoring a deleted line has
    # a location only on the new project side.
    old_custom.update(i for i, original in old_inherited.items() if old_to_new.get(original) in new_omitted)
    new_custom.update(i for i, original in new_inherited.items() if new_to_old.get(original) in old_removed)
    return difference, old_custom, new_custom


def text_hunks(name, older, newer, difference, old_scope, new_scope):
    old_lines = set()
    new_lines = set()
    out = []
    for group in difference.get_grouped_opcodes(n=3):
        left = set()
        right = set()
        rows = []
        for tag, i, j, k, end in group:
            if tag == 'equal':
                rows.extend(f'  {a+1}:{b+1} {older[a]}' for a, b in zip(range(i, j), range(k, end)))
                continue
            for a in range(i, j):
                if a in old_scope:
                    left.add(a)
                    rows.append(f'- {a+1} {older[a]}')
            for b in range(k, end):
                if b in new_scope:
                    right.add(b)
                    rows.append(f'+ {b+1} {newer[b]}')
        if not left and not right:
            continue
        out.append(f'@@ {json.dumps(name)} old {group[0][1]+1}..{group[-1][2]} '
                   f'new {group[0][3]+1}..{group[-1][4]} @@\n')
        out.extend(row if row.endswith('\n') else row + '\n  \\ No newline at end of file\n' for row in rows)
        old_lines.update(left)
        new_lines.update(right)
    return list(spans(old_lines)), list(spans(new_lines)), ''.join(out)


def scoped_patch(project, before, after, base_old, base_new, gaps, *, bounded):
    scope = []
    patch = []
    for name in sorted(before.keys() | after.keys()):
        if name in gaps or before.get(name) == after.get(name):
            continue
        old = project.materialize(before.get(name))
        new = project.materialize(after.get(name))
        if old == new:
            continue
        generated_old, generated_new = base_old.get(name), base_new.get(name)
        operation = 'modify' if old and new else 'add' if new else 'delete'
        older, newer, old_default, new_default = map(lines, (old, new, generated_old, generated_new))
        binary = any(part is None for part in (older, newer, old_default, new_default))
        try:
            metadata = changed_metadata(old, new, generated_old, generated_new, binary) if bounded else (
                binary or (old.mode if old else None) != (new.mode if new else None))
        except ValueError as error:
            gaps[name] = str(error)
            continue
        left, right, hunks = [], [], ''
        if not binary:
            try:
                difference, old_scope, new_scope = text_changes(older, newer, old_default, new_default, bounded=bounded)
            except ValueError as error:
                gaps[name] = str(error)
                continue
            left, right, hunks = text_hunks(name, older, newer, difference, old_scope, new_scope)
        if not (left or right or metadata):
            continue
        scope.append(dict(path=name, operation=operation, old=left, new=right, metadata=metadata))
        patch.append(f'{operation} {json.dumps(name)}\n')
        if metadata:
            description = '..'.join('absent' if entry is None else ' '.join(entry.fingerprint if binary else (entry.mode,))
                                    for entry in (old, new))
            patch.append(f'  file metadata: {description}\n')
        patch.append(hunks)
        patch.append('\n')
    return scope, ''.join(patch)
