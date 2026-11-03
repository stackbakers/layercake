# Verification and retention integration evidence

Change: `optimize-delegate-change-verification-and-retention`.
Observation date: 2026-11-03. Runner run: `eb3df1329b244bd888ca4941d9373d0b`.
Current assigned repair base snapshot: `e13cbd929e214706b679807ed8a4335055a9385bb44c303e5787a55bf1b3ad06`.
Earlier assigned repair base: `1483f875b225e4e951b9d9ca0b5a425cc412edaddfd913d5164586d6bb2fcd49`.
Earlier integration base: `646ccfd45add0a191f5b084772d4d4d466814d3f2e4b7c1989ee4461bf87bc10`.

## Scope and status

This report records observed fixture results and existing independent runner
reviews. It does not authorize acceptance of a changed candidate using an earlier
snapshot's evidence. The repair updates resume cleanup scheduling and passes the
complete measured input manifest to the broker; focused regressions cover both
boundaries without adding an external broker adapter.

- **5.1 complete:** the scenarios below ran successfully with exact execution counts.
- **5.2 partial:** independent component reviews cover all requested areas and
  report resolved findings. The subsequent integration review found two additional
  defects; both are corrected with regression tests as detailed below. The runner
  must independently review this repaired candidate.
- **5.3 partial:** the documented suite passed with 409 tests on the repair base
  snapshot. Local checks passed, but the runner's suite on the finished candidate is
  outstanding. Final diff and documentation checks do not replace that execution.

Keep 5.2 and 5.3 unchecked until their remaining runner evidence exists. Any later
source checkbox, documentation or evidence-link edit changes the candidate and
requires evidence for that new manifest. Completion evidence belongs in private
runtime metadata; no planning-directory or bookkeeping exemption is implied.

## Scenario-to-result mapping

`gate_invocations` counts actual `final_verify` check launches. It does not count
`package` or `pre_final_review` launches, and counts checks rather than abstract
gate packages. Total check launches below include all phases; reused receipts add
no launches. Each row describes its own isolated fixture, not a shared live run.
All listed scenarios passed in the focused runs recorded below.

Verification fixtures live in
[`tests/test_agent_delivery_verification.py`](../../../../tests/test_agent_delivery_verification.py),
class `VerificationTests`.

| Scenario | Test method | Final gate launches | Total check launches | Observed result |
| --- | --- | ---: | ---: | --- |
| Clean optimized success | `test_optimized_clean_candidate_has_one_gate` | 1 | 1 | PASSED; one published check attempt; implementer, reviewer and final reviewer calls only |
| Review repair before gate | `test_review_repairs_before_any_gate` | 1 | 1 | PASSED after implementer/reviewer repair cycle before final review and gate |
| Failed gate and source repair | `test_gate_failure_source_repair_requires_review_and_new_gate` | 2 | 2 | Failed first execution; repaired candidate reviewed and second execution passes |
| Unchanged eligible resume | `test_resume_reuses_intact_same_run_receipt_and_records_origin` | 1 | 1 | Fresh Runner loads SQLite state; one reuse with origin, no second execution |
| Checkbox and evidence-link invalidation | `test_checkbox_and_evidence_link_edits_execute_new_gates_after_resume` | 3 | 3 | Initial execution plus one after each edit; zero reuse |
| Gate mutates input | `test_gate_input_mutation_refuses_success` | 1 | 1 | Check is failed despite subprocess exit success |
| Broker consumes declared ignored input, reuse disabled | `test_broker_manifest_binds_declared_ignored_inputs_with_reuse_disabled` | 2 | 2 | Validating broker checks bytes, manifest and request digest; both executions pass; zero reuse |
| Broker mutates declared input or returns stale receipt | `test_broker_declared_input_mutation_and_stale_receipt_cannot_pass` | 1 per isolated subtest | 1 per isolated subtest | Both failed as required; original input unchanged |
| Declared input changes after review | `test_declared_ignored_input_edit_after_review_requires_new_review` | 0 | 0 | Candidate rejected before gate launch |
| Legacy explicit phases | `test_legacy_and_explicit_fresh_phases_are_preserved` | 1 | 3 | Executes package, pre-final-review and final-verify phases; schedule remains legacy |
| Crash before check-publication commit | `test_gate_publication_crash_before_commit_retains_uncertain_execution` | 1 | 1 | SQLite exposes no check success or receipt; reconciliation protects uncertain attempt and files |
| Crash after check-publication commit | `test_gate_publication_crash_after_commit_resumes_without_duplicate_gate` | 1 | 1 | Complete receipt survives diagnostic-export failure; resume reuses it; one attempt remains |

