# agent-delivery

Rollenbasierte Implementierung mit Codex, Claude Code und DeepSeek Harness.
Skillname: delegate-change. Python 3 mit python3-jsonschema, Git, Linux und eine
funktionsfähige Bubblewrap-Isolation werden benötigt. help benötigt weder Git noch
Konfiguration, Credentials oder einen Modellaufruf. --help und -h funktionieren bei
jedem Befehl; help TOPIC zeigt diese gemeinsame statische Referenz.

## Befehle

    agent-delivery help [topic]
    agent-delivery config
    agent-delivery config show [--json]
    agent-delivery config set budget.max_calls 30
    agent-delivery config validate
    agent-delivery config reset [--yes]
    agent-delivery config --file /privater/pfad/config.json --accept-defaults
    agent-delivery doctor
    python3 /opt/agent-tools/sandbox-smoke.py
    agent-delivery doctor --live --resource ID --accept-cost
    agent-delivery run --task-file task.json
    agent-delivery run --change change-id
    agent-delivery status [run-id]
    agent-delivery resume run-id --decision /privater/pfad/decision.json
    agent-delivery resume run-id --use-current-config
    agent-delivery cancel run-id

run akzeptiert alternativ --config-file DATEI --accept-defaults zur ausdrücklich
bestätigten Erstkonfiguration. --change und --task-file schließen sich aus. Bare-Repos
werden nicht unterstützt. Worker dürfen keine rekursiven CLI-Läufe starten.

## Erstkonfiguration und Ressourcen

Der TTY-Wizard zeigt vier Gruppen: Ressourcen/Rollen, Autonomie/Reviews, Budgets und
Projektprüfungen. Jeder JSON-Wert ist vollständig sichtbar und editierbar. Enter
übernimmt einen Vorschlag, erst das abschließende „ja“ speichert die Zustimmung.
Ohne TTY: CONFIG_REQUIRED (Exit 3), kein Warten auf stdin. In Agentensitzungen stellt
der Supervisor diese Fragen und importiert erst nach Zustimmung eine explizite Datei.
Beispielregister: config/resources.example.json. Die Modell-IDs sind absichtlich null.

Erforderliche Ressourcen: enabled, konkrete model_id, unterstützte Rolle, passender
Harness und availability=ready nach expliziter Prüfung. Ein Beispielname beweist weder
Zugriff noch Eignung. doctor prüft lokal Versionen, Flags und Credentials; „present“
ist keine Bestätigung durch den Provider. Die Sandboxdiagnose nennt aktive
Hostschutzschichten und prüft beide Produktionspolicies. Fehlt die Isolation,
liefert doctor Exit 4. Details: references/harnesses.md. Der separat autorisierte Live-Smoke prüft
Modellauflösung und Bericht in maximal einem 60-Sekunden-Aufruf. Verfügbarkeitsfehler
stoppen vor Änderungen am Original. API-Schlüssel gehören ausschließlich in die
vorgesehene Laufzeitumgebung/Anmeldung, niemals in Konfigurationsdateien.

## Persistenz und Merge

Defaults < .agent-delivery/config.json (Projektpolicy); begrenzte lokale Daten aus
.agent-delivery/config.local.json ergänzen Zustimmung und Verfügbarkeit. Objekte werden rekursiv zusammengeführt, Arrays ersetzt,
null bleibt explizit. Unbekannte Schlüssel/Typen werden abgelehnt. show nennt Herkunft
je Feld. Teamdateien können configured niemals wirksam bestätigen. Klone starten
unkonfiguriert; Worktrees benötigen eigene Zustimmung und teilen den Laufzeit-Lock. Lokale Daten werden nicht exportiert.
Schema-Version 1; unbekannte Versionen werden mit Fehler abgelehnt und müssen explizit
migriert werden. Beschädigte Dateien werden nicht automatisch zurückgesetzt.

config set ändert bekannte Werte typgeprüft und atomar. Aktive Läufe behalten ihren
Konfigurationssnapshot. resume --use-current-config übernimmt bewusst die aktuelle
Konfiguration mit Neuplanung, bewahrt aber sämtliche Verbrauchszähler. reset benötigt
Bestätigung und erhält alle Laufdaten.

## Defaults und Budgets

Attached Supervisor; cost_first; maximal 2 Agenten, 1 Schreiber (Runner führt Version 1
bewusst sequenziell aus). Reguläre Reparaturen soft 3/hard 10, eskalierte 2/5,
maximal 15 insgesamt. Stillstand nach 2 Versuchen verlangt Diagnose/Neuplanung.
Teure Implementierung nur begründet, 1 Aufruf, maximal 10 Minuten. Finale Reparatur
maximal 1 mit unabhängigem Re-Review. 24 Aufrufe, 120 aktive Minuten, 15 Minuten je
Aufruf; Abschlussreserve 3 Aufrufe/20 Minuten. Defaults sind Heuristiken, keine Benchmarks.
Vollständige aktuelle Werte: config show --json.

