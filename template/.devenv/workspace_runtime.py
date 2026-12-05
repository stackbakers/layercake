"""Compose a resolved workspace and run the workspace entry points."""

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import yaml

import prepare
from workspace_profiles import (
    GitSources, MANIFEST, Origin, Profile, UniqueFields, export_tree, git, git_environment, load_mapping, local_profile,
    local_selection, locked_directory, resolve, root_of, update, verify_team_ancestry,
    write_json,
)


MANAGED = "io.devenv.managed"
BUILD_PROFILE = "devenv-build"
OBJECTS = "workspace-objects"
EXPORTS = "workspace-sources"
CONTEXTS = "workspace-contexts"
COMPOSE_PROJECT = re.compile(r"[a-z0-9][a-z0-9_-]*")
FRAGMENT_OPTIONS = ("--no-consistency", "--no-env-resolution", "--no-normalize")
COMPOSE_RESOURCES = ("networks", "configs", "secrets", "volumes")
STARTUP_FIELDS = ("command", "entrypoint")


class ComposeFields(UniqueFields):
    pass


def override_value(loader, node):
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node, deep=True)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node, deep=True)
    return loader.construct_scalar(node)


ComposeFields.add_constructor("!reset", lambda loader, node: None)
ComposeFields.add_constructor("!override", override_value)


def compose_config(command, *options, app, workdir=None, input_text=None, project_name=None):
    environment = git_environment()
    environment["PWD"] = str(app)
    if project_name is not None:
        environment["COMPOSE_PROJECT_NAME"] = project_name
    result = subprocess.run([*command, "config", *options], cwd=workdir or app, env=environment,
                            input=input_text, text=True, capture_output=True)
    if result.returncode:
        error = result.stderr.strip()
        # Some dotenv parser errors append the malformed value, possibly
        # over multiple lines. A location suffices to diagnose the file.
        location = re.search(r"(?m)^failed to read ([^\r\n]+?): line (\d+):", error)
        if location:
            path, line = location.groups()
            error = f"{path}: line {line}: invalid Compose environment assignment"
        raise ValueError(error or "Compose configuration failed")
    return result.stdout


def compose_json(command, *options, app, workdir=None, project_name=None):
    return json.loads(compose_config(command, "--format", "json", *options, app=app,
                                     workdir=workdir, project_name=project_name))


def with_build_profile(command, app):
    # Explicit --profile flags replace Compose's COMPOSE_PROFILES fallback.
    result = list(command)
    if not any(arg == "--profile" or arg.startswith("--profile=") for arg in command[2:]):
        # Interpolate just this variable using Compose's normal environment lookup.
        probe = 'x-devenv-compose-profiles: !override "${COMPOSE_PROFILES-}"\n'
        model = compose_config([*command, "-f", "-"], "--no-consistency",
                               "--no-env-resolution", "--format", "json", app=app, input_text=probe)
        for name in json.loads(model)["x-devenv-compose-profiles"].split(","):
            if name.strip():
                result.extend(("--profile", name.strip()))
    return [*result, "--profile", BUILD_PROFILE]


def path_value(path):
    return str(path).replace("$", "$$")


def resolved_fragment(item, command, resources, app, *, prior=()):
    # The Compose serializer drops unused resources. Reference them during
    # this fragment's parse, since a later fragment may be their actual user.
    references = {}
    if resources.get("networks"):
        references["networks"] = sorted(resources["networks"])
    for kind in ("configs", "secrets", "volumes"):
        if resources.get(kind):
            references[kind] = [{"source": key, "target": f"/{kind}/{index}"}
                                for index, key in enumerate(sorted(resources[kind]))]
    for volume in references.get("volumes", []):
        volume["type"] = "volume"
    workdir = item.compose.parent
    try:
        args = [*command, "-f", str(item.compose)]
        if not references and not prior:
            return compose_json(args, *FRAGMENT_OPTIONS, app=app, workdir=workdir)
        with tempfile.TemporaryDirectory(prefix="devenv-compose-probe-") as temporary:
            directory = Path(temporary)
            args = list(command)
            for index, model in enumerate(prior):
                path = directory / f"prior-{index}.json"
                write_json(path, model)
                args += ["-f", str(path)]
            args += ["-f", str(item.compose)]
            if references:
                service = directory.name
                path = directory / "references.json"
                write_json(path, {"services": {service: {"image": "scratch", **references}}})
                args += ["-f", str(path)]
            model = compose_json(args, *FRAGMENT_OPTIONS, app=app, workdir=workdir)
    except ValueError as error:
        raise ValueError(f"{item.origin}: {item.compose}: {error}") from None
    if references:
        del model["services"][service]
    return model


