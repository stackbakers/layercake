# Tasks

## 1. Getting started

- [x] 1.1 Rewrite the English README with the Layercake name, prominent linked contents and concrete benefits. Check that the quickstart covers generation, first use and reuse as a parent, then introduces the basics before layers and advanced options. Preserve paths to development, licensing and upgrade guidance.

## 2. Layers

- [x] 2.1 Add two original, complementary sample layers under examples/ and a dedicated README chapter. Check their declarations, paths and combined result against the resolver and sample data. Keep all personal content out.
- [x] 2.2 Tie the examples index and worked guide to the README. Verify instructions for local use, Git reuse, lock updates and validation against the existing commands and profiles.

## 3. Integration

- [x] 3.1 Check changed documentation links and anchors, exercise generation and the combined layers in a temporary project through configuration, and run strict OpenSpec validation and whitespace checks. Record the checks performed and any runtime limitations.
- [x] 3.2 Replace only the purpose placeholders in the standard-workspace-vms, workspace-acceptance and workspace-sandbox specifications with short descriptions of their existing scope. Confirm the requirements and scenarios are unchanged and run `openspec validate --all --strict`.

## Verification

- Checked 50 local documentation links and GitHub-style heading anchors.
- Generated fresh Debian and Alpine workspaces from the current stable release with the Copier 9.19.1 generator. Resolved both copied layers through `make config`, including a read-only mount and the `jq` build stage. Alpine configuration succeeds without a lock update for local layers.
- Resolved the same layers from a temporary Git repository, confirmed both lock entries, queried the resolved fixture with `jq`, and generated a child profile inheriting those layers. Confirmed that `make config` retains the pinned revisions and that `make update` adopts a new source commit for both layers. The expected query output was `Notebook` and `Pencil`.
- Passed strict OpenSpec change validation and `git diff --check`.
- The nested Docker daemon cannot bind the template checkout path directly. The supervisor verified the Debian quickstart and inheritance using a cloned checkout in a temporary Docker volume, including `make shell`, `make down`, `make up`, persistent home, the read-only sample mount, and the actual `jq` query output (`Notebook` and `Pencil`).
