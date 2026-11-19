"""Compose a resolved workspace and run the workspace entry points."""

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

import prepare
from workspace_profiles import (
    GitSources, MANIFEST, Origin, Profile, export_tree, git, load_mapping, local_profile,
    local_selection, locked_directory, resolve, root_of, update, verify_team_ancestry,
    write_json,
)


MANAGED = "io.devenv.managed"
BUILD_PROFILE = "devenv-build"
COMPOSE_PROJECT = re.compile(r"[a-z0-9][a-z0-9_-]*")


def compose_json(command, *options):
    result = subprocess.run([*command, "config", "--format", "json", *options],
                            text=True, capture_output=True)
    if result.returncode:
        raise ValueError(result.stderr.strip() or "Compose-Konfiguration fehlgeschlagen")
    return json.loads(result.stdout)


def path_value(path):
    return str(path).replace("$", "$$")


def source_model(item, project):
    path = item.compose
    command = ["docker", "compose", "--project-name", project, "--project-directory",
               str(path.parent), "--profile", "*", "-f", str(path)]
    try:
        model = compose_json(command, "--no-consistency", "--no-env-resolution",
                             "--no-interpolate", "--no-normalize")
    except ValueError as error:
        raise ValueError(f"{item.origin}: {path}: {error}") from None
    model.pop("name", None)
    # Paths from Compose itself already have the right base. A literal dollar
    # in that base must survive additional parses of the generated model.
    if "$" in str(path.parent):
        prefix = str(path.parent) + "/"

        def escape(value):
            if isinstance(value, dict):
                return {key: escape(nested) for key, nested in value.items()}
            if isinstance(value, list):
                return [escape(nested) for nested in value]
            if isinstance(value, str) and value.startswith(prefix):
                return path_value(prefix) + value[len(prefix):]
            return value

        model = escape(model)
    return model


def dotfile_context(stack, contexts):
    manifest, contents = {}, {}
    for target, source in sorted(stack.outputs("dotfiles").items()):
        data = source.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        mode = source.stat().st_mode & 0o777
        key = hashlib.sha256(target.encode()).hexdigest()
        manifest[target] = {"sha256": digest, "mode": mode, "file": key}
        contents[key] = data
    settings = (stack.shell, stack.multiplexer, manifest)
    stamp = hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()
    context = contexts / f"dotfiles-{stamp}"
    if not context.exists():
        contexts.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=contexts) as temporary:
            root = Path(temporary) / "dotfiles"
            root.mkdir()
            files = root / "files"
            files.mkdir()
            for key, data in contents.items():
                (files / key).write_bytes(data)
                (files / key).chmod(0o644)
            write_json(files / "manifest.json", manifest)
            (files / "manifest.json").chmod(0o644)
            shell = json.dumps(stack.shell, ensure_ascii=False).replace("$", "\\$")
            (root / "Dockerfile").write_text(
                "FROM base\nUSER root\n"
                "COPY files/ /usr/local/share/devenv/dotfiles/\n"
                f"ENV SHELL={shell} DEVENV_MULTIPLEXER={stack.multiplexer}\n"
                "USER dev\n")
            root.rename(context)
    return context


def dev_defaults(app):
    return {
        "init": True,
        "working_dir": "/workspace",
        "environment": {"HOME": "/home/dev", "COMPOSE_PROJECT_NAME": "${COMPOSE_PROJECT_NAME}"},
        "env_file": [{"path": path_value(app / "secrets.env"), "required": False, "format": "raw"}],
        "volumes": [
            prepare.bind(app, "/workspace", read_only=False),
            {"type": "volume", "source": "home", "target": "/home/dev"},
            {"type": "tmpfs", "target": "/workspace/.local/desktop", "read_only": True},
            {"type": "tmpfs", "target": "/run/devenv-ssh-x11", "tmpfs": {"mode": 0o1777}},
        ],
        "command": ["sleep", "infinity"],
    }


def stage(context, dockerfile, args, previous=None, options=None):
    build = dict(options or {})
    build.pop("dockerfile_inline", None)
    build.update(context=path_value(context), dockerfile=path_value(dockerfile.relative_to(context)),
                 args={**build.get("args", {}), **args})
    if previous:
        build["additional_contexts"] = {**build.get("additional_contexts", {}),
                                        "base": f"service:{previous}"}
    return build