def interpolation_candidates(native, declared, *, implicit_keys=False):
    if isinstance(native, dict) and isinstance(declared, dict):
        entries = ((key, value) for key, value in declared.items() if key in native)
    elif isinstance(native, list) and isinstance(declared, list) and len(native) == len(declared):
        entries = enumerate(declared)
    else:
        return
    for key, original in entries:
        resolved = native[key]
        if isinstance(original, str) and "$" in original and isinstance(resolved, str):
            yield native, key, original, original
        elif (implicit_keys and original is None and isinstance(resolved, str)
              and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key)):
            # Compose distinguishes an absent environment key from an
            # explicitly set empty value. Require the key, without treating
            # the empty string as missing, when proving equivalence.
            yield native, key, None, f"${{{key}?}}"
        else:
            yield from interpolation_candidates(resolved, original)


def application_interpolation(expressions, project, app):
    if not expressions:
        return {}
    with tempfile.TemporaryDirectory(prefix="devenv-compose-interpolation-") as temporary:
        path = Path(temporary) / "expressions.json"
        command = ["docker", "compose", "--project-directory", str(app), "--project-name", project, "-f", str(path)]

        def evaluate(entries):
            labels = {str(index): expression for index, expression in enumerate(entries)}
            write_json(path, {"services": {"probe": {"image": "scratch", "labels": labels}}})
            try:
                model = compose_json(command, "--no-env-resolution", "--no-normalize", app=app)
            except ValueError:
                # An expression required only in the include can fail in
                # the app scope. Preserve the native value and let other
                # expressions still qualify for deferral.
                if len(entries) == 1:
                    return {}
                middle = len(entries) // 2
                return {**evaluate(entries[:middle]), **evaluate(entries[middle:])}
            return {expression: model["services"]["probe"]["labels"][key] for key, expression in labels.items()}

        return evaluate(expressions)


def retain_scoped_values(model, declared, project, app):
    candidates = []
    for name, service in model.get("services", {}).items():
        original = (declared.get("services") or {}).get(name) or {}
        # An implicit null from the serializer must not override an earlier
        # command. An explicit null or empty command is part of the fragment.
        for key in STARTUP_FIELDS:
            if service.get(key) is None and key not in original:
                service.pop(key, None)
        for key in ("environment", *STARTUP_FIELDS):
            value = mapping_options(original.get(key)) if key == "environment" else original.get(key)
            candidates.extend(interpolation_candidates(service.get(key), value, implicit_keys=key == "environment"))
        native_args = (service.get("build") or {}).get("args")
        original_build = original.get("build")
        if isinstance(original_build, dict):
            candidates.extend(interpolation_candidates(native_args, mapping_options(original_build.get("args"))))
    expressions = list(dict.fromkeys(expression for _, _, _, expression in candidates))
    application_values = application_interpolation(expressions, project, app)
    # Native Compose has already resolved the include's scope and escaped
    # literals for re-parsing. Defer again only if the app would agree.
    for values, key, original, expression in candidates:
        if application_values.get(expression) == values[key]:
            values[key] = original