Jeder Worker, Review und Spezialist verbraucht Aufrufbudget;
nur schreibende Folgeaufträge nach Befunden verbrauchen Reparaturbudget. Finale und
teure Reparaturen verbrauchen zusätzlich ihre eigenen Grenzen. Split/Replan/Resume
setzen nichts zurück. Pausen zählen nicht als aktive Laufzeit. Bei abruptem Prozessverlust
wird die letzte unbestätigte Aufrufdauer konservativ belastet.

calls_and_time ist Standard. estimated_cost benötigt Preise gleicher Währung,
max_cost und final_reserve_cost. Fehlende Kosten sind unbekannt, nicht null Euro;
weitere Aufrufe werden bei unbekanntem Verbrauch im Geldmodus blockiert. Schätzungen
können überschritten werden. strict_cost wird bei diesen Adaptern abgelehnt: keine
nachweislich vollständige harte Providerobergrenze; attached Nutzung ist zusätzlich
außerhalb der Messung. Kein stilles Downgrade. Zeitlimits begrenzen auch interne
Toolschleifen; die unterstützten Headless-CLIs bieten keinen einheitlichen Turn-Zähler.

## Prüfungen, Isolation und Resume

### Infrastrukturprüfungen über einen Broker

Standard bleibt `executor: "sandbox"` (auch bei fehlendem Feld). Für einen Check,
der einen separat isolierten Docker-/CI-Executor benötigt, kann der Betreiber
`executor: "broker"` wählen. Dazu ist `verification.broker` mit absolutem
`program` außerhalb des Repositorys und dessen `sha256` erforderlich. Broker und
betroffene Checkdefinitionen müssen in der lokalen Zustimmungskonfiguration stehen;
eine Teamdatei allein kann sie nicht aktivieren. `config show` zeigt auch noch
nicht freigegebene oder derzeit nicht verfügbare Broker. `config --file DATEI
--accept-defaults` beziehungsweise der Setup-Dialog können die lokale Freigabe
erteilen; normale `config set`-Änderungen erteilen sie nicht nebenbei.
`config validate` und Ausführung prüfen weiterhin die vollständige Freigabe.
Bestehende Runs übernehmen diese
Änderung erst bewusst mit `resume --use-current-config` und Neuplanung.

Der Broker ist ein **vertrauenswürdiges, separat installiertes Programm**, kein
Repository-Skript. Er läuft außerhalb der Worker-Sandbox mit den Rechten des
Runner-Benutzers. Der Runner kopiert die exakt freigegebenen Einstiegspunktbytes
in sein privates Check-Verzeichnis und startet sie ohne Provider-Credentials,
Docker-Umgebungsvariablen oder Shellinterpolation. Abhängigkeiten/Interpreter des
Brokers gehören zur vom Betreiber verwalteten Vertrauensbasis. Diese Option ist
keine Freigabe für beliebigen Hostcode, privilegierte Docker-Aktionen oder Live-
Wartung. Es wird niemals automatisch ein Broker aus einem Projekt generiert.

Der Einstiegspunkt erhält ein JSON-Objekt über stdin: `version: 1`, `request_id`,
`run_id`, `snapshot`, `source` (private Quellkopie), `manifest`, die vollständige
`check`-Definition und `timeout_seconds`. Er muss den Eingabesnapshot prüfen,
das konfigurierte Programm samt Argumenten ausschließlich im eigenen isolierten
Test-Executor ausführen und dessen Ergebnisse prüfen. **Kein `make` oder anderes
Projektprogramm auf dem Host ausführen und keinen Host-Docker-Socket in Worker
oder unkontrollierte Tests durchreichen.** Er darf nur eigene Testressourcen
anlegen/bereinigen. Die konkrete Anbindung und nachprüfbare Testberichte gehören
zum abgeleiteten Projekt; das Template bringt keinen projektspezifischen Adapter mit.

stdout enthält genau einen Beleg gemäß `contracts/check-receipt.schema.json`:
`version`, identische `request_id`, `snapshot`, `check_id`, `status` und
`evidence_sha256` (Digest der vom Broker geprüften, dauerhaft aufbewahrten
Testnachweise). Nur Exit 0, vollständiger gültiger Beleg, passende Bindung und
`status: "passed"` können bestehen. Der Hash allein beweist keinen Testlauf;
die Ausführung und Prüfung der Nachweise ist Teil des vertrauenswürdigen Brokers.
Zeit-/Ausgabelimits und die Snapshot-Prüfung des Originals gelten weiterhin.
Der Runner bewahrt Beleg und Broker-/Request-/Response-Digests privat unter
`check-evidence/` auf; er übernimmt keine beliebigen Modellberichte als Nachweis.
Ein Brokerfehler führt zu einem fehlgeschlagenen Check, niemals zum lokalen Fallback.


