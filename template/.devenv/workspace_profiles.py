"""Resolve workspace manifests and the Git commits pinned by their locks."""

from contextlib import contextmanager
from dataclasses import dataclass, field
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import subprocess
import tarfile
import tempfile
from urllib.parse import unquote, urlsplit, urlunsplit

import yaml


MANIFEST = "workspace.yaml"
LOCK = "workspace.lock"
PIN = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*")
STABLE = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
SCP = re.compile(r"(?:(?P<user>[A-Za-z0-9_.][A-Za-z0-9_.-]*)@)?"
                 r"(?P<host>\[[0-9A-Fa-f:.%A-Za-z0-9_-]+\]|[A-Za-z0-9_.][A-Za-z0-9_.-]*):"
                 r"(?P<path>[^:].*)")
GIT_PROTOCOLS = ("file", "git", "http", "https", "ssh")
SSH_SCHEMES = {"git+ssh", "ssh+git"}


def git_environment():
    configured = os.environ.get("GIT_ALLOW_PROTOCOL", ":".join(GIT_PROTOCOLS)).split(":")
    return {**os.environ, "GIT_TERMINAL_PROMPT": "0",
            "GIT_ALLOW_PROTOCOL": ":".join(name for name in GIT_PROTOCOLS if name in configured)}


def git(directory, *args, check=True):
    command = ["git"]
    if directory is not None:
        command += ["-C", str(directory)]
    result = subprocess.run([*command, *map(str, args)], text=True, capture_output=True,
                            env=git_environment())
    if check and result.returncode:
        raise ValueError(result.stderr.strip() or f"Git-Befehl fehlgeschlagen ({args[0]})")
    return result.stdout.strip() if result.returncode == 0 else None


def root_of(directory):
    return Path(git(directory, "rev-parse", "--show-toplevel")).resolve()


def canonical_source(value, origin=None):
    if not isinstance(value, str) or not value or any(ord(ch) < 32 for ch in value):
        raise ValueError("Git-Quelle muss eine nicht leere Adresse ohne Steuerzeichen sein")
    qualified = not value.startswith(("/", "./", "../", "~/"))
    if qualified and "://" in value:
        parsed = urlsplit(value)
        scheme = "ssh" if parsed.scheme in SSH_SCHEMES else parsed.scheme
        if scheme == "file" and parsed.netloc in ("", "localhost"):
            if (parsed.path.startswith("/") and not parsed.query and not parsed.fragment
                    and not re.search(r"%(?![0-9a-fA-F]{2})", parsed.path)):
                path = unquote(parsed.path, errors="strict")
                if not any(ord(ch) < 32 for ch in path):
                    return str(Path(path).resolve())
            raise ValueError("Ungültiger lokaler file://-Pfad")
        if scheme not in ("ssh", "git", "https", "http") or not parsed.hostname:
            raise ValueError("Unbekanntes Git-Quellprotokoll")
        if parsed.password is not None or parsed.query or parsed.fragment or (
                scheme in ("http", "https") and parsed.username):
            raise ValueError("Zugangsdaten und URL-Parameter in der Git-Quelle sind unzulässig")
        return urlunsplit(parsed._replace(scheme=scheme, path=posixpath.normpath(parsed.path)))
    if qualified and ":" in value.split("/", 1)[0]:
        scp = SCP.fullmatch(value)
        if not scp:
            raise ValueError("Ungültige SCP-Adresse oder unbekanntes Git-Quellprotokoll")
        user = f"{scp['user']}@" if scp["user"] else ""
        return f"{user}{scp['host'].lower()}:{posixpath.normpath(scp['path'])}"
    local = Path(value).expanduser()
    if local.is_absolute():
        return str(local.resolve())
    if origin and not origin.source.startswith("/"):
        suffix = str(PurePosixPath(origin.manifest).parent / value)
        if "://" in origin.source:
            parsed = urlsplit(origin.source)
            return urlunsplit(parsed._replace(path=posixpath.normpath(posixpath.join(parsed.path, suffix))))
        scp = SCP.fullmatch(origin.source)
        prefix = origin.source[:scp.start("path")]
        return prefix + posixpath.normpath(posixpath.join(scp["path"], suffix))
    base = Path(origin.source, origin.manifest).parent if origin else Path.cwd()
    return str((base / local).resolve())