def recover_startup_resets(item, command, model, declared, app):
    services = declared.get("services") or {}
    defaults = {}
    for name, service in model.get("services", {}).items():
        original = services.get(name) or {}
        fields = {key: ["devenv-probe-startup"] for key in STARTUP_FIELDS
                  if service.get(key) is None and key not in original}
        if fields:
            defaults[name] = fields
    if not defaults:
        return

    # Compose emits the same JSON null for missing fields and explicit resets.
    # Preceding overrides survive only where the source leaves a field unset.
    merged = resolved_fragment(item, command, {}, app, prior=({"services": defaults},))["services"]
    for name, fields in defaults.items():
        resets = {key: None for key in fields if merged[name].get(key) is None}
        if resets:
            services[name] = {**(services.get(name) or {}), **resets}
    declared["services"] = services


def fragment_command(path, project, app):
    command = ["docker", "compose", "--project-name", project, "--project-directory",
               str(path.parent), "--profile", "*"]
    # Resolve paths at their fragment, with the same interpolation inputs
    # as the merged application. A layer's own .env is not the app .env.
    configured_env = os.environ.get("COMPOSE_ENV_FILES")
    if configured_env:
        for filename in configured_env.split(","):
            command += ["--env-file", str(app / filename)]
    else:
        dotenv = app / ".env"
        disabled = os.environ.get("COMPOSE_DISABLE_ENV_FILE", "").lower() in ("1", "t", "true")
        command += ["--env-file", str(dotenv) if dotenv.is_file() and not disabled else os.devnull]
    return command


def source_model(item, project, app):
    path = item.compose
    command = fragment_command(path, project, app)
    resource_probe = None
    try:
        declared = compose_json([*command, "-f", str(path)], *FRAGMENT_OPTIONS, "--no-interpolate",
                                "--no-path-resolution", app=app, workdir=path.parent)
    except ValueError:
        # A symbolic load cannot follow interpolated include or extends
        # paths. Recover local declarations where possible. Values from
        # referenced files then stay as resolved by native Compose.
        try:
            declared = load_mapping(path, loader=ComposeFields)
        except ValueError:
            declared = {}
        resource_probe = command
    resources = {kind: declared.get(kind) for kind in COMPOSE_RESOURCES}
    model = resolved_fragment(item, command, resources, app)
    model.pop("name", None)
    if resource_probe:
        recover_startup_resets(item, command, model, declared, app)
    retain_scoped_values(model, declared, project, app)
    return model, resource_probe


def has_merge_directives(path):
    # Included documents are already merged by Compose in their own scope.
    # The root's directives need to see the preceding workspace fragments.
    try:
        documents = list(yaml.compose_all(path.read_text(), Loader=yaml.SafeLoader))
    except yaml.YAMLError:
        # Compose already accepted the YAML. Let it interpret the overlay.
        return True
    seen = set()
    while documents:
        node = documents.pop()
        if node is None or node in seen:
            continue
        seen.add(node)
        if node.tag in ("!reset", "!override"):
            return True
        if isinstance(node, yaml.MappingNode):
            documents.extend(value for _, value in node.value)
        elif isinstance(node, yaml.SequenceNode):
            documents.extend(node.value)
    return False


def merge_directive_fragment(item, prior, current, mount_sources, project, app):
    models = [*prior, current]
    # An unexpanded view provides expressions we can defer again if they
    # still match after Compose applies the original overlay.
    with compose_files(["docker", "compose"], app, project, None, models) as command:
        symbolic = compose_json(command, *FRAGMENT_OPTIONS, "--no-interpolate", app=app)

    resources = {kind: {name for model in models for name in model.get(kind, {})} for kind in COMPOSE_RESOURCES}
    # A normal Compose mount replaces a matching target, but the workspace
    # still requires an explicit conflict choice. An unrelated probe target
    # survives that merge and disappears when Compose clears the whole list.
    marker = f"/.devenv-compose-volume-{os.urandom(8).hex()}"
    markers = {service: {"volumes": [{"type": "tmpfs", "target": marker}]}
               for _, sources in mount_sources for service, mounts in sources.items() if mounts}
    command = fragment_command(item.compose, project, app)
    model = resolved_fragment(item, command, resources, app, prior=(*prior, {"services": markers}))
    surviving = {}
    for service, settings in model.get("services", {}).items():
        volumes = settings.get("volumes", [])
        targets = {entry["target"] for entry in volumes}
        if marker in targets:
            surviving[service] = targets - {marker}
            settings["volumes"] = [entry for entry in volumes if entry["target"] != marker]
    for _, sources in mount_sources:
        for service, volumes in sources.items():
            targets = surviving.get(service, set())
            sources[service] = [entry for entry in volumes if entry["target"] in targets]
    model.pop("name", None)
    model.get("services", {}).get("dev", {}).pop("build", None)
    retain_scoped_values(model, symbolic, project, app)
    return model