Checks: id, program, args, cwd (relativ), required, timeout_minutes. Programme plus
Argumentarrays; keine Shellinterpolation. Explizite Shellskripte müssen im Setup
bestätigt sein. Leere Checks brauchen einen bestätigten no_checks_reason und belegte
alternative Verifikation durch Reviewer. CI/package.json liefern Einrichtungshinweise.
Vorfehler nur durch ausdrückliche, begründete Prüfkonfiguration ausnehmen; required=false
wird weiterhin berichtet. Keine automatischen Flaky-Wiederholungen: erneute Ausführung
nur mit expliziter Supervisorentscheidung und Erklärung.

Agenten arbeiten in Kopien des Snapshots, reguläre Rollen lesen nur. Bubblewrap setzt
Schreibbereiche als Mountgrenzen durch, versteckt Host-Sockets/Home, verwendet eigene
PID-/User-Namespaces und entzieht Capabilities. Es gibt keinen ungeschützten Fallback.
Lokale Sandbox-Tests laufen ohne Provider-Credentials und Netzwerk in eigenen
beschreibbaren Kopien; ein expliziter Broker verwendet seinen separat isolierten Executor.
Nur validierte Implementiereränderungen innerhalb des Bereichs werden übernommen;
externe Edits am Original verhindern die Übernahme. Neue Symlinks und Submodule werden
abgelehnt. Abhängigkeiten in node_modules sind lesbar. Andere ignorierte Build-Artefakte
müssen Checks selbst herstellen; benötigte Infrastruktur ausdrücklich konfigurieren.

Snapshot: Git cached + untracked --exclude-standard, Inhalte/Dateimodus/Symlinkziel,
ausgenommen .git, .local, node_modules, __pycache__, .pytest_cache, .mypy_cache,
.ruff_cache. Logs und Status unter git-common-dir beeinflussen den Snapshot nicht.
Jede Änderung entwertet Tests/Reviews. Abschluss erfordert alle Kriterien, erfolgreiche
Pflichtprüfungen, keine blockierenden Befunde und einen unabhängigen Finalreview auf
dem identischen Snapshot. Exit 0 eines Harness allein genügt nicht.

state.json atomar, events.jsonl append-only, private Reports und Sessions pro Run.
Nur normalisierte Metadaten werden geloggt, kein internes Reasoning. Beobachtungen
bleiben vorläufig und ändern keine Policy. Gleicher Task/Modell/Harness/cwd kann
seinen Kontext wiederverwenden; Reviewer und Finalreview starten immer frisch.

Resume prüft cwd, Snapshot, Versionen, Konfigurationssnapshot und Prozessidentitäten.
Bei Änderung/unklarem Import: NEEDS_SUPERVISOR und Neuplanung. Fremde Dateien werden
nicht zurückgesetzt. cancel beendet nur identifizierte eigene Prozesse/Prozessgruppen.
Ein verwaister Lock mit lebendem Worker wird nicht blind gelöscht. Keine automatischen
Commits, Pushes, Merges oder Deployments, unabhängig von importierten Permissions.

Exitcodes: 0 Verwaltung/PASSED, 2 Eingabe/Konfiguration, 3 CONFIG_REQUIRED,
4 RESOURCE_UNAVAILABLE, 5 BLOCKED/NEEDS_SUPERVISOR, 6 BUDGET_EXHAUSTED,
7 EXECUTION_FAILED, 130 CANCELLED/INTERRUPTED.

## Direkte Ausführung im Entwicklungscontainer

Für einen vertrauenswürdigen Entwicklungscontainer kann `execution.mode` lokal
auf `direct` gesetzt werden. Worker und Prüfungen laufen dann als normale Prozesse
mit den Umgebungsvariablen des Supervisors, einschließlich Docker-Zugang und
Netzwerk. Codex nutzt den YOLO-Schalter, Claude `bypassPermissions`; DeepSeek läuft
ohne zusätzliche äußere Sandbox mit dem vorhandenen Headless-Profil. Ein separater
Docker-Daemon oder Prüf-Broker ist dafür nicht erforderlich. Vorhandene Regeln zum
Schutz laufender Dienste gelten weiterhin.

```sh
.agents/skills/delegate-change/scripts/agent-delivery config set execution.mode '"direct"'
```

Die Einstellung benötigt lokale Zustimmung; eine Teamdatei allein aktiviert sie
nicht. `execution.mode: "sandbox"` bleibt der kompatible Standard und kann weiterhin
gewählt werden. Bestehende gespeicherte Läufe übernehmen Änderungen mit
`resume --use-current-config` und erneuter Planung. Prüfungen mit bisherigem
`executor: "broker"` müssen bei der Umstellung auf `"sandbox"` (den lokalen
Standardexecutor) umgestellt werden; im Direktmodus wird dieser direkt ausgeführt.

