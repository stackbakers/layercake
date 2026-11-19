"""Resolve and update real local Git graphs with portable profile locks."""

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml

from .test_copier_releases import REPO, commit as commit_tree, git


RUNTIME = REPO / "template/.devenv"
sys.path.insert(0, str(RUNTIME))
import workspace_profiles as profiles
sys.path.pop(0)

spec = importlib.util.spec_from_file_location("activate_home", RUNTIME / "activate_home.py")
activate_home = importlib.util.module_from_spec(spec)
spec.loader.exec_module(activate_home)


def commit(path, message):
    commit_tree(path, message)
    return git(path, "rev-parse", "HEAD")

def manifest(path, **fields):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump({"version": 1, **fields}, sort_keys=False))


class WorkspaceHomeTests(unittest.TestCase):
    def test_activation_conserves_changes_and_removes_only_identical_abandoned_files(self):
        import hashlib
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            source, home = directory / "dotfiles", directory / "home"
            source.mkdir()
            home.mkdir()
            (source / "marker").write_text("payload")
            (home / ".foreign").write_text("unmanaged")
            item = {"sha256": hashlib.sha256(b"payload").hexdigest(), "mode": 0o644, "file": "marker"}
            with patch.object(activate_home, "DOTFILES", source):
                activate_home.activate(home, dict.fromkeys([".same", ".content", ".mode"], item))
                (home / ".content").write_text("local content")
                (home / ".mode").chmod(0o600)
                activate_home.activate(home, {})
            self.assertFalse((home / ".same").exists())
            self.assertEqual((home / ".content").read_text(), "local content")
            self.assertEqual((home / ".mode").stat().st_mode & 0o777, 0o600)
            self.assertEqual((home / ".foreign").read_text(), "unmanaged")
            self.assertEqual(json.loads((home / ".devenv-dotfiles.json").read_text()), {})


class WorkspaceProfileTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="workspace-fixtures-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.sources = profiles.GitSources(self.root / "objects", self.root / "exports")

    def repo(self, name):
        path = self.root / name
        path.mkdir()
        git(path, "init", "-q", "-b", "main")
        return path

    def profile(self, path, manifest_path="workspace.yaml"):
        return profiles.Profile(path, profiles.Origin(str(path), manifest_path))

    def lock(self, path):
        return json.loads((path / "workspace.lock").read_text())

    def test_forks_with_two_manifests_at_the_same_commit_use_the_right_directory(self):
        parent = self.repo("private configurations")
        for directory, mark in ((parent, "WRONG"), (parent / "laptop", "LAPTOP"), (parent / "debug", "DEBUG")):
            source = directory / "dotfiles"
            source.mkdir(parents=True)
            (source / "marker").write_text(mark)
            manifest(directory / "workspace.yaml", contributes={"dotfiles": {".marker": "./dotfiles/marker"}})
            manifest(directory / "workspace.lock", layers={})
        commit(parent, "Different profile manifests in one tree")
        children = []
        for name in ("laptop", "debug"):
            child = self.repo(f"child of {name}")
            manifest(child / "workspace.yaml",
                     parent={"source": str(parent), "manifest": f"{name}/workspace.yaml", "branch": "main"})
            stack = profiles.update(self.profile(child), self.sources)
            self.assertEqual(stack.outputs("dotfiles")[".marker"].read_text(), name.upper())
            children.append(self.lock(child)["parent"])
        self.assertEqual(children[0]["commit"], children[1]["commit"])
        self.assertNotEqual(children[0]["manifest"], children[1]["manifest"])

    def test_cycles_name_the_revision_and_duplicate_parent_keys_fail(self):
        first, second = self.repo("first"), self.repo("second")
        manifest(first / "workspace.yaml", layers=[])
        profiles.update(self.profile(first), self.sources)
        commit(first, "First without a parent")
        manifest(second / "workspace.yaml", parent={"source": str(first), "branch": "main"})
        profiles.update(self.profile(second), self.sources)
        commit(second, "Second pointing to first")
        manifest(first / "workspace.yaml", parent={"source": str(second), "branch": "main"})
        previous = (first / "workspace.lock").read_bytes()
        with self.assertRaisesRegex(ValueError, "Profilzyklus: .*first.*second.*first"):
            profiles.update(self.profile(first), self.sources)
        self.assertEqual((first / "workspace.lock").read_bytes(), previous)
        (first / "workspace.yaml").write_text("version: 1\nparent: {}\nparent: {}\n")
        with self.assertRaisesRegex(ValueError, "Doppelter YAML-Schlüssel 'parent'"):
            profiles.update(self.profile(first), self.sources)
        manifest(first / "workspace.yaml", parent=[{"source": str(second)}, {"source": str(first)}])
        with self.assertRaisesRegex(ValueError, "YAML-Zuordnung"):
            profiles.update(self.profile(first), self.sources)

    def test_layer_order_deduplication_and_explicit_conflict_resolution(self):
        layer, parent, child = [self.repo(name) for name in ("external", "parent", "child")]
        (layer / "content").write_text("external")
        manifest(layer / "layer.yaml", contributes={
            "mounts": {"/target": "content"}, "dotfiles": {".config/probe": "content"}})
        first = commit(layer, "External revision A")
        reference = {"id": "external", "source": str(layer), "branch": "main"}
        (parent / "parent-content").write_text("parent")
        manifest(parent / "workspace.yaml", layers=[reference],
                 contributes={"dotfiles": {".parent": "parent-content"}})
        profiles.update(self.profile(parent), self.sources)
        commit(parent, "Parent pinned external A")
        (child / "content").write_text("child")
        options = {"parent": {"source": str(parent), "branch": "main"},
                   "layers": [reference, {"id": "second", "contributes": {
                       "mounts": {"/target": "content"}, "dotfiles": {".config/probe": "content"}}}]}
        manifest(child / "workspace.yaml", **options)
        with self.assertRaisesRegex(ValueError, "Konflikt für mounts /target: .*external.*second"):
            profiles.update(self.profile(child), self.sources)
        self.assertFalse((child / "workspace.lock").exists())
        options["conflicts"] = {"mounts": {"/target": "second"}, "dotfiles": {".config/probe": "external"}}
        manifest(child / "workspace.yaml", **options)
        stack = profiles.update(self.profile(child), self.sources)
        self.assertEqual(list(stack.contributions), ["external", str(parent) + "#workspace.yaml (" +
                                                      git(parent, "rev-parse", "HEAD") + ")", "second"])
        self.assertEqual(stack.outputs("mounts")["/target"][0], child / "content")
        self.assertEqual(stack.outputs("dotfiles")[".config/probe"].read_text(), "external")
        (layer / "content").write_text("revision B")
        commit(layer, "External revision B")
        previous = (child / "workspace.lock").read_bytes()
        with self.assertRaisesRegex(ValueError, f"Widersprüchliche Revisionen: .*{first}"):
            profiles.update(self.profile(child), self.sources, "external")
        self.assertEqual((child / "workspace.lock").read_bytes(), previous)

    def test_relative_lock_relocates_and_tracks_only_stable_tags_of_its_major(self):
        layer, app = self.repo("neighbor"), self.repo("app")
        manifest(layer / "layer.yaml")
        commit(layer, "First stable")
        git(layer, "tag", "v1.2.0")
        (layer / "marker").write_text("pinned")
        pinned = commit(layer, "Latest stable")
        git(layer, "-c", "user.name=Test", "-c", "user.email=test@localhost",
            "tag", "-am", "Stable annotated", "v1.10.0")
        (layer / "marker").write_text("newer prerelease")
        commit(layer, "Unselected commit")
        git(layer, "tag", "v1.20.0-rc1")
        git(layer, "tag", "v2.0.0")
        manifest(app / "workspace.yaml",
                 layers=[{"id": "neighbor", "source": "../neighbor", "major": 1,
                          "contributes": {}}])
        profiles.update(self.profile(app), self.sources)
        self.assertEqual(self.lock(app)["layers"]["neighbor"]["commit"], pinned)
        self.assertEqual(self.lock(app)["layers"]["neighbor"]["source"], "../neighbor")
        commit(app, "Relocatable lock")
        other = self.root / "new host location"
        other.mkdir()
        for path in (layer, app):
            git(other, "clone", "-q", str(path), str(other / path.name))
        shutil.move(layer, self.root / "disconnected")
        clone = other / "app"
        stack = profiles.resolve(self.profile(clone), self.sources)
        self.assertEqual(stack.contributions["neighbor"].origin.source, str(other / "neighbor"))
        self.assertEqual(stack.contributions["neighbor"].origin.commit, pinned)

    def test_local_selection_rejects_unrelated_ancestry_and_bad_explicit_paths(self):
        app, profile = self.repo("app"), self.repo("external profile with spaces")
        for path in (app, profile):
            manifest(path / "workspace.yaml", layers=[])
            profiles.update(self.profile(path), self.sources)
            commit(path, "Base profile")
        self.assertIsNone(profiles.local_selection(app))
        folder = app / ".local"
        folder.mkdir()
        pointer = folder / "workspace-path"
        pointer.write_text("missing-parent\n")
        with self.assertRaisesRegex(ValueError, "absoluten Pfad"):
            profiles.local_selection(app)
        pointer.write_text(str(profile) + "\n")
        self.assertEqual(profiles.local_selection(app), profile)
        with self.assertRaisesRegex(ValueError, "stammt nicht vom Teamprofil"):
            profiles.verify_team_ancestry(profiles.resolve(self.profile(profile), self.sources), app)
        manifest(profile / "workspace.yaml", parent={"source": str(app), "branch": "main"})
        stack = profiles.update(self.profile(profile), self.sources)
        profiles.verify_team_ancestry(stack, app)

    def test_concurrent_updates_leave_a_complete_lock_and_source_failure_is_atomic(self):
        owner = self.repo("owner")
        refs = []
        expected = {}
        for name in ("first", "second"):
            source = self.repo(name)
            manifest(source / "layer.yaml")
            commit(source, "Initial version")
            refs.append({"id": name, "source": str(source), "branch": "main"})
        manifest(owner / "workspace.yaml", layers=refs)
        profiles.update(self.profile(owner), self.sources)
        for ref in refs:
            source = Path(ref["source"])
            (source / "marker").write_text(ref["id"])
            expected[ref["id"]] = commit(source, "Changed version")
        script = ("from pathlib import Path; import sys; from workspace_profiles import *; "
                  "owner, root, selected = sys.argv[1:]; root = Path(root); "
                  "update(Profile(Path(owner), Origin(owner)), "
                  "GitSources(root/'objects', root/'exports'), selected)")
        environment = {**os.environ, "PYTHONPATH": str(RUNTIME)}
        jobs = [subprocess.Popen([sys.executable, "-c", script, str(owner), str(self.root), name],
                                 env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                for name in expected]
        for job in jobs:
            _, stderr = job.communicate(timeout=20)
            self.assertEqual(job.returncode, 0, stderr)
        self.assertEqual({name: pin["commit"] for name, pin in self.lock(owner)["layers"].items()}, expected)
        previous = (owner / "workspace.lock").read_bytes()
        Path(refs[0]["source"]).rename(self.root / "unreachable")
        with self.assertRaisesRegex(ValueError, "/first"):
            profiles.update(self.profile(owner), self.sources)
        self.assertEqual((owner / "workspace.lock").read_bytes(), previous)


if __name__ == "__main__":
    unittest.main()
