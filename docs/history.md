# Repository history

This repository was rebuilt from a full independent clone of `template.orig`. Original commit IDs, authors and parent relationships are retained. Merge commits connect the previous product history and all additional source main branches. The merge result preserves the previous product tree exactly.

## Imported sources

- `template.orig`: `a8c609aace2bd63e9e6fdbc10a69ba0d2d1c790b`; import remote `source-template.orig`.

Previous product HEAD: `a90c5a98efcc49bb7540b446c995aef201c42731`.

Source release tags use `source/<repository>/<tag>`. Other original references (branches, remote-tracking refs, stash and checkpoints) use `archive/<repository>/<original-ref-without-refs/>` tags. Reflog-only commits are protected by `archive/<repository>/reflog/<commit>` tags. These archive tags are recovery references, not product releases; normal clones retain them. Previously unreferenced commit objects are protected by `archive/<repository>/unreferenced/<commit>` tags. Existing product tags are unchanged. No source commits were rewritten or filtered.

The relative `source-*` remotes identify the import origins. Once those directories are removed, fetching those remotes naturally stops working; local history, builds and clones remain independent. No alternates or shared object store are used. When publishing, push the intended product branches and all historical tags; a plain branch-only push does not publish auxiliary history. A mirror preserves all refs.

Old paths remain in original commits. Use `git log --full-history --all -- <old-path>` or `git show <original-commit>:<old-path>` to inspect them; automatic rename following across the extraction merge is not guaranteed.

The provision-vm skill moved into the template. The merge parent from
agent-skills retains the original skill commits. The commit, delegation, and Telegram
workflows remain available from agent-skills.