Worker bearbeiten weiterhin eigene Quellkopien mit eigenem Git-Snapshot und erhalten einen eigenen
Harness-Home mit Anmeldedaten. Vorhandene `node_modules` werden einschließlich paketlokaler Abhängigkeiten in
die Quellkopie kopiert; Workspace-Links verweisen auf deren Paketquellen. Das
benötigt zusätzlichen Speicher und Kopierzeit. Explizite Broker-Prüfungen erhalten
weiterhin ausschließlich die manifestierten Quelldateien. Änderungen werden
vor dem Import gegen Schreibbereiche und Berichte geprüft. Diese Prüfungen sind
keine Dateisystem-Isolation: Direktprozesse können auf andere für den Supervisor
erreichbare Dateien und Dienste zugreifen. Lesende Rollen werden nachträglich auf
Änderungen ihrer Quellkopie geprüft. Frische Arbeitskopien bedeuten frische
Harness-Sitzungen im Direktmodus. Budgets, unabhängige Reviews und Snapshot-Gates
bleiben aktiv. `doctor` benötigt bei lokal gewähltem Direktmodus kein Bubblewrap.

## Autonomieprofil und Abschluss

`agent-delivery config profile autonomous` setzt nur das Budgetprofil und erhält
Rollen. Die aktive Sitzung trifft Entscheidungen und setzt interne Übergaben
ohne Nutzerbestätigung fort. Das Profil setzt 80 Gesamtaufrufe für Worker und Reviews, 48 Stunden Gesamtlaufzeit,
60 Minuten pro Aufruf, 16 Abschlussaufrufe und 12 Stunden Abschlussreserve,
15 reguläre Reparaturen und maximal 5 Abschlussreparaturen. Ressourcen, Prüfungen,
Ausführungsmodus und Berechtigungen bleiben erhalten. Der Aufruf ersetzt diese
Budgetwerte auch bei zuvor höheren Werten; vor Ausführung `config show` prüfen.
Es werden keine Provideraufrufe gestartet; aktive Runs behalten ihre Konfiguration.
Abschlussreserven finanzieren Reparaturen und unabhängige Reviews.

Beim Workerimport werden ausschließlich neue, nach den Git-Regeln des ursprünglichen
Checkouts ignorierte reguläre Dateien verworfen und als `ignored_worker_artifacts`
protokolliert. Vorhandene Dateien, Symlinks und nicht ignorierte Dateien unterliegen
weiterhin dem vollständigen Manifest- und Schreibbereichsabgleich. Ignorierte Dateien,
die bewusst geliefert werden sollen, müssen zuerst in die versionierte Ausgangsbasis
aufgenommen werden. Es gibt keine globale Ausnahme für generierte Quelldateien.

Nach erfolgreicher finaler Verifikation entsteht privat im Run-Verzeichnis
`completion.json`: Snapshot, finale Prüfnachweise, Review, Zähler, Zeitbudget und
Messlücken sowie verbleibende Lifecycle-Schritte. Der Nachweis zertifiziert nur diesen
Snapshot und ersetzt weder die Spezifikationssynchronisierung noch die Archivierung.
Projektdateien werden dadurch nicht geändert. Den Nachweis bei der Übergabe auswerten
und bei Bedarf in die Projektdokumentation übernehmen.

### Codex-Entscheidungsschema

Der Codex-Adapter übersetzt optionale Objektfelder rekursiv in erforderliche,
nullable Felder für Structured Output. Bei Supervisorentscheidungen werden die
`null`-Platzhalter ausschließlich für ursprünglich optionale Felder entfernt,
bevor der unveränderte interne Entscheidungsvertrag validiert wird. Erforderliche
Felder und unbekannte Schlüssel bleiben streng geprüft. Andere Harnesses erhalten
weiterhin das ursprüngliche Schema.

## Attached-Lauf beobachten

Die aufrufende Sitzung startet den Runner im Vordergrund und übernimmt bei
`NEEDS_SUPERVISOR` die Entscheidung über `resume --decision DATEI`.

`agent-delivery status RUN` und `agent-delivery status RUN --follow` benötigen
keinen Modellaufruf. Sie zeigen Phase, Vorbereitung/Ausführung, Rolle/Prüfung,
Heartbeat, letzte Ausgabe, Budget und Prozessidentität. Ein Heartbeat belegt
Leben, keinen fachlichen Fortschritt. Das Ende eines Status-Clients stoppt den
Runner nicht. Nach Containerverlust oder ausdrücklichem Abbruch erfolgt kein
selbsttätiger Neustart: zunächst erhaltene Prozesse und Importzustände prüfen.

Private `outcome.json`-Dateien dokumentieren jeden regulären Halt samt Ursache,
Restarbeit und nächstem Schritt. `completion.json` entsteht ausschließlich für
den erfolgreich geprüften Snapshot und verweist auf dieselbe Ergebnisgeneration.
Ein laufendes oder wiederaufgenommenes Ergebnis qualifiziert keinen früheren
Erfolgsnachweis. Ohne Callback der aufrufenden Oberfläche gibt es keine Zusage
für eine selbsttätige Chat-Benachrichtigung; Status und Ergebnis bleiben lesbar.