def used_resources(models):
    resources = {kind: set() for kind in COMPOSE_RESOURCES}
    # The generated dev service joins the default network unless overridden.
    resources["networks"].add("default")
    for model in models:
        for service in model.get("services", {}).values():
            resources["networks"].update(service.get("networks") or {})
            resources["volumes"].update(mount["source"] for mount in service.get("volumes", [])
                                        if mount["type"] == "volume" and mount.get("source"))
            resources["configs"].update(config["source"] for config in service.get("configs", []))
            config = (service.get("credential_spec") or {}).get("config")
            if config:
                resources["configs"].add(config)
            for settings in (service, service.get("build") or {}):
                resources["secrets"].update(secret["source"] for secret in settings.get("secrets", []))
    return resources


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


def mapping_options(value):
    if isinstance(value, list):
        return {key: content if separator else None for key, separator, content in
                (entry.partition("=") for entry in value)}
    return value or {}


def stage(context, dockerfile, args, previous=None, options=None):
    build = dict(options or {})
    build.pop("dockerfile_inline", None)
    build.update(context=path_value(context), dockerfile=path_value(dockerfile.relative_to(context)),
                 args={**mapping_options(build.get("args")), **args})
    if previous:
        build["additional_contexts"] = {**mapping_options(build.get("additional_contexts")),
                                        "base": f"service:{previous}"}
    return build


def effective_mounts(stack, mount_sources, defaults):
    reserved = {mount["target"] for mount in defaults}
    candidates = {}
    rules = stack.conflicts["mounts"]

    def add(service, mount, item):
        target = mount["target"]
        rule = target if service == "dev" else f"{service}:{target}"
        if service == "dev" and target in reserved:
            raise ValueError(f"{item.origin}: mount target belongs to the workspace: {target}")
        options = candidates.setdefault((service, target, rule), {})
        if item.name in options and options[item.name][1] != mount:
            raise ValueError(f"{item.origin}: layer {item.name!r} defines mount target {rule} more than once")
        options[item.name] = (item.origin, mount)

    for item, sources in mount_sources:
        for service, volumes in sources.items():
            for mount in volumes:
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
            raise ValueError(f"Conflict for mount {rule}: {names}. Select a layer explicitly")
        selected.setdefault(service, []).append(chosen)
    return selected



def compose_contributions(stack, name, defaults, app, *, initial=None):
    sources = [(item, source_model(item, name, app) if item.compose else ({}, None))
               for item in stack.contributions.values()]
    required = {}
    if any(probe for _, (_, probe) in sources):
        required = used_resources(model for _, (model, _) in sources)
    fragments = []
    mount_sources = []
    for item, (model, probe_command) in sources:
        if probe_command:
            # Dynamic includes cannot be inspected symbolically. Recover
            # just the resource declarations needed by the composed stack.
            missing = {kind: names.difference(model.get(kind, {})) for kind, names in required.items()}
            if any(missing.values()):
                probed = resolved_fragment(item, probe_command, missing, app)
                for kind, names in missing.items():
                    found = {key: value for key, value in probed.get(kind, {}).items() if key in names}
                    if found:
                        model.setdefault(kind, {}).update(found)
        services = model.get("services", {})
        if any(key == "base" or key.startswith("devenv-layer-") for key in services):
            raise ValueError(f"{item.origin}: Compose service name is reserved for build stages")
        options = services.get("dev", {}).pop("build", None)
        if options and not item.dockerfile:
            raise ValueError(f"{item.origin}: build options for dev require a Dockerfile contribution")
        volumes = {service: settings["volumes"] for service, settings in services.items() if settings.get("volumes")}
        prior = [initial] if initial else []
        prior.extend(earlier for _, earlier, _ in fragments if earlier)
        if item.compose and prior and has_merge_directives(item.compose):
            model = merge_directive_fragment(item, prior, model, mount_sources, name, app)
            for earlier in prior:
                earlier.clear()
        mount_sources.append((item, volumes))
        fragments.append((item, model, options))
    for _, model, _ in fragments:
        for config in model.get("services", {}).values():
            config.pop("volumes", None)
    mounts = effective_mounts(stack, mount_sources, defaults)
    return fragments, mounts

