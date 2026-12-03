"""Attribute changed project lines without shifting their endpoint coordinates."""

from collections import defaultdict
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
    edits = []
    for tag, i, j, k, end in compare(baseline, project).get_opcodes():
        if tag == 'equal':
            inherited.update(zip(range(k, end), range(i, j)))
        else:
            edits.append((i, j, k, end))
            custom.update(range(k, end))
            omitted.update(range(i, j))
            if tag == 'delete':
                removed.update(range(i, j))
    return custom, omitted, removed, inherited, edits


def moved_lines(before, after, baseline_diff):
    """Find exact inherited moves among ranges outside the baseline alignment."""
    old_ranges = [(i, j) for tag, i, j, _, _ in baseline_diff if tag != 'equal' and i != j]
    new_ranges = [(i, j) for tag, _, _, i, j in baseline_diff if tag != 'equal' and i != j]
    destinations = defaultdict(set)
    sources = defaultdict(set)
    for i, j in old_ranges:
        for k, end in new_ranges:
            for block in compare(before[i:j], after[k:end]).get_matching_blocks():
                for offset in range(block.size):
                    old, new = i + block.a + offset, k + block.b + offset
                    destinations[old].add(new)
                    sources[new].add(old)
    return {old: new for old, matches in destinations.items() if len(matches) == 1
            for new in matches if len(sources[new]) == 1}


def moved_edits(old_edits, new_edits, moves):
    """Pair project edit ranges anchored to the same inherited move."""
    new_by_range = {(i, j): (k, end) for i, j, k, end in new_edits}
    for i, j, k, end in old_edits:
        if i != j:
            start = moves.get(i)
            if start is None or any(moves.get(line) != start + line - i for line in range(i, j)):
                continue
            destination = (start, start + j - i)
        else:
            anchors = {moves[line] + offset for line, offset in ((i - 1, 1), (i, 0)) if line in moves}
            if len(anchors) != 1:
                continue
            start = anchors.pop()
            destination = (start, start)
        match = new_by_range.get(destination)
        if match:
            yield (i, j, k, end), (*destination, *match)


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
    if before == base_old and after == base_new:
        return difference, set(), set()
    old_custom, old_omitted, old_removed, old_inherited, old_edits = line_origin(base_old, before)
    new_custom, new_omitted, _, new_inherited, new_edits = line_origin(base_new, after)
    baseline_diff = compare(base_old, base_new).get_opcodes()
    moves = moved_lines(base_old, base_new, baseline_diff)
    for (i, j, k, end), (a, b, c, d) in moved_edits(old_edits, new_edits, moves):
        older, newer = before[k:end], after[c:d]
        # Adjacent project edits can share a single replacement range. Keep
        # its changed lines even if a neighboring override moved unchanged.
        for block in compare(older, newer).get_matching_blocks():
            old_custom.difference_update(range(k + block.a, k + block.a + block.size))
            new_custom.difference_update(range(c + block.b, c + block.b + block.size))
        if older == newer:
            old_omitted.difference_update(range(i, j))
            old_removed.difference_update(range(i, j))
            new_omitted.difference_update(range(a, b))
    old_to_new = {}
    new_to_old = {}
    for tag, i, j, k, end in baseline_diff:
        if tag == 'equal' or (tag == 'replace' and j - i == end - k == 1):
            old_to_new.update(zip(range(i, j), range(k, end)))
            new_to_old.update(zip(range(k, end), range(i, j)))
        elif tag == 'replace' and (old_omitted.intersection(range(i, j)).difference(moves)
                                   or new_omitted.intersection(range(k, end)).difference(moves.values())):
            raise ValueError('A removed project default overlaps a rewritten inherited range with no verified line mapping.')
    old_to_new.update(moves)
    new_to_old.update((new, old) for old, new in moves.items())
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


def has_text(value):
    return any(character.isalnum() for character in value)


def text_move_similarity(older, newer):
    """Distinguish a likely move from one that needs project-side evidence."""
    comparison = compare(older, newer)
    shared = [older[block.a + offset] for block in comparison.get_matching_blocks()
              for offset in range(block.size)]
    if any(has_text(line) for line in shared):
        matched = sum(len(line.encode()) for line in shared)
        total = sum(len(line.encode()) for line in older + newer)
        return 'strong' if comparison.ratio() >= 0.6 or 2 * matched / total >= 0.6 else 'weak'
    if len(older) == len(newer) == 1:
        # A one-line setting can change its value without retaining a full line.
        comparison = compare(older[0], newer[0])
        if comparison.ratio() >= 0.6 and any(has_text(older[0][block.a:block.a + block.size])
                                              for block in comparison.get_matching_blocks()):
            return 'weak'
    return None