## Explizite Prüfphasen

Eine Prüfung kann `phases: ["package", "pre_final_review", "final_verify"]`
auswählen. Ohne Feld bleiben die bisherigen Grenzen erhalten: Paketprüfung und
frische finale Verifikation. Eine ausdrücklich übernommene gestufte Konfiguration
kann lokale/affected Paketprüfungen und einen vollständigen Gate vor dem
Abschlussreview sowie danach verlangen. Der Supervisor darf diese Auswahl nicht
ändern. Eigene Worker-Checks ersetzen keine Runner-Nachweise. Finale Reparaturen
benötigen Prüfungen, unabhängiges Review und erneute finale Verifikation.

Die Template-Verifikation ist `python3 -m unittest discover -s tests -v`.
Abgeleitete Projekte konfigurieren ihre eigenen vollständigen Prüfungen;
synthetische Runner-Tests ersetzen keine fachlichen Projektprüfungen.

## Template zuerst übernehmen

Unterstützte alte Zustände werden im Speicher normalisiert. Vor dem ersten
Überschreiben liegt das Original unverändert in `migration-backups/state-v1.json`;
dieses Backup bleibt bei weiteren Resumes erhalten. Unbekannte Zustandsversionen
werden weder ausgeführt noch überschrieben. Neuere Zustände nie durch einen alten
Runner zurückschreiben; Backup und spätere Arbeit zur Reconciliation erhalten.
Modi, freigegebene Prüfungen, Zähler, finale Reparaturphase, Importabsichten und
Messlücken bleiben bestehen. Alte Importabsichten ohne Before/After-Nachweise
werden bewahrt und ausdrücklich zur Klärung blockiert.

Nach einer separat beauftragten Template-Integration lokale Konfiguration sichern,
run-spezifische Shell-Logwrapper durch deklarierte Evidenz ersetzen und den
Attached-Supervisor in der aufrufenden Sitzung verwenden. Prüfphasen explizit übernehmen;
dieser Schritt startet keinen unterbrochenen Produkt-Change und setzt kein Budget
zurück. Im abgeleiteten Projekt insbesondere direkte Ausführung und optionalen
Broker in Architektur/BUILD-Dokumentation korrekt beschreiben; die ältere
Broker-Planung wird dadurch nicht stillschweigend abgeschlossen.


## Attached Telegram

Optionale Einrichtung und Dialogbefehle: `references/telegram.md`.
`agent-delivery dialog --help` zeigt die Unterbefehle. Token über
`AGENT_DELIVERY_TELEGRAM_TOKEN`; `dialog pair` koppelt den privaten Chat,
`dialog serve` übernimmt Empfang, feste Meldungen und Tool-Berichte.

## Eigenständige Premium-Ausnahmen

Führe eine vollständig begründete Premium-Ausnahme innerhalb der konfigurierten
Ressourcen-, Aufruf-, Zeit-, Schreibbereichs- und Gesamtbudgetgrenzen ohne weitere
Nutzerfrage aus. Übermittle `resource` und `exception` über den bestehenden
Entscheidungsvertrag; dokumentiere Blocker, versuchte Alternativen, begrenztes Ziel,
Schreibbereich, Minutenlimit und Rückkehr zur regulären Ressourcenauswahl.
Die Ausnahme gilt für den vorgesehenen Implementierungsaufruf. Für einen weiteren
Premium-Aufruf ist eine neue gültige Ausnahme im verbleibenden Budget erforderlich.
Erhöhe keine harten Grenzen eigenmächtig. Die konfigurierten Standardgrenzen bleiben
bei einem Premium-Aufruf mit maximal zehn Minuten. Eine Premium-Ausnahme ersetzt
keine gesondert erforderliche Freigabe für privilegierte Aktionen.

## Geteilte und lokale Konfiguration

`.agent-delivery/config.json` enthält versionierbare Projektregeln. Defaults werden
zuerst gelesen, anschließend die Projektdatei. `.agent-delivery/config.local.json`
ergänzt ausschließlich Setup-Bestätigung, konkrete Ausführungs-/Brokerzustimmungen,
`availability` nach Ressourcen-ID und `broker_program` (absoluter lokaler Pfad).
Broker-Hash und Prüfdefinitionen werden geteilt. Eine Änderung invalidiert die
betroffene Zustimmung. Die lokale Datei wird vor dem Schreiben in `.gitignore`
eingetragen; Tokens bleiben in Umgebungsvariablen. Laufdaten bleiben im Git-common-dir.

Einrichtung und expliziter Import bestätigen die gezeigten Einstellungen lokal.
`config set`, `config profile autonomous` und `config reset --yes` schreiben
Projektregeln, erteilen jedoch keine neue Zustimmung. `doctor --live` aktualisiert
nur lokale Verfügbarkeit. Neue Klone benötigen eine eigene Einrichtung.