def writable_copy(source, state):
    if state.is_symlink():
        raise ValueError(f"Symlinks are not allowed for writable layer data: {state}")
    state.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(os.fsencode(source)).hexdigest()
    target = state / key
    if target.is_symlink():
        raise ValueError(f"Symlinks are not allowed for writable layer data: {target}")
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=state) as temporary:
            prepared = Path(temporary) / "source"
            if source.is_dir():
                shutil.copytree(source, prepared, symlinks=True)
            else:
                shutil.copy2(source, prepared)
            prepared.rename(target)
    return target


def protect_git_mounts(model, expanded, state):
    protected_roots = [state / name for name in (OBJECTS, EXPORTS, CONTEXTS)]
    for name, settings in model["services"].items():
        volumes = expanded["services"][name].get("volumes", [])
        if len(settings.get("volumes", [])) != len(volumes):
            raise ValueError(f"{name}: mount targets are ambiguous after variable expansion")
        if not volumes:
            continue
        settings["volumes"] = [dict(entry) for entry in volumes]
        masks = []
        for mount, entry in zip(settings["volumes"], volumes, strict=True):
            if entry["type"] != "bind" or entry.get("read_only"):
                continue
            source = Path(entry["source"].replace("$$", "$")).resolve()
            target = Path(entry["target"].replace("$$", "$"))
            for protected in protected_roots:
                if source.is_relative_to(protected):
                    mount["source"] = path_value(writable_copy(source, state / "workspace-writable"))
                    break
                if protected.is_relative_to(source):
                    mask = target / protected.relative_to(source)
                    if any(Path(other["target"].replace("$$", "$")).is_relative_to(mask) for other in volumes):
                        raise ValueError(f"{name}: mount target is inside the internal workspace cache: {mask}")
                    masks.append({"type": "tmpfs", "target": path_value(mask), "read_only": True})
        settings["volumes"].extend(masks)


def paths_and_metadata(app):
    answers = load_mapping(app / ".copier-answers.yml")
    project, variant = answers.get("project_name"), answers.get("variant", "debian")
    if not isinstance(project, str) or not COMPOSE_PROJECT.fullmatch(project):
        raise ValueError("Invalid project name in .copier-answers.yml")
    if variant not in ("debian", "alpine"):
        raise ValueError("Invalid base variant in .copier-answers.yml")
    return project, variant


