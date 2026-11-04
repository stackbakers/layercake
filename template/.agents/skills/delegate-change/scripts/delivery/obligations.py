"""Source-bound requirement references; indexing is not semantic verification."""
import hashlib
import re
from .config import within

CHECKBOX = re.compile(r'^(\s*-\s*)\[[ xX]\](\s+)', re.MULTILINE)
ENTRY = re.compile(r'^(?:\s*-\s*\[ \]\s+.+|### Requirement: .+|#### Scenario: .+)$')


def semantic_text(text):
    return CHECKBOX.sub(r'\1[ ]\2', text)


def build_index(root, task):
    obligations = []
    documents = []
    for index, criterion in enumerate(task['acceptance_criteria'], 1):
        obligations.append({'id':f'criterion-{index}', 'text':criterion, 'source':None})
    for name in task['context_files']:
        if not name.startswith('openspec/changes/') or not name.endswith('.md'):
            continue
        text = within(root, name).read_text()
        normalized = semantic_text(text)
        identity = hashlib.sha256(name.encode()).hexdigest()[:16]
        entries = [line.strip() for line in normalized.splitlines() if ENTRY.match(line)]
        documents.append({'path':name,'sha256':hashlib.sha256(text.encode()).hexdigest(),
                          'semantic_sha256':hashlib.sha256(normalized.encode()).hexdigest(),
                          'content':text,'fallback':not bool(entries)})
        # A document obligation always retains text outside recognized headings.
        obligations.append({'id':f'document-{identity}', 'text':name, 'source':name})
        for ordinal, entry in enumerate(entries, 1):
            obligations.append({'id':f'document-{identity}-{ordinal}', 'text':entry,'source':name})
    return {'obligations':obligations,'documents':documents}


def sources_changed(root, index):
    for document in index['documents']:
        path = within(root, document['path'])
        if not path.is_file():
            return True
        current = hashlib.sha256(semantic_text(path.read_text()).encode()).hexdigest()
        if current != document['semantic_sha256']:
            return True
    return False