def effective_mounts(stack, fragments, defaults):
    reserved = {mount["target"] for mount in defaults}
    candidates = {}
    rules = stack.conflicts["mounts"]

    def add(service, mount, item):
        target = mount["target"]
        rule = target if service == "dev" else f"{service}:{target}"
        if service == "dev" and target in reserved:
            raise ValueError(f"{item.origin}: Mountziel gehört zum Workspace: {target}")
        options = candidates.setdefault((service, target, rule), {})
        if item.name in options and options[item.name][1] != mount:
            raise ValueError(f"{item.origin}: Layer {item.name!r} definiert Mountziel {rule} mehrfach")
        options[item.name] = (item.origin, mount)

    for item, fragment in fragments:
        for service, config in fragment.get("services", {}).items():
            for mount in config.pop("volumes", []):
                add(service, mount, item)
        for target, (source, read_only) in item.mounts.items():
            add("dev", prepare.bind(source, target, read_only), item)

    selected = {}
    for (service, target, rule), options in candidates.items():
        mounts = [mount for _, mount in options.values()]
        if all(mount == mounts[0] for mount in mounts):
            chosen = mounts[0]
        elif rules.get(rule) in options:
            chosen = options[rules[rule]][1]
        else:
            names = ", ".join(f"{name}: {origin}" for name, (origin, _) in options.items())
            raise ValueError(f"Konflikt für Mount {rule}: {names}; Layer ausdrücklich wählen")
        selected.setdefault(service, []).append(chosen)
    return selected


def paths_and_metadata(app):
    answers = load_mapping(app / ".copier-answers.yml")
    project, variant = answers.get("project_name"), answers.get("variant", "debian")
    if not isinstance(project, str) or not COMPOSE_PROJECT.fullmatch(project):
        raise ValueError("Ungültiger Projektname in .copier-answers.yml")
    if variant not in ("debian", "alpine"):
        raise ValueError("Ungültige Basisvariante in .copier-answers.yml")
    return project, variant


def compose_model(app, stack, contexts, command, *, team_commit=None):
    project, variant = paths_and_metadata(app)
    checkout = hashlib.sha256(os.fsencode(app)).hexdigest()[:16]
    name = f"{project}-team" if team_commit else f"{project}-{checkout}"
    profile = hashlib.sha256(repr(stack.profiles[-1].identity).encode()).hexdigest()[:16]
    image = f"{name}:{team_commit}" if team_commit else f"{name}-dev:{profile}"
    settings = ({"build": {"args": {"DEV_UID": "1000", "DEV_GID": "1000"}}}
                if team_commit else prepare.host_settings())
    uid_args = settings["build"]["args"]
    defaults = dev_defaults(app)
    root = {"name": name, "services": {"dev": defaults}, "volumes": {"home": {}}}
    fragments = [(item, source_model(item, name) if item.compose else {})
                 for item in stack.contributions.values()]
    mounts = effective_mounts(stack, fragments, defaults["volumes"])
    services = {}
    system = app / ".devenv"
    services["base"] = {"build": stage(system, system / f"Dockerfile.{variant}", uid_args),
                        "profiles": [BUILD_PROFILE]}
    previous = "base"
    for index, (item, source) in enumerate(fragments, 1):
        names = set(source.get("services", {}))
        if any(key == "base" or key.startswith("devenv-layer-") for key in names):
            raise ValueError(f"{item.origin}: Compose-Dienstname ist für Baustufen reserviert")
        development = source.get("services", {}).get("dev", {})
        options = development.pop("build", None)
        if options and not item.dockerfile:
            raise ValueError(f"{item.origin}: Build-Optionen für dev benötigen einen Dockerfile-Beitrag")
        if item.dockerfile:
            next_stage = f"devenv-layer-{index}"
            services[next_stage] = {"build": stage(item.context, item.dockerfile, uid_args, previous, options),
                                    "profiles": [BUILD_PROFILE]}
            previous = next_stage
    dotfiles = dotfile_context(stack, contexts)
    services["dev"] = settings
    settings.update(image=image, build=stage(dotfiles, dotfiles / "Dockerfile", uid_args, previous))
    settings.setdefault("environment", {}).update(SHELL=stack.shell, DEVENV_MULTIPLEXER=stack.multiplexer)
    for service, volumes in mounts.items():
        services.setdefault(service, {}).setdefault("volumes", []).extend(volumes)
    for service in {"dev", *(key for _, model in fragments for key in model.get("services", {}))}:
        services.setdefault(service, {}).setdefault("labels", {})[MANAGED] = "true"

    # Let Compose apply its native merge rules after each fragment's paths were
    # resolved at that fragment's location. Paths in all fragments are absolute.
    with tempfile.TemporaryDirectory(dir=contexts) as temporary:
        args = [*command[:2], "--project-directory", str(app), "--project-name", name, "--profile", "*"]
        for index, model in enumerate([root, *(model for _, model in fragments), {"services": services}]):
            path = Path(temporary) / f"{index}.json"
            write_json(path, model)
            args += ["-f", str(path)]
        result = compose_json(args, "--no-interpolate", "--no-env-resolution")
    # Compose can serialize environment values as either a mapping or a list
    # when variable interpolation is deferred to the actual runtime.
    dev = result["services"]["dev"]
    if isinstance(dev.get("environment"), list):
        dev["environment"] = {key: value if separator else None for key, separator, value in
                              (entry.partition("=") for entry in dev["environment"])}
    # Build-only service dependency contexts are followed by Compose build
    # without enabling their runtime profile.
    return result, name, image


