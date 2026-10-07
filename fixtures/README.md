# Fixtures

Two kinds of test inputs exist for mdma planning.

## Synthetic fixtures (in repository)

`fixtures/sample-plan/` documents the tree used by
`tests/test_docs_sample.py` to verify the sample plan in
`docs/mdma-cli.md`. The files are tiny text files whose *names* carry the
classification (extension registry) and whose capture times come from an
explicit device override in `fixtures/sample-plan/config.toml`, so the
sample is deterministic without camera metadata:

```
sample/
  DCIM/100MSDCF/DSC01234.ARW
  DCIM/100MSDCF/DSC01234.JPG
  DCIM/100MSDCF/DSC01234.ARW.xmp
  MISC/THM/DSC01234.SRT
  README.TXT
```

Other tests build similar synthetic trees in temporary directories for
missing dates, grouping, malformed metadata, unusual names, symlinks and
unreadable directories.

These synthetic inputs exercise planning logic. They are **not** camera
acceptance: unit tests that stub the `exiftool` executable verify the
integration and parsing layer only, and no test presents mocked ExifTool
output as evidence of camera conformance.

`tests/test_real_exiftool.py` additionally runs the **real** ExifTool
executable (when installed) against a generated 2x2 JPEG whose EXIF is
written by ExifTool itself. This verifies actual ExifTool output end to end
(tag provenance, offset handling, metadata-failure fallback) but is still
not camera acceptance: the image is generated, not camera material.

## Real-camera fixtures (not in repository)

Redistributable RAW/video fixtures are not included in this change, so
camera acceptance is explicitly **not covered** here. To run planning
against private camera material, set:

```
MDMA_PRIVATE_FIXTURES=/path/to/private/fixtures
```

Tests that use real ExifTool output skip themselves when either ExifTool or
the private fixture path is unavailable, and they record that skip instead
of fabricating results. Camera coverage added this way must document the
camera model and the concrete fixture files it was verified with.
