# devenv-template

Independent Copier development-template repository. Source extraction and
inherited notices are recorded in PROVENANCE.json. General tools, optional
personal setup and optional skills have separate repositories and fixed imports.
No license or publication address is invented. The original source tree remains
unchanged; the relevant inherited tests and replacements for removed editor/default-socket
behavior exercise the shared Compose contract.

```sh
make check
make generate NAME=my-project REF=v0.1.0 OUT=/existing/parent/new-project
make generate NAME=my-alpine REF=v0.1.0 VARIANT=alpine OUT=/existing/parent/new-alpine
make generate NAME=my-custom REF=v0.1.0 VARIANT=custom CUSTOM_IMAGE=alpine:3.22 OUT=/existing/parent/new-custom
make release NAME=my-project REF=v0.1.0 OUT=/existing/parent/new-bundle
```

Generation/release use a separate containerized pinned Copier 9.19.1 toolchain.
NAME/REF/OUT are required; REF must name an explicit stable tag. SOURCE overrides
the current checkout. Outputs are validated before writing; releases include a
normalized archive, manifest and SHA256 inventory. There is no automatic push.
If using this repository before its independently reviewed release tag exists,
only isolated test-fixture tags are used; a moving development branch is not a
release. `make check` runs the local tests inside the containerized toolchain.
Direct development alternative: install requirements-dev.txt in a disposable
venv and run `python -m unittest discover -s tests -t . -v`.

Standard variants include the already materialized, revision-locked public tools
recipe under template/.vendor/tools. Thus output builds do not require adjacent
source checkouts. Custom imports no default toolchain. Public Docker/npm/OS
packages still download during first build; mirror snapshots are not promised.

Choose extra versioned components via COMPONENTS=/absolute/selections.json. The
JSON array contains `{kind,name,source,ref}` per tools/personal/skill selection;
refs are full commits or stable release tags. Local development needs no push
or registry. With containerized generation, set COMPONENT_ROOT to the explicit
common parent of local sources (readonly mount); COMPONENTS is mounted readonly.
Remote sources use Git's normal authentication; do not embed credentials in URLs.
The Python tools/template-release.py entry accepts the same `--components` file
and `--custom-build` option. Personal supports Debian only. All selections are
resolved into a temporary project before requested output is changed.

Integration interface 1 admits complete skill packages with explicit file
allowlists, per-variant build packages, dev environment fragments, commands and
docker-host capability. An imported script never depends on an old-root adapter.
Read the generated README for terminal lifecycle, Home/UID, secrets, ownership,
custom images and explicit component updates. template-update stays in this repo.
Two template states plus a separate skill revision are covered by update fixtures.
Operator VM, actual client delegation/transport and special sandbox acceptance
remain distinct checks; local fixtures never stand in for those live results.