def compose_inputs(app, stack, name, variant, settings, image, *, hostname):
    uid_args = settings["build"]["args"]
    defaults = dev_defaults(app)
    # Give native overlay processing the hostname so !reset can clear it.
    hostname_default = {"services": {"dev": {"hostname": hostname}}}
    fragments, mounts = compose_contributions(stack, name, defaults["volumes"], app,
                                             initial=hostname_default)
    root = {"name": name, "services": {"dev": defaults}, "volumes": {"home": {}}}
    services = {}
    system = app / ".devenv"
    services["base"] = {"build": stage(system, system / f"Dockerfile.{variant}", uid_args),
                        "profiles": [BUILD_PROFILE]}
    previous = "base"
    for index, (item, _, options) in enumerate(fragments, 1):
        if item.dockerfile:
            next_stage = f"devenv-layer-{index}"
            services[next_stage] = {"build": stage(item.context, item.dockerfile, uid_args, previous, options),
                                    "profiles": [BUILD_PROFILE]}
            previous = next_stage
    final_args = {**uid_args, "DEVENV_SHELL": path_value(stack.shell), "DEVENV_MULTIPLEXER": stack.multiplexer}
    services["dev"] = settings
    settings.update(image=image, build=stage(system, system / "Dockerfile.final", final_args, previous))
    settings.setdefault("environment", {}).update(SHELL=stack.shell, DEVENV_MULTIPLEXER=stack.multiplexer)
    for service, volumes in mounts.items():
        services.setdefault(service, {}).setdefault("volumes", []).extend(volumes)
    for service in {"dev", *(key for _, model, _ in fragments for key in model.get("services", {}))}:
        services.setdefault(service, {}).setdefault("labels", {})[MANAGED] = "true"

    return [root, hostname_default, *(model for _, model, _ in fragments), {"services": services}]


@contextmanager
def compose_files(command, app, name, contexts, models):
    # Compose merges fragments after their paths have been resolved at source.
    if contexts is not None:
        if contexts.is_symlink():
            raise ValueError(f"Symlinks are not allowed for Compose contexts: {contexts}")
        contexts.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=contexts) as temporary:
        args = [*command[:2], "--project-directory", str(app), "--project-name", name, "--profile", "*"]
        for index, model in enumerate(models):
            path = Path(temporary) / f"{index}.json"
            write_json(path, model)
            args += ["-f", str(path)]
        yield args


def team_settings():
    return {"build": {"args": {"DEV_UID": "1000", "DEV_GID": "1000"}}}


def validate_profile_compose(stack, app):
    project, variant = ("workspace-check", "debian")
    if (app / ".copier-answers.yml").is_file():
        project, variant = paths_and_metadata(app)
    with tempfile.TemporaryDirectory(prefix="devenv-compose-check-") as temporary:
        contexts = Path(temporary)
        models = compose_inputs(app, stack, project, variant, team_settings(),
                                "workspace-check:validation", hostname=project[:64])
        with compose_files(["docker", "compose"], app, project, contexts, models) as args:
            compose_config(args, "--quiet", app=app)


def with_runtime_overrides(command, model, app, path, name):
    files = {}
    for index, option in enumerate(command[2:], 2):
        if option in ("-f", "--file") and index + 1 < len(command):
            files[index + 1] = "", command[index + 1]
        elif option.startswith(("-f=", "--file=")):
            flag, filename = option.split("=", 1)
            files[index] = flag + "=", filename
        elif option.startswith("-f"):
            files[index] = "-f", option[2:]
    generated = {index: flag for index, (flag, filename) in files.items() if app / filename == path}
    if not generated or len(files) == len(generated):
        return None

    # Compose must see the actual project command, including all appended
    # files. Keep the probe alongside the generated model for path resolution.
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", dir=path.parent) as probe:
        json.dump(model, probe)
        probe.flush()
        args = list(command)
        for index, flag in generated.items():
            args[index] = flag + probe.name
        effective = compose_json(args, "--no-consistency", "--no-env-resolution", app=app, project_name=name)
        return effective.get("services", {}).get("dev")