Alte Attached-Konfigurationen werden ausdrücklich mit `agent-delivery config migrate`
übernommen. Der Befehl prüft beide Ziele vor dem Schreiben; widersprechende Werte
werden gemeldet. Identische Teilziele können wiederholt übernommen werden. Das
Original unter `<git-common-dir>/agent-delivery/config.json` bleibt als Sicherung
liegen und wird nach vollständiger Übernahme nicht mehr geladen. Für einen Rollback
Projektdateien und Code auf den vorherigen Stand zurücknehmen und die unveränderte
alte Sicherung verwenden; neue Laufzustände werden nicht rückwärts konvertiert.

Die Migration löst auch partielle alte Overrides gegen Defaults und Teamregeln auf.
Ein Abschlussnachweis im Git-common-dir unterscheidet die alte Sicherung von einer
noch ausstehenden Migration; neue Worktrees können deshalb eigene Zustimmungen
einrichten. Eine laufende Migration sichert je Checkout im Git-Verzeichnis die vollständig
validierten Projekt- und lokalen Zieldaten und blockiert diesen Checkout bis zum
erfolgreichen erneuten Abschluss. Wiederholungen verwenden diese gesicherten Ziele,
auch wenn bereits eine der Konfigurationsdateien ersetzt wurde.

Gespeicherte Attached-Läufe verlieren beim Laden lediglich die entfallenen
Supervisorfelder. Budgets, Berechtigungen und Zähler bleiben erhalten. Vor dem
ersten Überschreiben liegt ihr Original unter
`migration-backups/attached-config-state.json` im privaten Run-Verzeichnis.

## Whole-run retention and disk reserve

`agent-delivery maintenance preview` reports eligibility, protection reasons,
allocated evidence/work/cache bytes, protected metadata, free space and the reserve.
It acquires the repository lock without writing its metadata. Missing initialization,
pending deletion, a rollback journal, unknown schemas or unavailable storage are
reported without initialization, migration, recovery or deletion. A held lock or
live orphaned worker reports busy. Metadata-only status remains available while
execution holds the lock; artifact access reports busy.

`agent-delivery maintenance cleanup` recovers pending deletion intents first and
then deletes only whole eligible SQLite run directories. Defaults retain the latest
two successful and five explicitly finalized unsuccessful eligible runs. Preview
and cleanup accept `--keep-success N --keep-failed N` (nonnegative); these overrides
apply to that invocation. Automatic lifecycle sweeps use the defaults. Each sweep
selects at most 16 whole runs; another explicit invocation can handle any remainder.

The runner records explicit finalization on successful validated completion.
It still protects the active run and any living runner/child. Failure or cancellation
alone never declares a run disposable. After resolving all pending imports,
uncertain attempts, candidate work and recovery obligations, explicitly declare a
failed/cancelled run disposable with `agent-delivery maintenance finalize RUN`.
Finalization refuses living processes, pins and unfinished/recoverable work.
Runs with `pin`/`pinned`, active dependencies or recovery obligations remain protected.
Legacy JSON and unknown directories are always protected; there is no live migration.
Resuming a finalized retained run clears its finalization before new work.

Deletion permanently removes the entire run, including source copies, worker homes,
full reports and receipts. A compact database tombstone/audit survives outside the
directory; deleted runs cannot resume or supply reusable receipts. Matching report
bytes in different runs remain independent files. Accounting uses allocated bytes
where available, counts hard links once, and includes the protected database,
journal, backups and other repository-private recovery metadata. Moving files earns
no reclamation credit; deletion records observed free-space changes only.

Execution, artifact readers and maintenance share the same repository lock. Intent
and unavailability commit before deletion; no SQL transaction spans file removal.
Interrupted deletion reconciles the recorded directory identity idempotently before
affected operations continue. Replaced directories/symlinks are preserved and block
recovery; an operator must reconcile the mismatch offline. SQL rollback cannot
restore removed files. Do not remove tombstones or retry using an older binary.
Mutating entry points allow SQLite's normal hot-journal rollback only after
acquiring the repository lock, before probing the previous owner or reading intents.
Preview reports recovery-required without opening that database. Deletion can
restore owner permissions on owned read-only directories through identity-checked
directory descriptors; symlink targets and replacement resources remain untouched.

Cancel acquires the same lock and reconciles deletion intents before publishing
anything in a run directory. It never creates a cancellation request in an unlocked
target. If a runner owns the lock, cancel signals only its identified process and
waits at most five seconds before reporting busy. The signal checkpoints the run
as INTERRUPTED; after lock acquisition cancel reloads and publishes CANCELLED.
If the runner is still stopping, explicitly retry cancel. Orphaned owned worker
groups can also be stopped before retrying the lock. Deleted/unavailable runs and
replaced directories are rejected without recreating them.

