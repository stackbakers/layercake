# Aufträge, Entscheidungen und Berichte

Aufträge folgen `contracts/task.schema.json`, Berichte `contracts/report.schema.json`,
Supervisorentscheidungen `contracts/decision.schema.json`. `run_id`, `role` und
`base_snapshot` setzt der Runner für jeden Aufruf neu. `snapshot` im Bericht bezeichnet
immer diesen untersuchten Ausgangsstand. Der Runner berechnet den Ergebnisstand selbst.
`changed_files` muss genau die tatsächlichen Änderungen in der Arbeitskopie aufzählen.
Jedes Akzeptanzkriterium benötigt im Review einen `acceptance`-Eintrag mit Beleg.

Große Aufrufkontexte werden vollständig in einer privaten `invocation-context.json`
im Worker-Home bereitgestellt. Der Prompt nennt deren erreichbaren Pfad (im
Sandboxmodus `/tmp/delivery-home/invocation-context.json`). Worker lesen daraus
zuerst `task`, `schema` und `brief` und untersuchen `evidence` gezielt mit
Dateitools. Diff und Manifeste werden dabei nicht abgeschnitten. Kleine Kontexte
bleiben direkt im Prompt; übergroße Rollenprompts werden vor der Aufrufreservierung
abgewiesen.

Bei einem Harnessfehler enthält die Fehlermeldung den relativen Pfad einer privaten
`homes/.../native-failure.json` im Run-Verzeichnis. Diese Datei bewahrt stdout und
stderr mit Dateimodus `0600`; sie kann Zugangsdaten oder Repositoryinhalte enthalten.
Öffentliche Ereignisse und Fehlermeldungen enthalten keine nativen Fehlertexte.
Die Diagnose gezielt auswerten und keine Rohlogs veröffentlichen.

Eingangsaufträge und Arbeitspakete haben `role: implementer`, mindestens ein Kriterium
und einen vorhandenen Schreibbereich (für neue Dateien das Elternverzeichnis).
Abhängigkeiten verweisen auf vorherige oder bereits abgeschlossene Pakete. Kriterien
werden beim Split aufgeteilt, niemals abgeschwächt; Nichtziele bleiben erhalten.

Eine typische Fortsetzungsentscheidung:

```json
{
  "action": "continue",
  "snapshot": "SNAPSHOT-AUS-STATUS",
  "reason": "Kontextlücke: bestehende Parserfunktion in src/parser.py verwenden; Regression für leere Eingabe ergänzen."
}
```

`plan` enthält vollständige `packages`. `diagnose` enthält eine eng begrenzte Frage
in `reason`, optional `resource`. Danach gibt der Runner die Diagnose zurück und
wartet auf eine neue Entscheidung. `reject_findings` enthält `resolutions` mit
`id` und `evidence`. Danach erfolgt ein unabhängiger Reviewaufruf, keine direkte Freigabe.
`block` beendet die automatische Arbeit mit einem benannten Blocker.

Teure Ausnahme: zusätzlich `resource` sowie `exception` mit `blocker`, `alternatives`,
`goal`, `write_scope`, `max_minutes`, `return_to_economy: true`. Sie gilt für genau
einen Aufruf; normale Folgeaufträge verwenden wieder die günstige Auswahl.
Soft-Limits können über `soft_limits.regular` und `soft_limits.escalated` innerhalb
der unveränderlichen harten Run-Grenzen angehoben werden.

Finale Reviewer bekommen zuerst Originalanforderungen, Basis-/Istmanifest und
beobachtete Prüfungen. Frühere Implementiererurteile werden nicht als Freigabegrund
mitgeschickt. Jede finale Reparatur benötigt ein neues unabhängiges Review.

## Version negotiation

Persisted runs use `state_version: 2`. Unversioned and explicit version-1 states
are normalized in memory without changing authority, counters, retained imports,
workspaces, execution mode or measurement gaps. Unknown versions are rejected
before provider execution; opening an old state does not overwrite its file.

Unversioned/version-1 decisions keep the existing full task format. Compact
version-2 decisions use `contracts/decision-v2.schema.json`: packages reference
`obligation_ids` and contain goals, supplemental `success_conditions`, dependencies
and narrowed scope. Run IDs, invocation role and snapshot task metadata belong to
the runner. Only `plan` accepts packages. Context version 2 has a separate
`assignment`, `plan`, eligible `resources`, `remaining` limits and `diagnostics`.
These schemas are versioned independently of the repository configuration schema.

