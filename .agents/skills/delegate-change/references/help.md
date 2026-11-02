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