Storage and retention fixtures live in
[`tests/test_agent_delivery_sqlite.py`](../../../../tests/test_agent_delivery_sqlite.py)
and [`tests/test_agent_delivery_retention.py`](../../../../tests/test_agent_delivery_retention.py).

| Scenario | Class and test method | Final gate launches | Total check launches | Observed result |
| --- | --- | ---: | ---: | --- |
| Legacy backend authority | `SQLiteTests.test_legacy_json_keeps_schedule_counters_and_no_marker` | 0 | 0 | Original JSON counters and schedule retained without SQLite import |
| Interrupted cleanup | `RetentionTests.test_interrupted_deletion_recovers_idempotently` | 0 | 0 | Pending intent makes run unavailable; same target recovered once; second recovery empty |
| Cleanup restores reserve | `RetentionTests.test_cleanup_can_restore_reserve_without_external_cache_deletion` | 0 | 0 | One sweep; measured free bytes restore reserve; external cache unchanged |
| Insufficient reserve and explicit resume | `RetentionCLITests.test_guarded_disk_pressure_deletes_once_and_explicit_retry_rechecks` | 0 | 0 | BLOCKED after exactly one sweep; explicit resume rechecks restored reserve before any worker/check launch |
| First CLI resume under pressure without a prior marker, then restored space | `RetentionCLITests.test_cli_first_pressure_resume_shares_one_sweep_across_lifecycle_boundaries` | 0 while blocked; 1 after restoration | 0 while blocked; 1 after restoration | Eight finalized old runs, MAX_SWEEP_RUNS=1: startup, handoff, continue and reserve share one sweep; each of two retries deletes exactly one run and persists that deletion; restored space reaches PASSED |
| Repeated CLI resume under persisted pressure, then restored space | `RetentionCLITests.test_cli_pressure_resume_bounds_sweep_and_persists_actual_deletions` | 0 while blocked; 1 after restoration | 0 while blocked; 1 after restoration | Same CLI/drive assertions with a previously persisted disk-pressure marker |
| Lifecycle cleanup already restored reserve | `RetentionTests.test_lifecycle_deletions_are_reported_when_reserve_is_already_restored` | 0 | 0 | Reserve check preserves the lifecycle sweep's complete deletion result without a second sweep |
| Identical config adoption on completed run | `VerificationTests.test_completed_cli_adopts_identical_config_preserving_completion` | 1 | 1 | Real CLI resume preserves completion.json and retention_finalized; reloaded state passes deterministic completion validation |
| Budget-only, repair-only and final-repair-only config adoption | `VerificationTests.test_completed_cli_budget_only_config_requires_revalidation`, `test_completed_cli_repair_only_config_requires_revalidation`, `test_completed_cli_final_repair_only_config_requires_revalidation` | 2 per isolated test after explicit continuation | 2 per isolated test | Adoption returns NEEDS_SUPERVISOR with old consumption/history intact and no completion/finalization; explicit continuation obtains new review and gate evidence; reloaded final state validates |
| Storage error during active check | `RetentionCLITests.test_active_check_storage_exhaustion_retains_run_and_does_not_sweep` | 0 | 1 | Package check reports evidence-storage-error; no sweep; unfinished run protected |

The SQLite class also exercises atomic rollback, idempotent publication, stale
revisions, unavailable/corrupt/schema-incompatible storage, export non-authority,
configuration rollback without budget rewind, consistent backup and storage errors.
The retention class exercises independent identical artifacts, hard links,
ownership/protection, deletion commit rejection, directory/symlink replacement,
read-only directories, real hot-journal recovery, lock conflicts and accounting.

## Earlier local checks actually executed

Run focused commands from the repository root. `PYTHONPATH=tests` makes the
existing fixture modules importable; no release-check selection is changed.

```sh
python3 -m unittest discover -s tests -p test_agent_delivery_verification.py -v
PYTHONPATH=tests python3 -m unittest test_agent_delivery_sqlite.SQLiteTests test_agent_delivery_retention.RetentionTests test_agent_delivery_retention.RetentionCLITests.test_guarded_disk_pressure_deletes_once_and_explicit_retry_rechecks test_agent_delivery_retention.RetentionCLITests.test_active_check_storage_exhaustion_retains_run_and_does_not_sweep -v
```