def compose_model(app, stack, contexts, command, *, team_commit=None, runtime_path=None):
    project, variant = paths_and_metadata(app)
    checkout = hashlib.sha256(os.fsencode(app)).hexdigest()[:16]
    name = f"{project}-team" if team_commit else f"{project}-{checkout}"
    profile = hashlib.sha256(repr(stack.profiles[-1].identity).encode()).hexdigest()[:16]
    image = f"{name}:{team_commit}" if team_commit else f"{name}-dev:{profile}"
    settings = team_settings() if team_commit else prepare.host_settings(command[0], checkout=app)
    # A probe value records whether native merges kept the default, even
    # when the explicit hostname is exactly the Copier project name.
    hostname_probe = f"devenv-hostname-{os.urandom(16).hex()}"
    models = compose_inputs(app, stack, name, variant, settings, image, hostname=hostname_probe)
    with compose_files(command, app, name, contexts, models) as args:
        result = compose_json(args, "--no-interpolate", "--no-env-resolution", app=app)
        if not team_commit:
            expanded = compose_json(args, "--no-env-resolution", app=app)
            protect_git_mounts(result, expanded, contexts.parent)
    # Compose can serialize environment values as either a mapping or a list
    # when variable interpolation is deferred to the actual runtime.
    dev = result["services"]["dev"]
    dev["environment"] = mapping_options(dev["environment"])
    if dev.get("hostname") == hostname_probe:
        dev.pop("hostname")
        namespace = expanded["services"]["dev"] if not team_commit else dev
        if runtime_path is not None:
            overrides = with_runtime_overrides(command, result, app, runtime_path, name)
            if overrides is not None:
                namespace = overrides
        network_mode = namespace.get("network_mode") or ""
        if namespace.get("uts") != "host" and not network_mode.startswith(("service:", "container:")):
            dev["hostname"] = project[:64]
    # Build-only service dependency contexts are followed by Compose build
    # without enabling their runtime profile.
    return result, name, image


def checkout_selection(app, scope):
    if scope not in ("", "local", "team"):
        raise ValueError(f"Invalid SCOPE {scope!r}. Expected team or local")
    selected = local_selection(app) if scope != "team" else None
    if scope == "local" and selected is None:
        raise ValueError("SCOPE=local requires a selected local profile")
    return selected


def update_workspace(app, scope="team", layer=None):
    selected = checkout_selection(app, scope)
    profile = local_profile(selected) if selected else Profile(app, Origin(str(app)))

    def validate(stack):
        if selected:
            verify_team_ancestry(stack, app)
        validate_profile_compose(stack, app)

    # Temp exports keep failed updates and their private contents out of Git
    # and away from the persistent Compose state.
    with tempfile.TemporaryDirectory(prefix="devenv-update-") as temporary:
        root = Path(temporary)
        sources = GitSources(root / "objects", root / "sources")
        return update(profile, sources, layer, validate=validate)


def verify_team_lock(app, revision=None):
    if revision:
        with team_export(app, revision) as (source, _, _, stack):
            validate_profile_compose(stack, source)
        return
    with tempfile.TemporaryDirectory(prefix="devenv-review-") as temporary:
        root = Path(temporary)
        sources = GitSources(root / "objects", root / "sources")
        validate_profile_compose(resolve(Profile(app, Origin(str(app))), sources), app)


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
        subprocess.run([*with_build_profile(command, source), "build", "dev"], cwd=source,
                       env={**git_environment(), "PWD": str(source)}, check=True)
        print(f"Team image {image} ({commit})")


def output_directory(raw):
    if not raw:
        raise ValueError("Specify an output directory with make release OUT=<directory>")
    output = Path(raw).expanduser().absolute()
    if (output.is_symlink() or output.exists() and
            (not output.is_dir() or any(output.iterdir()))):
        raise ValueError(f"Output must be a new or empty directory: {output}")
    if not output.parent.is_dir():
        raise ValueError(f"Output parent directory is missing: {output.parent}")
    return output


def project_release(app, raw_output):
    output = output_directory(raw_output)
    with team_export(app) as (source, _, commit, stack):
        validate_profile_compose(stack, source)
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
    print(f"Project release {output} ({commit})")


def remove_inactive(name, services, *, docker="docker", remove=True):
    rows = subprocess.check_output(
        [docker, "ps", *(["-a"] if remove else []), "--filter", f"label=com.docker.compose.project={name}",
         "--filter", f"label={MANAGED}=true", "--format",
         '{{.ID}} {{.Label "com.docker.compose.service"}} {{.Label "com.docker.compose.oneoff"}}'],
        text=True).splitlines()
    obsolete = []
    for row in rows:
        container, _, labels = row.partition(" ")
        service, _, oneoff = labels.partition(" ")
        if service not in services and oneoff.lower() == "false":
            obsolete.append(container)
    if obsolete:
        subprocess.run([docker, "stop", *obsolete], check=True)
        if remove:
            subprocess.run([docker, "rm", *obsolete], check=True)