def checkout_selection(app, scope):
    if scope not in ("", "local", "team"):
        raise ValueError(f"Ungültiger SCOPE: {scope!r}; erwartet team oder local")
    selected = local_selection(app) if scope != "team" else None
    if scope == "local" and selected is None:
        raise ValueError("Für SCOPE=local wurde kein lokales Profil ausgewählt")
    return selected


def update_workspace(app, scope="team", layer=None, *, verify=False):
    selected = checkout_selection(app, scope)
    profile = local_profile(selected) if selected else Profile(app, Origin(str(app)))
    # Temp exports keep failed updates and their private contents out of Git
    # and away from the persistent Compose state.
    with tempfile.TemporaryDirectory(prefix="devenv-update-") as temporary:
        root = Path(temporary)
        sources = GitSources(root / "objects", root / "sources")
        if verify:
            return resolve(profile, sources)
        validator = (lambda stack: verify_team_ancestry(stack, app)) if selected else None
        return update(profile, sources, layer, validate=validator)


@contextmanager
def team_export(app, revision="HEAD"):
    commit = git(app, "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}")
    with tempfile.TemporaryDirectory(prefix="devenv-team-") as temporary:
        root = Path(temporary)
        source = root / "project"
        export_tree(app, commit, source)
        profile = Profile(source, Origin(str(app), commit=commit))
        sources = GitSources(root / "objects", root / "sources")
        yield source, root, commit, resolve(profile, sources)


def team_build(app, compose):
    with team_export(app) as (source, root, commit, stack):
        config, _, image = compose_model(source, stack, root / "contexts", compose, team_commit=commit)
        path = root / "compose.json"
        write_json(path, config)
        command = [*compose[:2], "--project-directory", str(source), "-f", str(path)]
        subprocess.run([*command, "build", "dev"], check=True)
        print(f"Teamimage {image} ({commit})")


def output_directory(raw):
    if not raw:
        raise ValueError("Ausgabe mit make release OUT=<Verzeichnis> angeben")
    output = Path(raw).expanduser().absolute()
    if (output.is_symlink() or output.exists() and
            (not output.is_dir() or any(output.iterdir()))):
        raise ValueError(f"Ausgabe muss ein neues oder leeres Verzeichnis sein: {output}")
    if not output.parent.is_dir():
        raise ValueError(f"Ausgabeparent fehlt: {output.parent}")
    return output


def project_release(app, raw_output):
    output = output_directory(raw_output)
    with team_export(app) as (source, _, commit, stack):
        project, _ = paths_and_metadata(source)
        name = f"{project}-{commit}"
        with tempfile.TemporaryDirectory(prefix=".devenv-release-", dir=output.parent) as temporary:
            bundle = Path(temporary)
            archive = bundle / f"{name}.tar.gz"
            # Generate directly from the fixed commit. Git preserves file
            # types, modes and commit timestamps across repeated exports.
            subprocess.run(["git", "-C", str(app), "archive", "--format=tar.gz",
                            "--output", str(archive), commit], check=True)
            manifest = bundle / f"{name}.manifest.json"
            write_json(manifest, {
                "version": 1, "app_commit": commit, "archive": archive.name,
                "profiles": [vars(origin) for origin in stack.profiles],
                "layers": [{"id": item.name, **vars(item.origin)} for item in stack.contributions.values()],
            })
            checksum = bundle / f"{name}.sha256"
            with checksum.open("w") as output_hashes:
                for path in (archive, manifest):
                    with path.open("rb") as stream:
                        digest = hashlib.file_digest(stream, "sha256").hexdigest()
                    output_hashes.write(f"{digest}  {path.name}\n")
            output_directory(raw_output)
            bundle.replace(output)
    print(f"Projektrelease {output} ({commit})")


