"""Project-owned runtime contract; editor metadata is never a source."""
import json
import os
from pathlib import Path


def read_devcontainer(root):
    # Compatibility name used by the retained Engine workflow; no editor read.
    doc=json.loads((Path(root)/'.devenv.json').read_text())
    if doc.get('interface')!=1 or not doc.get('service') or doc.get('mode') not in ('compose','sandbox'):
        raise ValueError('Unsupported .devenv.json interface/service/mode')
    return doc


def compose_files(root):
    doc=read_devcontainer(root)
    selected=os.environ.get('COMPOSE_FILE')
    files=selected.split(os.pathsep) if selected else list(doc['compose_files'])
    if not selected and (Path(root)/'compose.override.yaml').is_file():files.append('compose.override.yaml')
    result=[]
    for filename in files:
        path=(Path(root)/filename).resolve()
        if not path.is_file():raise ValueError('Compose file missing: '+str(path))
        result.append(str(path))
    return result


def initialize_service(root,name):
    read_devcontainer(root) # Service names are project-owned and stable.


def compose_environment(root, environment):
    """Scope project state independently of an enclosing Compose development shell."""
    import re
    result=dict(environment)
    for key in ('COMPOSE_PROJECT_NAME','COMPOSE_PROFILES','DOCKER_DEFAULT_PLATFORM'):
        result.pop(key,None)
    doc=read_devcontainer(root)
    name=doc.get('project_name')
    local=Path(root)/'.env'
    if local.is_file():
        matches=[line.split('=',1)[1].strip() for line in local.read_text().splitlines() if line.startswith('COMPOSE_PROJECT_NAME=')]
        if len(matches)>1:raise ValueError('Duplicate COMPOSE_PROJECT_NAME in local .env')
        if matches:name=matches[0].strip("\"'")
    if name is not None:
        if not re.fullmatch(r'[a-z0-9][a-z0-9_-]*',name):
            raise ValueError('Local COMPOSE_PROJECT_NAME must be an explicit valid project name')
        result['COMPOSE_PROJECT_NAME']=name
    profiles=doc.get('profiles',[])
    if not isinstance(profiles,list) or not all(isinstance(p,str) and re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_.-]*',p) for p in profiles):
        raise ValueError('Project profiles must be an explicit list')
    if profiles:result['COMPOSE_PROFILES']=','.join(profiles)
    return result