def start(compose, config, *, session=False, sandbox=None):
    legacy = Path(".local/desktop")
    if legacy.is_symlink():
        raise ValueError("The existing X11 path cannot be a symlink")
    legacy.mkdir(exist_ok=True)
    app = Path.cwd()
    effective = compose_json(compose, "--no-env-resolution", app=app)
    name = effective["name"]
    active = compose_config(compose, "--services", app=app).splitlines()
    services = [service for service in active
                if BUILD_PROFILE not in effective["services"][service].get("profiles", [])]
    if session:
        rows = subprocess.check_output(
            [compose[0], "ps", "--filter", f"label=com.docker.compose.project={name}",
             "--filter", "label=com.docker.compose.oneoff=False", "--format",
             '{{.Label "com.docker.compose.service"}}'],
            text=True).splitlines()
        if services and set(services).issubset(rows):
            if sandbox:
                sandbox.verify(compose)
            return
    else:
        remove_inactive(name, services, docker=compose[0])
    command = [*compose, "up", "-d", "--build"]
    if session:
        command.append("--no-recreate")
    command.extend(services)
    if sandbox:
        with sandbox.engine_command(command, name, config["services"]["dev"]) as proxied:
            subprocess.run(proxied, check=True)
        sandbox.verify(compose)
    else:
        subprocess.run(command, check=True)
    prepare.cleanup_x11(compose)


def run(action, compose, *, session_start=False):
    if os.getuid() == 0:
        raise ValueError("Run as a regular development user")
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
        verify_team_lock(app, compose[0] if compose else None)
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
        raise ValueError(".local cannot be a symlink")
    path = local / "compose.json"
    interactive = action in ("shell", "mux", "tmux")
    sandbox = None
    with locked_directory(local):
        if action in ("stop", "down"):
            if not path.is_file():
                return
            model = json.loads(path.read_text())
            name = model["name"]
        else:
            # The trusted template updater extracts only the profile resolver.
            from workspace_sandbox import select as select_sandbox

            selected = checkout_selection(app, scope)
            profile = local_profile(selected) if selected else Profile(app, Origin(str(app)))
            sources = GitSources(local / OBJECTS, local / EXPORTS)
            for directory in (sources.cache, sources.exports):
                if directory.is_symlink():
                    raise ValueError(f"Symlinks are not allowed in the workspace Git cache path: {directory}")
                directory.mkdir(exist_ok=True)
            stack = resolve(profile, sources)
            if selected:
                verify_team_ancestry(stack, app)
            model, name, _ = compose_model(app, stack, local / CONTEXTS, compose,
                                           runtime_path=path if action != "prepare" else None)
            sandbox = select_sandbox(compose[0], local)
            if sandbox:
                sandbox.configure(model["services"]["dev"])
            write_json(path, model)
            path.chmod(0o600)

        if action == "prepare":
            return
        os.environ["COMPOSE_PROJECT_NAME"] = name
        compose = with_build_profile(compose, app)
        actions = {
            "build": ["build", "dev"],
            "rebuild": ["build", "--pull", "--no-cache", "dev"],
            "stop": ["stop"],
            "down": ["down"],
        }
        if interactive or action == "up":
            start(compose, model, session=interactive or session_start, sandbox=sandbox)
            prepare.update_ssh_agent(app)
        elif action == "config":
            compose_config(compose, "--quiet", app=app)
        elif action in actions:
            if action in ("stop", "down"):
                effective = compose_json(compose, "--no-env-resolution", app=app)
                remove_inactive(effective["name"], effective["services"], docker=compose[0],
                                remove=action == "down")
            subprocess.run([*compose, *actions[action]], check=True)
            if action in ("stop", "down"):
                prepare.update_ssh_agent(app, clear=True)
    if interactive:
        prepare.session(action, compose, model["services"]["dev"]["environment"]["DEVENV_MULTIPLEXER"])