def template_move_candidates(base_old, base_new):
    """Find exact moves first, then plausible text moves."""
    old_names = base_old.keys() - base_new.keys()
    new_names = base_new.keys() - base_old.keys()
    removed = defaultdict(list)
    added = defaultdict(list)
    for path in sorted(old_names):
        removed[base_old[path]].append(path)
    for path in sorted(new_names):
        added[base_new[path]].append(path)
    sources = defaultdict(set)
    destinations = defaultdict(set)
    for entry in removed.keys() & added.keys():
        for old_name in removed[entry]:
            destinations[old_name].update(added[entry])
        for new_name in added[entry]:
            sources[new_name].update(removed[entry])
    old_lines = {name: lines(base_old[name]) for name in old_names - destinations.keys()
                 if base_old[name].mode.startswith('100')}
    new_lines = {name: lines(base_new[name]) for name in new_names - sources.keys()
                 if base_new[name].mode.startswith('100')}
    strong = set()
    weak = set()
    for old_name, older in old_lines.items():
        if not older:
            continue
        for new_name, newer in new_lines.items():
            if not newer:
                continue
            similarity = text_move_similarity(older, newer)
            if similarity == 'strong':
                strong.add((old_name, new_name))
            elif similarity == 'weak':
                weak.add((old_name, new_name))
    strong_sources = {old_name for old_name, _ in strong}
    strong_destinations = {new_name for _, new_name in strong}
    weak = {(old_name, new_name) for old_name, new_name in weak
            if old_name not in strong_sources and new_name not in strong_destinations}
    for old_name, new_name in strong | weak:
        destinations[old_name].add(new_name)
        sources[new_name].add(old_name)
    return destinations, sources, weak


def carries_override(old, new, base_old, base_new):
    """Corroborate a weak move with a retained edit at aligned defaults."""
    older, newer, old_default, new_default = map(lines, (old, new, base_old, base_new))
    if any(part is None for part in (older, newer, old_default, new_default)):
        return False
    aligned = {}
    for tag, i, j, k, end in compare(old_default, new_default).get_opcodes():
        if tag == 'equal' or (tag == 'replace' and len(old_default) == len(new_default) == 1):
            aligned.update(zip(range(i, j), range(k, end)))
    *_, old_edits = line_origin(old_default, older)
    *_, new_edits = line_origin(new_default, newer)
    for (_, _, k, end), (_, _, c, d) in moved_edits(old_edits, new_edits, aligned):
        if set(line for line in older[k:end] if has_text(line)).intersection(newer[c:d]):
            return True
    return False


def template_moves(project, before, after, base_old, base_new, gaps):
    """Pair unambiguous moves in the renders that the project followed."""
    destinations, sources, weak = template_move_candidates(base_old, base_new)
    additions = after.keys() - before.keys()
    moves = {}
    for old_name in sorted(destinations.keys() & (before.keys() - after.keys())):
        candidates = destinations[old_name]
        present = candidates & additions
        if not present:
            continue
        old = project.materialize(before[old_name])
        if len(candidates) == 1:
            new_name = next(iter(present))
            if len(sources[new_name]) == 1:
                new = project.materialize(after[new_name])
                if (old_name, new_name) not in weak or carries_override(old, new, base_old[old_name], base_new[new_name]):
                    moves[new_name] = old_name
                    if old_name in gaps or new_name in gaps:
                        reason = gaps.get(old_name) or gaps[new_name]
                        gaps.setdefault(old_name, reason)
                        gaps.setdefault(new_name, reason)
                    continue
                if old == base_old[old_name] or new == base_new[new_name]:
                    continue
        reason = 'The rendered and project contents cannot establish an unambiguous template move.'
        if old != base_old[old_name]:
            gaps.setdefault(old_name, reason)
        for new_name in sorted(present):
            if project.materialize(after[new_name]) != base_new[new_name]:
                gaps.setdefault(new_name, reason)
    return moves


def scoped_patch(project, before, after, base_old, base_new, gaps, *, bounded):
    scope = []
    patch = []
    moves = template_moves(project, before, after, base_old, base_new, gaps) if bounded else {}
    for name in sorted((before.keys() | after.keys()).difference(moves.values())):
        if name in gaps or before.get(name) == after.get(name):
            continue
        old_name = moves.get(name, name)
        old = project.materialize(before.get(old_name))
        new = project.materialize(after.get(name))
        if old == new:
            continue
        generated_old, generated_new = base_old.get(old_name), base_new.get(name)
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
        heading = f'{operation} {json.dumps(name)}'
        if old_name != name:
            heading += f' (old path {json.dumps(old_name)})'
            if left:
                scope.append(dict(path=old_name, operation=operation, old=left, new=[], metadata=False))
            left = []
        if left or right or metadata:
            scope.append(dict(path=name, operation=operation, old=left, new=right, metadata=metadata))
        patch.append(heading + '\n')
        if metadata:
            description = '..'.join('absent' if entry is None else ' '.join(entry.fingerprint if binary else (entry.mode,))
                                    for entry in (old, new))
            patch.append(f'  file metadata: {description}\n')
        patch.append(hunks)
        patch.append('\n')
    return sorted(scope, key=lambda item: item['path']), ''.join(patch)