Before a new run, worker copy or check allocation, the destination filesystem must
have `max(10 GiB, 10% of capacity)` free. Set the explicit nonnegative byte override
`AGENT_DELIVERY_RESERVE_BYTES` for smaller filesystems; status/preview show its
effective value. One eligible sweep and remeasurement are allowed before a disk
pressure blocker; allocation does not launch while the reserve remains unmet.
Restore space and explicitly resume to recheck, preserving budgets and supervision.
The blocked error transition does not start a second sweep; ordinary phase cleanup
stays suppressed while the persisted disk-pressure blocker awaits a reserve recheck.
Lifecycle cleanup is considered at startup/resume, phase completion and termination.
There is no periodic cleanup during a long check. A growing active check may still
exhaust storage: its failure/evidence and uncertain recovery state remain protected.
Shared/external caches (including external backups) are outside deletion scope;
their size is not measured by run accounting and their consumption can still block
allocation. No external cleanup adapter or service change is performed.

Focused fixtures: `python3 -m unittest discover -s tests -p test_agent_delivery_retention.py -v`.

## New-run SQLite persistence

New `run` and live-smoke runs use a private `state.sqlite3` in the resolved
Git-common-dir's `agent-delivery/` directory, outside individual run directories.
`runs/RUN/backend.json` selects SQLite immutably. Existing unmarked JSON runs keep
their JSON backend, configuration, counters and verification schedule. There is no
live migration or backend switch. `state.json`, `outcome.json`, and completion files
for SQLite runs are diagnostic exports; editing or restoring these exports does
not restore state. Missing/corrupt metadata, unknown schemas, lock/full-disk errors,
and missing SQLite markers block dependent actions without JSON fallback or reset.
Older runner binaries are unsupported for SQLite runs: do not use them to read,
resume, or cancel these runs, even when a diagnostic `state.json` exists.

An unmarked JSON run continues unchanged when no SQLite database exists, or a
readable database confirms that it contains no matching run ID. If a database
exists but is corrupt or inaccessible, an unmarked JSON file without a
`state_backend` field cannot safely establish whether it is legacy state or a
SQLite export. This ambiguous identity blocks with `STORAGE_FAILED`, preserving
the JSON, database and consumed budgets. Restore safe access or reconcile the
metadata offline before retrying; do not remove the database or marker to force
JSON fallback. No identity registry or automatic migration is performed.

SQLite uses short explicit transactions, foreign keys, expected revisions,
rollback journals (`DELETE`) and `synchronous=FULL`; the repository/process lock
still serializes execution. Linux local ext2/3/4, XFS, Btrfs, F2FS, ZFS, tmpfs and
container overlay mounts are supported. Overlay backing storage must itself be a
reliable local filesystem. Network/FUSE/unknown mounts are rejected. tmpfs is
volatile across machine restarts. Operators must provide reliable filesystem
locking, fsync, and durable backing hardware; mount detection cannot prove these
properties, including overlay backing storage. Never put the private metadata on
NFS/SMB or synchronize a live database with a file-sync service.

Before each worker/check, its identity and maximum duration are reserved durably.
Calls and unknown cost are charged before worker launch. Evidence stays local to
`runs/RUN/evidence/ATTEMPT/`, with byte hashes. Successful receipts, observed
execution results, review bindings and the next stage commit together after files
and directories have been flushed and hashes validated. Interrupted/unpublished
attempts remain protected; resume charges their full reserved wall time once,
keeps call/unknown-cost charges, and verifies committed receipt artifacts. This
may overcount uncertain elapsed time rather than silently refunding usage. Missing
or altered evidence blocks resume for explicit reconciliation. No receipt reuse,
optimized scheduling or automatic deletion is introduced by this persistence step.

Observed worker failures (including nonzero exits, timeouts, provider errors and
rejected reports) publish a failed attempt with the corresponding state transition
and run outcome, including through the live-smoke entry point, without a success
receipt. Resume does not charge their timeout reservation again.
If execution or its publication remains uncertain, conservative reconciliation
still charges the reservation once and protects the unfinished run.

Configuration rollback is `agent-delivery resume RUN --use-current-config` after
explicitly restoring the approved project/local configuration. This changes the
configuration, never historical consumption, attempts or evidence. Approved config
snapshots remain in SQLite. Database restore is separate offline disaster recovery:
stop all runners/children, preserve the database and rollback journal plus run
artifacts, and reconcile actual processes, imports, attempts and external changes
before resuming. Never replace a live database or delete its journal to bypass an
error. If initialization was interrupted, retain the marker and partial metadata
for diagnosis; do not turn the run into a JSON run.

For a consistent private backup, use the existing Python module with the repository
lock held (the destination must not exist). Include all retained run directories
in the same quiescent backup; a database-only backup does not preserve evidence:

```python
from delivery.config import Repository
from delivery.storage import RepoLock
from delivery.sqlite_store import SQLiteStore

repo = Repository()
with RepoLock(repo, 'backup'):
    SQLiteStore(repo.data).backup('/private/offline/state-backup.sqlite3')
```