The run freezes complete OpenSpec source documents and indexes task entries,
requirement headings and scenarios. Unrecognized document structure retains a
whole-document obligation; an index is navigation and coverage metadata, not a
proof that a requirement is met. Checkbox-status-only edits retain obligation
identity but remain ordinary candidate source edits for check/review purposes.
Semantic changes to frozen requirements invalidate previous approval/checks and
stop preflight for explicit assignment reconciliation, before provider work.

Supervisor context keeps the immutable implementation assignment separate from
read-only invocation permissions. It includes the current plan, original
obligation IDs, eligible registered resource IDs/roles, limits, usage, remaining
capacity, final reserve and diagnostics. Complete frozen documents are reachable
through `assignment.complete_source`. Contexts over 64 KiB are referenced through
the private invocation context file; no source content is silently discarded.
Decision roles undergo the same source-manifest immutability check as reviewers.

## Private process evidence

Attempt evidence can stream stdout/stderr independently of bounded in-memory
parser output into `evidence/<attempt-id>/`. Directories use 0700, files 0600.
The manifest binds hashes, execution outcome, timing and caller-supplied source
identity. Stream output is limited to 64 MiB per attempt and 1 GiB per run;
capacity/storage errors stop the attempt and preserve its available diagnostics.
Timeout and interruption records remain explicitly incomplete. No active run
evidence is evicted automatically. Raw stream files are private diagnostic data.

Checks may declare `reports: ["relative/path"]`. Every declared report is required;
regular files/directories are copied before disposable workspace cleanup,
including interruption. Symlinks, special files, missing reports, paths outside
the source and capacity/storage failures leave incomplete evidence and cannot
qualify as passed. Reports have a 128 MiB attempt limit within the run cap.
Rejected model results, normalized decisions and validation failures remain
private even when their source workspace is removed.

## Control failure classification

Retry eligibility uses typed categories, not arbitrary exception prose.
`invalid-decision` is a supervisor schema/semantic failure; `output-cutoff` is an
execution output limit or recognized provider output-limit code;
`transient-provider` recognizes structured rate-limit, overload, server,
connection and timeout codes. Unknown provider errors, authentication, unsupported
contracts/flags, configuration and permission errors remain permanent blockers.
Contract schemas are checked locally before model reservation. A provider error
without a recognized structured cause is retained privately for diagnosis rather
than retried blindly or assigned to a stronger model.

Detached supervision corrects eligible failures within `recovery.per_boundary`
(default two additional attempts) and `recovery.max_total` (default eight).
Boundary identity includes next phase, package and source snapshot. Attempts and
causes persist across resume and remain inside the ordinary call/time/cost
budget. A corrected request includes the exact validation error and compact
contract, starts in fresh context, and never switches execution mode or models.
Transient retries use bounded backoff. Exhaustion is a terminal failed outcome,
not a new budget or a request for an outer supervising model.

Writer protocol recovery preserves `writer_candidate` with its source, original
assignment, snapshot and manifest. A malformed report can be repaired through a
bounded read-only invocation using the implementer's registered resource; this is
report correction, not independent approval. It cannot change candidate files.
Scope, manifest, source identity and import checks remain mandatory before edits
are imported. Interrupted imports reconcile only saved before/after identities,
apply missing entries once, and refuse conflicting user edits or live owners.
Legacy imports lacking these identities remain preserved and blocked for explicit
reconciliation. No replacement writer discards unvalidated retained work.

Final budget capacity includes optional `budget.final_supervisor_calls` above the
legacy `1 + 2 * final_repair_max` minimum and `final_check_minutes` within the time
reserve. The autonomous profile allocates two supervisor calls and the configured
required-check timeout capacity. Explicit final-repair increases recompute the
coupled call reserve atomically; insufficient total limits remain an error.
Earlier attached usage gaps survive mode changes. Partial writer reports return
remaining work to the configured supervisor instead of qualifying a package.


### Worker recovery and explicit prompt adoption

The runner keeps its private umask; worker and check processes receive a child-only
0022 umask so regeneration does not silently change ordinary source permissions.
Private homes and evidence remain protected by their explicit private paths/modes.
Writer snapshot-identity and changed-file-report errors receive bounded read-only
report correction only after applicable source, scope and immutability guards.
New Git-ignored regular artifacts are excluded from candidate/import comparison;
existing files, nonignored additions and links remain strict. Legacy saved candidate
manifests use the same classification without modifying retained source files.
An explicit `resume --use-current-config` also adopts the current role prompts,
backs up previous prompts privately and invalidates affected planning/evidence.
Resume without that flag preserves the saved prompts and configuration.