Observed: **48 tests passed** in 28.367s and **45 tests passed** in 6.137s,
respectively, without skips. After adding explicit count assertions to four
existing scenarios, those four tests were rerun: **4 passed** in 1.584s.
Those earlier local checks changed no production behavior or check requirements.

Captured local logs and SHA-256 (temporary session evidence, not portable links):

| Log | SHA-256 |
| --- | --- |
| `/tmp/acceptance-verification.log` | `8acb2c4baf6a9ae901601cdd2564d148a0fb317057ff5511ff7b6af3c52dffa2` |
| `/tmp/acceptance-storage.log` | `152feadcf74e8d1e1a64bacd75256d2f3c3f3a414d836bd66bd972303caf37a4` |
| `/tmp/acceptance-counts.log` | `267305954a30a15fa9236dfa7c53a8f8fadcf414576eb20aba39be5205ef3cc6` |

## Repair checks actually executed

```sh
PYTHONPATH=tests python3 -m unittest test_agent_delivery_verification.VerificationTests test_agent_delivery_retention.RetentionTests test_agent_delivery_retention.RetentionCLITests -v
PYTHONPATH=tests python3 -m unittest test_agent_delivery.DeliveryTests.test_broker_receipt_is_bound_to_check_snapshot_and_invocation test_agent_delivery.DeliveryTests.test_broker_rejects_missing_stale_replayed_failed_or_invalid_receipts test_agent_delivery.DeliveryTests.test_broker_cannot_validate_an_externally_changed_original test_agent_delivery.DeliveryTests.test_direct_mode_broker_receives_only_manifested_source -v
```

Observed: **91 tests passed** in 37.251s and **4 tests passed** in 0.963s,
respectively, without skips. These include the new real CLI/drive regression,
the validating broker fixtures, existing restored-space handling and the
earlier scenario coverage. No release-check selection or requirement changed.
After strengthening the receipt-validity assertions in the negative broker
regression, that method alone passed again: **1 test** in 0.361s.

| Local log | SHA-256 |
| --- | --- |
| `/tmp/acceptance-fixes-regression.log` | `31146833911a81d5eb3cc5f801ac3d70a8ef184636ec7e59994542b15a2dcf9b` |
| `/tmp/acceptance-fixes-broker.log` | `ee114be689b68974ca0d53ba6753f5bea04106da6f938c594d9b2c2fb32ef275` |
| `/tmp/acceptance-fixes-receipt-binding.log` | `121dc0a2310b80846bfb504678de421b44ecf92432710ab0ef7ef991febca8a3` |

At that repair step, `git diff --check` passed. Its diff was limited to the two
implementation boundaries, their regressions and this report. Frozen requirement
text and source task checkboxes were unchanged. No live infrastructure change was needed.

## Observed independent reviews

These are existing runner reports under
`<git-common-dir>/agent-delivery/runs/eb3df1329b244bd888ca4941d9373d0b/reports/`.
They were read during the earlier integration step; no new reviewer was started
by this implementer.

| Review report | Reviewed snapshot | Coverage and reported resolution |
| --- | --- | --- |
| `b4de6fad-a1cf-4b5b-8bb7-b423922849dd.json` | `080d00f86ca8f4d3ff3a53085db6e809da7007c7320ba636b3bba371a8c61198` | Backend authority, atomic state/receipt publication and budget recovery; persistence findings resolved |
| `26f7af0e-f9c1-4a44-9026-a01115347243.json` | `34085e9fb7e40ba5b57e84d6510083ca53a99fbfbf98bb915effe11546eb7787` | Scheduling, deterministic acceptance, all-phase binding, input/toolchain measurement and resume freshness; verification findings resolved |
| `7d590058-fe37-4027-a855-cad3b69974ba.json` | `646ccfd45add0a191f5b084772d4d4d466814d3f2e4b7c1989ee4461bf87bc10` | Transaction/file deletion boundaries and protections; hot-journal recovery, read-only deletion, duplicate pressure sweep and cancel/deletion race resolved |

Targeted regressions for the reported defects are retained in the corresponding
SQLite, verification and retention test modules. These component reviews concern
their recorded snapshots. They do not constitute an independent review of this
new integration diff or prove the entire assignment complete.

## Integration review findings and repairs

The observed acceptance review of repair base `1483f875b225e4e951b9d9ca0b5a425cc412edaddfd913d5164586d6bb2fcd49`
reported two blocking findings despite its successful 409-test suite:

- `RETENTION-DUPLICATE-PRESSURE-SWEEP`: the CLI swept before loading the
  persisted disk-pressure blocker, then allocation swept again. Resume now
  reconciles deletion intents, loads authoritative state, and skips the lifecycle
  sweep while that blocker exists. The allocation check performs the sole sweep
  and records its actual deletions. Recovery still precedes loading a possibly
  unavailable run. The CLI/drive regression above checks two successive blocked
  resumes and successful continuation after free space returns; only preflight
  and free-space readings are replaced, with bounded cleanup set to one run.
- `VERIFICATION-BROKER-DECLARED-INPUTS`: the copied source included declared
  ignored files, but the request manifest omitted them. The broker now receives
  the same extended manifest used for measurement, copying and check evidence.
  Its request snapshot and response binding include those bytes, even when
  reuse is disabled. The installed synthetic broker validates manifest hashes
  against actual source bytes and echoes the request binding; additional cases
  reject a stale response and a source-copy mutation. No external service ran.

These fixes resolved those implementation defects locally. Subsequent independent
integration reviews and runner suite evidence are recorded below; the newest
review found two further CLI boundary defects, addressed in the final repair.

## Final repair and observed acceptance evidence

Independent integration report `7804876d-f256-4e1a-996b-011f9e761645.json`
confirmed the earlier integration repairs on snapshot
`3dc7087a0ae84dbb2bf46ac2900ec277c762363b5b34c9aa65fe1ca5b605691b`.
The later independent report `ff19fb5f-b507-4461-afdf-0a12afb4e621.json`
tested twelve additional interfaces on that same snapshot and reported:

- `RESUME-CONFIG-STALE-COMPLETION`: completed-run resume excluded budget and
  repair settings from invalidation and removed completion/finalization even for
  identical adoption. Resume now compares the complete selected execution config
  and prompts before accepting completion. An identical selection passes the
  existing deterministic predicate and returns without changing completion or
  finalization. Every actual config change reopens supervision and review/check
  validation, preserving consumed counters and historical attempts. Four real CLI
  regressions cover identical, budget-only, repair-only and final-repair-only
  adoption; the latter three explicitly continue to a newly validated completion.
- `RETENTION-FIRST-PRESSURE-MULTIPLE-SWEEPS`: startup, handoff and continue
  transitions could each sweep before the first reserve failure. A shared
  allocation boundary now owns one sweep and its full deletion result across
  startup/resume, lifecycle transitions and reserve checks. It resets only after
  a successful reserve check, never per transition. The disk-pressure diagnostic
  persists the actual deletion list, including a sweep performed before reserve
  measurement; successful reserve diagnostics also retain earlier deletions.
  The CLI regression covers the exact first-pressure path without a marker,
  repeated persisted pressure and successful continuation after space returns.

Local checks executed during this final repair:

```sh
PYTHONPATH=tests python3 -m unittest test_agent_delivery_verification.VerificationTests test_agent_delivery_retention.RetentionTests test_agent_delivery_retention.RetentionCLITests -v
```

Observed: **96 tests passed** in 44.967s, without skips. The subsequent focused
boundary selection passed **13 tests** in 11.698s, including the final cleanup-result
plumbing, restored-space diagnostic and existing startup/legacy-resume fixtures.
After retaining the original startup hook ordering for cancelled/legacy resumes,
the six affected resume fixtures passed again in 5.565s. `git diff --check` and
`openspec validate optimize-delegate-change-verification-and-retention --strict`
also passed. No gate selection or obligation changed.

The first six-test development
run exposed an invalid fixture reservation when increasing final_repair_max;
the fixture now reserves sufficient calls before its original completion, so the
test changes only that repair setting and retains all production validation.
An initial boundary run passed ten cases but rejected three existing synthetic CLI
fixtures because this worker inherited AGENT_DELIVERY_WORKER. Those three passed
in 1.745s with that variable removed only from the test process environment; the
complete 13-case rerun used the same isolated environment. Production recursion
protection was unchanged, and no real worker/provider was launched.

The final boundary selection consists of the four `test_completed_cli_*config*`
tests, both `test_cli_*pressure_resume*` tests, the guarded pressure/retry test,
the three reserve/deletion-result tests, and the existing
`DeliveryTests.test_run_config_file_can_approve_inherited_broker`,
`test_resume_external_edit_invalidates_passed_preserves_budget` and
`test_resume_review_interrupt_does_not_restart_writer` fixtures. Commands use
`env -u AGENT_DELIVERY_WORKER PYTHONPATH=tests python3 -m unittest <test names> -v`.