The `delivery` module is on `PYTHONPATH` when using the skill's `scripts/` directory.
The focused fixture regressions exercise this backup API, configuration rollback,
legacy JSON authority, schema/lock/storage errors, pre/post-commit crashes,
idempotent publication, uncertain budgets, and altered/missing artifacts:

```sh
python3 -m unittest tests.test_agent_delivery_sqlite -v
```

### Verification schedules and same-run receipts

`verification.schedule` accepts `legacy` and `optimized`. Missing values and
existing configurations retain `legacy`. Interactive first configuration proposes
`optimized`; select it explicitly for file-based setup with
`agent-delivery config set verification.schedule '"optimized"'`. Existing runs keep
their frozen configuration unless explicitly resumed with `--use-current-config`;
consumed budgets and repair counters never rewind.

In `optimized`, checks without `phases` run only in FINAL_VERIFY, after package
review and the independent integrated candidate review. Explicit `package`,
`pre_final_review`, and `final_verify` phases remain execution obligations. Thus a
clean default gate executes once, without an acknowledgement model call. Repairs
return through focused checks and independent review before a new release gate.
Failed final gates pass their check results and retained evidence paths into the
repair assignment, using the same feedback mechanism as earlier check phases.
A required post-gate review is represented by an explicit `pre_final_review`
execution before the integrated review; a separately declared `final_verify`
execution remains fresh after that review. Do not remove existing phase obligations
to obtain a lower invocation count. Progress/status expose `gate_invocations`
(number of actual final-phase check launches), `reuse_count`, and
`outstanding_checks`; the attached caller remains the sole supervisor.

Checks are non-reusable by default. A narrowly eligible example is:

```json
"reuse": {
  "enabled": true,
  "complete": true,
  "external": false,
  "secret_dependent": false,
  "policy_version": "local-stdlib-fixture-v1",
  "inputs": ["ignored-fixture-input.txt"],
  "toolchain": ["/absolute/approved/toolchain-directory"],
  "coverage": ["full-fixture"],
  "max_age_seconds": 300,
  "fresh_phases": []
}
```

This is an approved declaration of the **complete** consumed boundary, not an
inference from Git enumeration or a model report. Include all dependencies,
interpreter libraries, configuration and environment-dependent files in measured
`toolchain` paths or repository `inputs`. Both use the same recursive measurement
of structure, empty subdirectories, file bytes and permissions. Declared repository
inputs are copied into the executor workspace with that structure and permissions.
Enumeration errors, including execute-only directories whose known files remain
readable, invalidate the entire measurement rather than describing a partial tree.
They prevent reuse and invalidate previously measured completion identities;
unavailable declared repository inputs block execution and completion.
In direct mode, dependency preparation replaces an already copied `node_modules`
tree from the checkout, preserving the existing workspace-link handling and
removing stale destination entries. Read-only directory permissions are relaxed
only in the disposable private tree being removed; the replacement preserves the
checkout's original modes and contents. The original dependency tree is never
made writable or deleted. Declare the complete consumed dependency tree
to include it in the measured boundary.
Toolchain directory permission changes invalidate reuse and completion acceptance;
changes during execution fail verification. Missing files,
symlinks, unmeasured brokers, external services and secret-dependent state prevent
reuse. Unknown boundaries must leave reuse disabled. Environment values are hashed
privately, never exported as receipt fields; secret-bearing environments prevent
reuse. The complete effective config and check definition participate in the key.
Reuse is limited to committed successful SQLite receipts in the same run and same
phase, exact coverage, intact artifacts and a known nonnegative age within the
explicit maximum. `fresh_phases` always execute. Machine-readable receipt decisions
are recorded as `receipt_decision` events. Models and acceptance flags cannot
change this predicate; focused coverage cannot satisfy release coverage.
Candidate search uses a stable attempt order and skips invalid or different-phase
receipts while looking for an eligible one. Completion revalidates the exact
receipt used, including its age at completion after subsequent checks finish.
An explicit `max_age_seconds` also bounds every retained check's evidence at
completion, including first executions and checks with reuse disabled. An expired,
missing, future-dated or non-finite timestamp refuses completion; a later slow
check cannot make earlier expired evidence acceptable. Without an explicit age
limit no additional age requirement is imposed on newly executed evidence.
Resuming a `PASSED` run uses that same completion validation, including explicit
age limits when reuse is disabled or no complete identity can be measured. Expired
evidence reopens supervision; it cannot return a cached successful completion.

Finish source edits, checkboxes and evidence links before the gate. Input mutation
in the check workspace or concurrent checkout mutation refuses success. Completion
retains and validates optimized check bindings from every configured phase against
the delivered inputs and the integrated review, including earlier focused checks.
An input change between a focused check and that review still invalidates the check.
Completion metadata stays in the private run directory outside source inputs.
There are no semantic bookkeeping exemptions, affected-input closures, leases, environment
epochs, cross-run reuse or shared artifact caches. If a check consumes runtime
metadata, declare that input completely or leave it non-reusable.