def manifest_path(value):
    if not isinstance(value, str) or not value or "\\" in value or any(ord(c) < 32 for c in value):
        raise ValueError("Manifestpfad muss repositoryrelativ sein")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or not path.name:
        raise ValueError(f"Manifestpfad muss repositoryrelativ sein: {value}")
    return str(path)


class UniqueFields(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        self.flatten_mapping(node)
        result = {}
        for key, value in node.value:
            key = self.construct_object(key, deep=deep)
            if not isinstance(key, str):
                raise ValueError(f"YAML-Schlüssel muss Text sein ({node.start_mark})")
            if key in result:
                raise ValueError(f"Doppelter YAML-Schlüssel {key!r} ({node.start_mark})")
            result[key] = self.construct_object(value, deep=deep)
        return result


def load_mapping(path, *, loader=UniqueFields):
    try:
        if path.is_symlink():
            raise ValueError("Symlink als Steuerdatei unzulässig")
        data = yaml.load(path.read_text(), Loader=loader)
        if not isinstance(data, dict):
            raise ValueError("erwartet eine YAML-Zuordnung")
        return data
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise ValueError(f"{path}: {error}") from None


def fields(data, allowed, where):
    if not isinstance(data, dict):
        raise ValueError(f"{where}: erwartet eine YAML-Zuordnung")
    unknown = data.keys() - set(allowed)
    if unknown:
        raise ValueError(f"{where}: unbekannte Felder {', '.join(sorted(unknown))}")
    return data


@dataclass(frozen=True)
class Origin:
    source: str
    manifest: str = MANIFEST
    commit: str | None = None

    @property
    def identity(self):
        return self.source, self.manifest

    def __str__(self):
        return f"{self.source}#{self.manifest}" + (f" ({self.commit})" if self.commit else "")


@dataclass
class Reference:
    origin: Origin
    selector: dict
    source_spec: str
    required_manifest: bool
    overrides: dict = field(default_factory=dict)


def reference(data, owner, layer=False):
    allowed = ["source", "manifest", "commit", "branch", "major"]
    data = fields(data, allowed + (["id", "contributes"] if layer else []), str(owner))
    declared = data.get("source")
    source = canonical_source(declared, owner)
    # Keep local relative declarations portable when a sister checkout has
    # the same layout elsewhere. Resolve them anew against the owner.
    relative = (not declared.startswith(("/", "~/")) and "://" not in declared
                and not SCP.fullmatch(declared))
    source_spec = posixpath.normpath(declared) if relative else source
    default = "layer.yaml" if layer else MANIFEST
    path = manifest_path(data.get("manifest", default))
    selector = {key: data[key] for key in ("commit", "branch", "major") if key in data}
    if len(selector) != 1:
        raise ValueError(f"{owner}: genau einen Commit, Branch oder Major für {source} angeben")
    key, value = next(iter(selector.items()))
    if key == "commit" and (not isinstance(value, str) or not PIN.fullmatch(value)):
        raise ValueError(f"{owner}: ungültiger vollständiger Commit für {source}")
    if key == "branch" and (not isinstance(value, str) or not value or (
            value != "HEAD" and git(None, "check-ref-format", f"refs/heads/{value}", check=False) is None)):
        raise ValueError(f"{owner}: ungültiger Git-Branch für {source}")
    if key == "major" and (type(value) is not int or value < 0):
        raise ValueError(f"{owner}: ungültige Major-Version für {source}")
    return Reference(Origin(source, path), selector, source_spec, "manifest" in data, data.get("contributes", {}))


def checked_pin(pin, ref, owner):
    pin = fields(pin, ("source", "manifest", "commit", "selector"), str(owner))
    if (pin.get("source"), pin.get("manifest")) != (ref.source_spec, ref.origin.manifest) or pin.get("selector") != ref.selector:
        raise ValueError(f"{owner}: Lock passt nicht zu {ref.origin}; make update ausführen")
    commit = pin.get("commit")
    if (not isinstance(commit, str) or not PIN.fullmatch(commit)
            or ref.selector.get("commit", commit) != commit):
        raise ValueError(f"{owner}: ungültiger Lock-Commit für {ref.origin}")
    return Origin(ref.origin.source, ref.origin.manifest, commit)


def export_tree(repository, commit, destination):
    destination.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryFile() as archive:
        result = subprocess.run(["git", "-C", str(repository), "archive", "--format=tar", commit],
                                stdout=archive, stderr=subprocess.PIPE)
        if result.returncode:
            raise ValueError(result.stderr.decode().strip())
        archive.seek(0)
        with tarfile.open(fileobj=archive) as tree:
            tree.extractall(destination, filter="data")


class GitSources:
    """Store fetched objects per source and export immutable trees per invocation."""

    def __init__(self, cache, exports):
        self.cache = cache
        self.exports = exports
        self.trees = {}

    def track(self, ref):
        source = ref.origin.source
        key, value = next(iter(ref.selector.items()))
        try:
            if key == "commit":
                commit = value
                # An update must confirm accessibility at the source even if an
                # earlier build cached the commit.
                self.fetch(Origin(source, ref.origin.manifest, commit), refresh=True)
            elif key == "branch":
                branch = "HEAD" if value == "HEAD" else f"refs/heads/{value}"
                listing = self.list_refs(source, branch)
                commit = listing.get(branch)
                if not commit:
                    raise ValueError(f"Branch {value!r} fehlt")
            else:
                listing = self.list_refs(source, f"refs/tags/v{value}.*")
                tags = {}
                for name in listing:
                    match = STABLE.fullmatch(name.removeprefix("refs/tags/"))
                    if match and int(match[1]) == value:
                        tags[tuple(map(int, match.groups()))] = name
                if not tags:
                    raise ValueError(f"kein stabiles Tag der Major-Version {value}")
                name = tags[max(tags)]
                # ls-remote filters on both the tag and its peeled companion.
                commit = listing.get(name + "^{}", listing[name])
            if not PIN.fullmatch(commit):
                raise ValueError(f"kein vollständiger Commit: {commit}")
        except ValueError as error:
            raise ValueError(f"{ref.origin}: {error}") from None
        return {"source": ref.source_spec, "manifest": ref.origin.manifest,
                "commit": commit, "selector": ref.selector}

    @staticmethod
    def list_refs(source, pattern):
        output = git(None, "ls-remote", "--", source, pattern)
        return {name: commit for commit, name in (line.split("\t", 1) for line in output.splitlines())}

    def fetch(self, origin, refresh=False):
        key = hashlib.sha256(origin.source.encode()).hexdigest()
        self.cache.mkdir(parents=True, exist_ok=True)
        repo = self.cache / key
        # Different profiles may fetch the same source under separate lockfiles.
        with locked_directory(self.cache):
            try:
                if not repo.exists():
                    options = ["--object-format=sha256"] if len(origin.commit) == 64 else []
                    git(self.cache, "init", "--bare", *options, repo)
                exists = git(repo, "cat-file", "-t", origin.commit, check=False)
                if refresh or exists != "commit":
                    git(repo, "fetch", "--no-tags",
                        "--no-write-fetch-head", "--depth=1", "--", origin.source, origin.commit)
                    if git(repo, "cat-file", "-t", origin.commit, check=False) != "commit":
                        raise ValueError("gesperrtes Objekt ist kein Commit")
                    git(repo, "update-ref", f"refs/workspace/{origin.commit}", origin.commit)
            except ValueError as error:
                raise ValueError(f"{origin}: gesperrter Commit nicht verfügbar: {error}") from None
        return repo

    def tree(self, origin):
        key = (origin.source, origin.commit)
        if key not in self.trees:
            repo = self.fetch(origin)
            destination = self.exports / hashlib.sha256(repr(key).encode()).hexdigest()
            self.exports.mkdir(parents=True, exist_ok=True)
            with locked_directory(self.exports):
                if not destination.is_dir():
                    try:
                        with tempfile.TemporaryDirectory(dir=self.exports) as staging:
                            tree = Path(staging) / "tree"
                            export_tree(repo, origin.commit, tree)
                            tree.rename(destination)
                    except (ValueError, tarfile.TarError) as error:
                        raise ValueError(f"{origin}: {error}") from None
            self.trees[key] = destination
        return self.trees[key]


@contextmanager
def locked_directory(directory):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptor = os.open(directory, flags)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def write_json(path, data):
    if path.is_symlink() or path.exists() and not path.is_file():
        raise ValueError(f"Ungültige Zieldatei: {path}")
    contents = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode()
    if path.is_file() and path.read_bytes() == contents:
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
        output.write(contents)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def tree_file(tree, parent, value, *, optional=False):
    if not isinstance(value, str) or not value or Path(value).is_absolute():
        raise ValueError(f"Beitrag muss relativ zum Manifest sein: {value!r}")
    candidate = parent / value
    resolved = candidate.resolve()
    if not resolved.is_relative_to(tree.resolve()):
        raise ValueError(f"Beitrag liegt außerhalb des Git-Baums: {candidate}")
    if not resolved.exists() and not optional:
        raise ValueError(f"Beitrag fehlt: {candidate}")
    return resolved


@dataclass
class Profile:
    tree: Path
    origin: Origin

    @property
    def path(self):
        return self.tree / self.origin.manifest

    @property
    def lock(self):
        # Nested profiles have independent locks next to their manifests.
        name = LOCK if self.path.name == MANIFEST else self.path.with_suffix(".lock").name
        return self.path.with_name(name)

    def data(self):
        if not self.path.resolve().is_relative_to(self.tree.resolve()):
            raise ValueError(f"{self.origin}: Manifest liegt außerhalb des Git-Baums")
        return fields(load_mapping(self.path),
                      ("version", "id", "parent", "layers", "contributes", "shell", "multiplexer",
                       "conflicts"), str(self.origin))


def read_refs(data, origin):
    if type(data.get("version")) is not int or data["version"] != 1:
        raise ValueError(f"{origin}: Manifestversion 1 erforderlich")
    layers = data.get("layers", [])
    if not isinstance(layers, list):
        raise ValueError(f"{origin}: layers muss eine geordnete Liste sein")
    result = []
    parent = reference(data["parent"], origin) if "parent" in data else None
    for layer in layers:
        if not isinstance(layer, dict) or not isinstance(layer.get("id"), str) or not ID.fullmatch(layer["id"]):
            raise ValueError(f"{origin}: Layer-ID fehlt oder ist ungültig: {layer!r}")
        name = layer["id"]
        if "source" in layer:
            result.append((name, reference(layer, origin, layer=True)))
        else:
            fields(layer, ("id", "contributes"), str(origin))
            result.append((name, layer.get("contributes", {})))
    return parent, result


def read_lock(profile):
    data = fields(load_mapping(profile.lock), ("version", "parent", "layers"), str(profile.origin))
    if type(data.get("version")) is not int or data["version"] != 1 or not isinstance(data.get("layers"), dict):
        raise ValueError(f"{profile.lock}: Lockversion 1 und Layerzuordnung erforderlich")
    pins = [(f"Layer {name}", pin) for name, pin in data["layers"].items()]
    if "parent" in data:
        pins.append(("parent", data["parent"]))
    for name, pin in pins:
        where = f"{profile.lock}: {name}"
        pin = fields(pin, ("source", "manifest", "commit", "selector"), where)
        if not all(isinstance(pin.get(key), str) for key in ("source", "manifest", "commit")):
            raise ValueError(f"{where}: source, manifest und commit müssen Zeichenketten sein")
        if not PIN.fullmatch(pin["commit"]):
            raise ValueError(f"{where}: ungültiger Lock-Commit")
        selector = fields(pin.get("selector"), ("commit", "branch", "major"), where)
        if len(selector) != 1:
            raise ValueError(f"{where}: genau einen Commit, Branch oder Major angeben")
    return data


@dataclass(frozen=True)
class Contribution:
    name: str
    origin: Origin
    tree: Path
    dockerfile: Path | None
    context: Path | None
    compose: Path | None
    mounts: dict
    dotfiles: dict


def contribution(name, profile, data, *, dotfile_source=None):
    data = fields(data, ("dockerfile", "context", "compose", "mounts", "dotfiles"), str(profile.origin))
    where = profile.path.parent
    manifest_paths = ("dockerfile", "compose")
    paths = {key: tree_file(profile.tree, where, data[key]) if key in data else None
             for key in manifest_paths}
    for key, path in paths.items():
        if path is not None and not path.is_file():
            raise ValueError(f"{profile.origin}: {key} benötigt eine reguläre Datei: {path}")
    context = tree_file(profile.tree, where, data.get("context", ".")) if paths["dockerfile"] else None
    if context and (not context.is_dir() or not paths["dockerfile"].is_relative_to(context)):
        raise ValueError(f"{profile.origin}: Dockerfile muss im angegebenen Buildkontext liegen")
    if "context" in data and context is None:
        raise ValueError(f"{profile.origin}: context benötigt ein Dockerfile")
    mounts = {}
    raw_mounts = data.get("mounts", {})
    if not isinstance(raw_mounts, dict):
        raise ValueError(f"{profile.origin}: mounts benötigt eine Zuordnung von Containerpfaden")
    for target, mount in raw_mounts.items():
        if not target.startswith("/") or posixpath.normpath(target) != target or target == "/":
            raise ValueError(f"{profile.origin}: Mountziel muss ein normalisierter Containerpfad sein: {target}")
        if isinstance(mount, str):
            mount = {"source": mount}
        mount = fields(mount, ("source", "read_only"), str(profile.origin))
        source = mount.get("source")
        if not isinstance(source, str) or type(mount.get("read_only", True)) is not bool:
            raise ValueError(f"{profile.origin}: ungültiger Mount für {target}")
        # Absolute local binds are useful for organization shares. Relative
        # sources must come from the same (potentially pinned) Git tree.
        path = Path(source) if Path(source).is_absolute() else tree_file(profile.tree, where, source)
        if not path.exists():
            raise ValueError(f"{profile.origin}: Mountquelle fehlt: {path}")
        mounts[target] = (path, mount.get("read_only", True))
    dotfiles = {}
    raw_dotfiles = data.get("dotfiles", {})
    if not isinstance(raw_dotfiles, dict):
        raise ValueError(f"{profile.origin}: dotfiles benötigt eine Zuordnung von Homepfaden")
    for target, source in raw_dotfiles.items():
        if target != manifest_path(target) or target.startswith(".devenv-dotfiles"):
            raise ValueError(f"{profile.origin}: ungültiger Dotfile-Zielpfad {target!r}")
        files = dotfile_source or profile
        path = tree_file(files.tree, files.path.parent, source)
        if not path.is_file():
            raise ValueError(f"{files.origin}: Dotfile-Quelle muss eine Datei sein: {path}")
        dotfiles[target] = path
    return Contribution(name, profile.origin, profile.tree, paths["dockerfile"], context,
                        paths["compose"], mounts, dotfiles)


class Stack:
    def __init__(self):
        self.profiles = []
        self.contributions = {}
        self.revisions = {}
        self.shell = "/bin/bash"
        self.multiplexer = "tmux"
        self.conflicts = {"mounts": {}, "dotfiles": {}}

    def add(self, item):
        previous = self.contributions.get(item.name)
        if previous is not None and previous != item:
            raise ValueError(f"Layer-ID {item.name!r} widerspricht sich: {previous.origin} und {item.origin}")
        if previous is None:
            self.contributions[item.name] = item
        return previous is None

    def outputs(self, kind):
        options = {}
        for item in self.contributions.values():
            for target, value in getattr(item, kind).items():
                options.setdefault(target, {})[item.name] = (item.origin, value)
        result = {}
        for target, candidates in options.items():
            values = {value for _, value in candidates.values()}
            selected = self.conflicts[kind].get(target)
            if len(values) == 1:
                result[target] = values.pop()
            elif selected in candidates:
                result[target] = candidates[selected][1]
            else:
                owners = ", ".join(f"{name}: {origin}" for name, (origin, _) in candidates.items())
                raise ValueError(f"Konflikt für {kind} {target}: {owners}; Layer ausdrücklich wählen")
        return result


def same_tree_revision(stack, origin):
    previous = stack.revisions.setdefault(origin.identity, origin.commit)
    if previous != origin.commit:
        raise ValueError(f"Widersprüchliche Revisionen: {origin} und {previous}")


def merge_settings(stack, data, origin):
    shell = data.get("shell", stack.shell)
    mux = data.get("multiplexer", stack.multiplexer)
    if (not isinstance(shell, str) or not shell.startswith("/") or posixpath.normpath(shell) != shell
            or any(ord(ch) < 32 for ch in shell)):
        raise ValueError(f"{origin}: Shell muss ein absoluter Programmpfad sein")
    if (not isinstance(mux, str) or mux not in ("tmux", "screen")):
        raise ValueError(f"{origin}: Multiplexer muss tmux oder screen sein")
    stack.shell, stack.multiplexer = shell, mux
    rules = fields(data.get("conflicts", {}), ("mounts", "dotfiles"), str(origin))
    for kind, choices in rules.items():
        if not isinstance(choices, dict) or not all(isinstance(value, str) for value in choices.values()):
            raise ValueError(f"{origin}: Konfliktauflösung erwartet Ziel und Layer-ID für {kind}")
        stack.conflicts[kind].update(choices)


def resolve(profile, sources, lock_override=None):
    stack = Stack()
    visited = []

    def visit(node, proposed=None):
        origin = node.origin
        if origin.identity in (item.identity for item in visited):
            raise ValueError("Profilzyklus: " + " -> ".join(map(str, [*visited, origin])))
        visited.append(origin)
        data = node.data()
        parent, layers = read_refs(data, origin)
        lock = proposed if proposed is not None else read_lock(node)
        external = {name for name, layer in layers if isinstance(layer, Reference)}
        if external != lock["layers"].keys() or bool(parent) != ("parent" in lock):
            raise ValueError(f"{node.lock}: Lock passt nicht zum Manifest; make update ausführen")
        if parent:
            pinned = checked_pin(lock["parent"], parent, origin)
            if pinned.identity in (item.identity for item in visited):
                raise ValueError("Profilzyklus: " + " -> ".join(map(str, [*visited, pinned])))
            visit(Profile(sources.tree(pinned), pinned))
        stack.profiles.append(origin)
        same_tree_revision(stack, origin)
        for name, layer in layers:
            settings = {}
            if isinstance(layer, Reference):
                pinned = checked_pin(lock["layers"][name], layer, origin)
                same_tree_revision(stack, pinned)
                loaded = Profile(sources.tree(pinned), pinned)
                extra = {}
                if layer.required_manifest or loaded.path.exists() or loaded.path.is_symlink():
                    manifest = fields(load_mapping(loaded.path),
                                      ("version", "contributes", "shell", "multiplexer"), str(pinned))
                    if manifest.get("version") != 1:
                        raise ValueError(f"{pinned}: Manifestversion 1 erforderlich")
                    extra = manifest.get("contributes", {})
                    settings = manifest
                source_part = contribution(name, loaded, extra)
                use_part = contribution(name, node, layer.overrides, dotfile_source=loaded)
                item = Contribution(name, pinned, loaded.tree, use_part.dockerfile or source_part.dockerfile,
                                    use_part.context or source_part.context, use_part.compose or source_part.compose,
                                    {**source_part.mounts, **use_part.mounts},
                                    {**source_part.dotfiles, **use_part.dotfiles})
            else:
                item = contribution(name, node, layer)
            if stack.add(item) and settings:
                merge_settings(stack, settings, item.origin)
        if "contributes" in data:
            name = data.get("id", str(origin))
            if not isinstance(name, str) or not name:
                raise ValueError(f"{origin}: ungültige Profil-ID")
            stack.add(contribution(name, node, data["contributes"]))
        merge_settings(stack, data, origin)
        visited.pop()

    visit(profile, lock_override)
    # With Compose fragments the runtime validator must consider both kinds
    # of mount declaration, including a choice that points at a fragment.
    if not any(item.compose for item in stack.contributions.values()):
        stack.outputs("mounts")
    dotfiles = stack.outputs("dotfiles")
    for target in dotfiles:
        overlap = next((str(parent) for parent in PurePosixPath(target).parents
                        if str(parent) in dotfiles), None)
        if overlap:
            raise ValueError(f"Dotfile-Ziele überlappen: {overlap} und {target}")
    return stack


def update(profile, sources, select=None, *, validate=None):
    with locked_directory(profile.path.parent):
        parent, layers = read_refs(profile.data(), profile.origin)
        previous = read_lock(profile) if profile.lock.exists() or profile.lock.is_symlink() else None
        refs = {}
        for name, layer in layers:
            if isinstance(layer, Reference):
                if name in refs and refs[name] != layer:
                    raise ValueError(f"{profile.origin}: widersprüchliche Layer-ID {name}")
                refs[name] = layer
        if select and select not in refs:
            raise ValueError(f"{profile.origin}: kein direkter externer Layer {select!r}")
        if select and previous is None:
            raise ValueError(f"{profile.origin}: zuerst vollständigen Lock erzeugen")
        if select and (set(previous["layers"]) - {select} != set(refs) - {select}
                       or ("parent" in previous) != bool(parent)):
            raise ValueError(f"{profile.origin}: weitere Referenzen geändert; vollständiges Update erforderlich")
        proposed = {"version": 1, "layers": {}}
        if parent:
            proposed["parent"] = previous.get("parent", {}) if select else sources.track(parent)
        for name, ref in refs.items():
            proposed["layers"][name] = (previous["layers"].get(name, {})
                                        if select and select != name else sources.track(ref))
        stack = resolve(profile, sources, proposed)
        if validate:
            validate(stack)
        write_json(profile.lock, proposed)
        previous = previous or {}
        old_layers = previous.get("layers", {})
        changes = [(name, old_layers.get(name, {}), pin) for name, pin in proposed["layers"].items()]
        if parent:
            changes.append(("parent", previous.get("parent", {}), proposed["parent"]))
        for name, old, pin in changes:
            if old != pin:
                print(f"{profile.origin}: {name} {pin['source']}#{pin['manifest']}: "
                      f"{old.get('commit', 'neu')} -> {pin['commit']}")
        return stack


def local_selection(root):
    pointer = root / ".local/workspace-path"
    if pointer.parent.is_symlink():
        raise ValueError(".local darf kein Symlink sein")
    if pointer.is_symlink():
        raise ValueError(f"Symlink als Profilverweis unzulässig: {pointer}")
    if pointer.exists():
        value = pointer.read_text().strip()
        if "\n" in value or not value.startswith(("/", "~/")):
            raise ValueError(f"{pointer}: absoluten Pfad oder ~/… angeben")
        directory = Path(value).expanduser().resolve()
        if not (directory / MANIFEST).is_file():
            raise ValueError(f"{pointer}: Profil fehlt: {directory / MANIFEST}")
        return directory
    directory = root / ".local/workspace"
    return directory.resolve() if (directory / MANIFEST).is_file() else None


def local_profile(directory):
    if not (directory / MANIFEST).is_file():
        raise ValueError(f"Profilmanifest fehlt: {directory / MANIFEST}")
    try:
        tree = root_of(directory)
    except ValueError:
        tree = directory
    return Profile(tree, Origin(str(tree), (directory / MANIFEST).relative_to(tree).as_posix()))


def team_identities(app):
    local = Origin(str(app))
    identities = {local.identity}
    remote = git(app, "remote", "get-url", "origin", check=False)
    if remote:
        identities.add((canonical_source(remote, local), MANIFEST))
    return identities


def verify_team_ancestry(stack, app):
    if not any(origin.identity in team_identities(app) for origin in stack.profiles[:-1]):
        raise ValueError(f"Aktives Profil {stack.profiles[-1]} stammt nicht vom Teamprofil {app / MANIFEST} ab")