| Local log | SHA-256 |
| --- | --- |
| `/tmp/final-repair-components.log` | `86a1c197113ec29e14df7b0926eb8d2ea802a8e3f388cdb48feaf4d0cb2e7fb4` |
| `/tmp/final-repair-boundaries-clean.log` | `eca6b8f671ea093f0f565cbf3674a693a9bb34ab605a86718fb846cdb3ca4c9d` |
| `/tmp/final-repair-resume-hooks.log` | `ac86ff7f23fdd819b3080b107f46fabdbf5893bbb818438994eb5748b2df9aa9` |

Tasks 5.2 and 5.3 are checked based on the actually completed independent component
and integration reviews, observed 412-test runner suite, and targeted resolution
of their remaining findings, as instructed for this final repair. Checkboxes were
updated before final boundary checks. They do not declare a future runner result:
the runner must execute its mandatory suite on the new candidate and obtain a
fresh independent final review. Overall acceptance remains pending those checks.

## Third authorized repair: symlinks, adopted checks and live status

The supplied independent review of base
`e13cbd929e214706b679807ed8a4335055a9385bb44c303e5787a55bf1b3ad06`
reports 421 passing runner tests and three additional failing probes. Those
historical results do not validate this repaired candidate. The three findings
are addressed at their existing interfaces:

- `VERIFICATION-UNMEASURED-SYMLINK-TARGET`: any source-manifest symlink now
  produces the conservative `unmeasured-symlink` reuse miss. No target resolver or
  cache framework was added. Final validation recomputes this predicate, rejecting
  old non-null execution identities and reused receipts that bound only link text.
- `CONFIG-ADOPTION-ORPHANED-CHECK-EVIDENCE`: current completion coverage selects
  only currently configured check IDs and phases. Empty phase execution also
  clears obsolete active bindings. Unknown IDs remain historical and cannot fill
  current required obligations. Immutable SQLite attempts, receipts and consumed
  budgets are retained; no historical outcome is deleted or reset.
- `STATUS-LOCK-HIDES-LIVE-PROGRESS`: the existing five-second progress publisher
  also writes atomically to `<git-common-dir>/agent-delivery/progress/<run>.json`.
  This advisory metadata lives outside whole-run deletion targets and is counted
  as protected metadata by existing accounting. Status accepts it only for the
  requested run and the live authoritative runner process identity. It exposes
  current elapsed time, output time, role/check and counters without opening run
  artifacts. Artifact inventory/outcome access and maintenance still require the
  same nonblocking repository lock. The existing run-local progress file remains
  available to legacy readers under that lock. Progress never authorizes success,
  receipt reuse, recovery or deletion.

| Scenario | Regression | Gate executions / reuses | Observed behavior |
| --- | --- | --- | --- |
| Direct absolute link into ignored `.local/input`, target changes good to bad | `test_direct_absolute_link_to_ignored_input_never_reuses_changed_target` | 2 / 0 | Actual second execution fails; no reused success |
| Old symlink execution identity and reused receipt | `test_completion_rejects_pre_fix_symlink_identity_and_receipt` | 2 / 1 historical reuse | Old completion identity rejected; next execution fails |
| Real ignored config file removes focused/package; CLI adoption and explicit continue | `test_completed_cli_config_removes_focused_check_and_continues_with_history` | 2 / 0 | PASSED with current gate evidence only; old attempts and consumed counters retained |
| Empty package phase and unknown historical check ID | `test_empty_phase_clears_obsolete_bindings_and_unknown_ids_are_historical` | 1 / 0 | No StopIteration; obsolete active bindings cleared without rewriting history |
| Living output-producing gate, simulated 65 additional seconds, held repository lock | `test_status_reads_live_gate_metadata_while_artifacts_and_maintenance_are_busy` | 1 / 0 | CLI status exposes current check, output time and elapsed time; artifact access and maintenance report busy; wrong-run/stale-owner metadata rejected |
| Active reviewer metadata under held repository lock | `test_status_live_metadata_preserves_active_role` | 0 / 0 | CLI status exposes reviewer role, output time and current elapsed time |

The direct fixtures stub only snapshot Git preparation, so no fixture commit is
created. The living-gate fixture uses a real subprocess and advances the accounting
clock; it explicitly publishes using the same method as the five-second thread,
without waiting 65 wall-clock seconds. No provider or live service is used.

Local checks actually executed for this repair:

```sh
env -u AGENT_DELIVERY_WORKER PYTHONPATH=tests python3 -m unittest test_agent_delivery_verification.VerificationTests test_agent_delivery_sqlite.SQLiteTests test_agent_delivery_retention.RetentionTests test_agent_delivery_retention.RetentionCLITests -v
openspec validate optimize-delegate-change-verification-and-retention --strict
git diff --check
```

Observed: **125 tests passed** in 52.466s, without skips, including all six new
regressions. Strict OpenSpec validation and the final whitespace/diff check passed.
The local component selection includes existing legacy execution, freshness,
configuration rollback, transaction/publication and deletion-protection scenarios.
It is not a run of the configured full `unittest` gate.

| Local log | SHA-256 |
| --- | --- |
| `/tmp/third-repair-components.log` | `4667d554a471335790c6eff435aa1f48f02969a278f1cb870ffed42789de2a1d` |
| `/tmp/third-repair-openspec.log` | `121bb735132226121fba8a3a267536be0e75326c6627a7a6b4a71f99dc912d04` |

The first six-test development run passed five scenarios and exposed an incorrect
fixture expectation for maintenance's documented busy exit code (5). The fixture
now asserts that unchanged behavior. No production check or requirement changed.

The full `unittest` gate and fresh independent completion review remain owned by
the runner. Overall change acceptance is **partial** until those mandatory results
exist for the final candidate. The authorized implementation repair and its focused
checks are complete. No future check result is claimed.

## Documented regression suite and limitations

The documented template suite is `python3 -m unittest discover -s tests -v`.
Observed runner evidence `9aeb6201-0589-44df-b5bf-ec5eb51ce3ef/manifest.json`
binds that earlier check to the earlier integration base: exit 0, **406 tests passed** in
101.553s, complete untruncated capture. Both stream hashes were verified:

- stdout: `77f78b35a09c44cc527b7ef480bc32a1e46ea6e290aaed73af1ae09d724aaeb5`
- stderr: `2cccf5f15ddbe97313fe7e70f79046f2e10516944045d08d90a64a2d0217a79a`

Newly inspected runner evidence
`7213fcb9-fc5d-4d90-8629-2758955b4bc0/manifest.json` binds `unittest` to repair base
`1483f875b225e4e951b9d9ca0b5a425cc412edaddfd913d5164586d6bb2fcd49`: exit 0,
**409 tests passed** in 103.062s (capture duration 104.223s), complete untruncated
capture. Both stream hashes were independently checked during this repair:

- stdout: `77f78b35a09c44cc527b7ef480bc32a1e46ea6e290aaed73af1ae09d724aaeb5`
- stderr: `90d55ef8a88cb767e5c6c86c97793098e807e6bda8cefe9cb92fcdcdd5605380`

Observed final-repair base evidence
`c708cb81-131a-40fc-9fdc-fdf10ecc529b/manifest.json` binds `unittest` to
`3dc7087a0ae84dbb2bf46ac2900ec277c762363b5b34c9aa65fe1ca5b605691b`: exit 0,
**412 tests passed** in 104.355s (capture duration 105.027s), complete untruncated
capture. Both stream hashes were independently checked during this final repair:

- stdout: `77f78b35a09c44cc527b7ef480bc32a1e46ea6e290aaed73af1ae09d724aaeb5`
- stderr: `11f72b1b8569cd87027dc2ae2788f0a739f439519a1b5146e8fa5f1295d63b73`

The implementer did **not** rerun the full suite. The runner owns the mandatory
finished-candidate suite and independent reviews. These observed earlier suite
results are historical evidence, not proof of the changed source inputs. Earlier focused regressions were
initially red while reproducing the defects; temporary broker-fixture quoting
and digest errors were corrected before final verification. Final local results
are recorded above; these development failures are not outstanding regressions.

Fixtures use synthetic workers and a sandbox double. Publication crashes are
injected at real SQLite publication boundaries; retention tests also create real
hot rollback journals. Space pressure uses controlled free-space readings and
evidence-write failures, without filling a host filesystem. These checks do not
establish power-loss durability, live provider behavior, real sandbox availability
or application-specific correctness. No application release gate, live migration,
shared-cache framework, external maintenance adapter, privileged action or live
infrastructure change was performed or required.

Next required action: the runner runs its configured `unittest` check on the new
candidate and obtains a fresh independent final review; record those results
against their actual snapshot before claiming full-change acceptance. No future
PASSED result is claimed by this implementation report.