def remove_inactive(name, services):
    rows = subprocess.check_output(
        ["docker", "ps", "-a", "--filter", f"label=com.docker.compose.project={name}",
         "--filter", f"label={MANAGED}=true", "--format",
         '{{.ID}} {{.Label "com.docker.compose.service"}} {{.Label "com.docker.compose.oneoff"}}'],
        text=True).splitlines()
    obsolete = []
    for row in rows:
        container, service, oneoff = row.split()
        if service not in services and oneoff.lower() != "true":
            obsolete.append(container)
    if obsolete:
        subprocess.run(["docker", "stop", *obsolete], check=True)
        subprocess.run(["docker", "rm", *obsolete], check=True)


def start(compose, name, config):
    legacy = Path(".local/desktop")
    if legacy.is_symlink():
        raise ValueError("Der bisherige X11-Pfad darf kein Symlink sein")
    legacy.mkdir(exist_ok=True)
    active = subprocess.check_output([*compose, "config", "--services"], text=True).splitlines()
    services = [service for service in active if BUILD_PROFILE not in config["services"].get(
        service, {}).get("profiles", [])]
    remove_inactive(name, services)
    subprocess.run([*compose, "up", "-d", "--build", *services], check=True)
    prepare.cleanup_x11(compose)


def run(action, compose):
    if os.getuid() == 0:
        raise ValueError("Bitte als normaler Entwicklungsbenutzer ausführen")
    os.umask(0o077)
    app = root_of(Path.cwd())
    scope = os.environ.get("SCOPE", "")
    if action == "release":
        project_release(app, os.environ.get("OUT", ""))
        return
    if action == "update-team":
        update_workspace(app)
        return
    if action == "verify-team-lock":
        if compose:
            with team_export(app, compose[0]):
                pass
        else:
            update_workspace(app, verify=True)
        return
    if action == "update":
        update_workspace(app, scope or "team", os.environ.get("LAYER") or None)
        return
    if action == "build" and scope == "team":
        team_build(app, compose)
        return

    local = app / ".local"
    local.mkdir(exist_ok=True)
    if local.is_symlink():
        raise ValueError(".local darf kein Symlink sein")
    path = local / "compose.json"
    mux = None
    with locked_directory(local):
        if action in ("shell", "mux", "tmux", "stop", "down", "openspec-init", "openspec-update"):
            if not path.is_file() and action in ("stop", "down"):
                return
            model = json.loads(path.read_text())
            name = model["name"]
            mux = model["services"]["dev"]["environment"]["DEVENV_MULTIPLEXER"]
        else:
            selected = checkout_selection(app, scope)
            profile = local_profile(selected) if selected else Profile(app, Origin(str(app)))
            sources = GitSources(local / "workspace-objects", local / "workspace-sources")
            stack = resolve(profile, sources)
            if selected:
                verify_team_ancestry(stack, app)
            model, name, _ = compose_model(app, stack, local / "workspace-contexts", compose)
            write_json(path, model)

        os.environ["COMPOSE_PROJECT_NAME"] = name
        actions = {
            "build": ["build", "dev"],
            "rebuild": ["build", "--pull", "--no-cache", "dev"],
            "config": ["config", "--quiet"],
            "stop": ["stop"],
            "down": ["down"],
            "openspec-init": ["exec", "-T", "dev", "sh", "-ec",
                              'openspec config set profile custom; '
                              'openspec config set workflows '
                              '\'["propose","explore","apply","verify","sync","archive"]\'; '
                              'openspec init --scope project --no-animation --tools "$OPENSPEC_TOOLS"'],
            "openspec-update": ["exec", "-T", "dev", "openspec", "update"],
        }
        if action == "up":
            start(compose, name, model)
        elif action in actions:
            subprocess.run([*compose, *actions[action]], check=True)
    if action in ("shell", "mux", "tmux"):
        prepare.session(action, compose, mux)
