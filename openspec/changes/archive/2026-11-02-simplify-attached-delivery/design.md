# Design

## Context

Siehe proposal.md für Motivation und Umfang. `Repository.config()` lädt derzeit Defaults, die Teamdatei `.agent-delivery/config.json` und einen vollständigen lokalen Override aus dem Git-common-dir. `setup`, `config set`, Import, Profile, Reset und Live-Probe schreiben diesen lokalen Snapshot. Direkte Ausführung und Brokerprüfungen prüfen lokale Zustimmung anhand der dort enthaltenen Werte.

`Runner.choose()` und `reserve()` erzwingen bereits Ressourcenbindung sowie Premium-/Gesamtlimits. Entscheidungen unterstützen begründete Ausnahmen, und der bestehende Test `test_premium_exception_is_one_call_and_bounded` prüft deren einmalige Anwendung. Detached-Verzweigungen liegen in CLI, Runner, background.py, smoke.py, Schemas und autonomen Tests. Telegram hat einen eigenen Empfänger in dialog.py.

## Goals / Non-Goals

**Goals:** Klare Trennung zwischen teilbarer Policy und lokalem Zustand; durchgängiger Attached-Ablauf; nachprüfbare Eigenständigkeit bei bereits erlaubten Premium-Aufrufen.

**Non-Goals:** Neue Modellrangfolge, automatischer Budgetaufwuchs, Änderungen am Telegram-Protokoll, parallele Implementierung, neue privilegierte Rechte oder Migration bestehender Detached-Läufe. Laut Nutzer existieren keine Detached-Konfigurationen.

## Decisions

### Attached als einziger Ablauf

Supervisor-Moduswahl, Supervisor-Providerrolle und deren Ressourcenbindung entfallen aus der neuen Konfiguration; die koordinierende Sitzung und ihr Entscheidungsvertrag bleiben erhalten. Entfernen: Detached-Invoke-Zweige, Hintergrund-CLI-Optionen, background.py und ausschließlich Detached-bezogene Smoke-Schnittstellen. Gemeinsame Prüf- und Recovery-Funktionen bleiben erhalten. Telegram `dialog serve` wird weiter unterstützt.

Das autonome Budgetprofil bleibt als Attached-Budgetprofil erhalten, ohne Supervisor-Ressourcenwahl und ohne `final_supervisor_calls`. Abschlussreserven ergeben sich weiter aus Reviews/Reparaturen und Prüfzeiten. Alternative, einen dauerhaft auf attached gesetzten Modusschalter zu behalten, verworfen: Er suggeriert eine nicht mehr existierende Auswahl.

### Geteilte Policy mit streng begrenzten lokalen Daten

Projektdatei: `.agent-delivery/config.json`. Lokale Datei: `.agent-delivery/config.local.json`, explizit über `.gitignore` ausgeschlossen. Laufzeitpfad `Repository.data` bleibt im Git-common-dir; Konfigurationspfade werden davon getrennt. Kein pauschales Verschieben des Datenverzeichnisses.

Projektdatei enthält Ressourcen-IDs, Modell-/Harness-Einstellungen, Rollenbindungen, Auswahlregeln, Ausführungsmodus, Budgets, Prüfdefinitionen und Berechtigungspolicy. Lokale Datei enthält ausschließlich Setup-Bestätigung, Zustimmungen zu konkretem Ausführungsmodus/Broker/Prüfdefinitionen Ressourcen-Verfügbarkeitsbefunde nach Ressourcen-ID sowie den absoluten Installationspfad des Prüf-Brokers. Broker-Hash und Prüfdefinitionen gehören zur geteilten Policy; die lokale Zustimmung bindet zusätzlich den lokalen Programmpfad. Tokens bleiben in Umgebungsvariablen. Für weitere maschinenspezifische Werte gibt es zunächst keinen generischen Override.

Getrennte Schemas/Validierung statt rekursiver Vollüberlagerung: Defaults und Projektdatei bestimmen die Policy, erlaubte lokale Befunde ergänzen sie. Herkunftsausgabe zeigt beide Quellen. Projektdateien dürfen keine lokale Zustimmung ausdrücken. Lokale Brokerzustimmung bindet sich an die genehmigte Brokeridentität und Prüfdefinition; eine Änderung invalidiert die passende Zustimmung. Die bisherige Vollsnapshot-Überlagerung wird verworfen, weil sie Git-Änderungen verdeckt.

### Schreibpfade und Snapshots

Einrichtung und expliziter Import teilen Eingaben in Policy und lokale Daten auf. `config set`, Profile und Reset schreiben Projektregeln; Live-Probes schreiben ausschließlich lokale Verfügbarkeit. Fehlende lokale Zustimmung wird nicht durch einen sachfremden Schreibbefehl ersetzt. Validierung und atomare Dateischreibvorgänge bleiben erhalten. Lokale Dateien müssen auch bei erstmaliger Einrichtung vor dem Schreiben von Git ausgeschlossen sein.

Aktive Runs behalten ihren eingefrorenen Snapshot. Die vorhandene explizite Übernahme aktueller Konfiguration bleibt bestehen. Ein Konfigurationswechsel während der Umsetzung muss in Tests von einer Änderung am Implementierungssnapshot unterschieden werden. Lokale Dateien dürfen weder Snapshot-Hashes verändern noch als Implementierungsartefakte in Worktrees oder Imports gelangen.

Annahme: Projekt- und lokale Konfiguration gelten je Checkout/Worktree. Ein neuer Klon/Worktree übernimmt geteilte Regeln, aber keine lokale Zustimmung. Laufzeitdaten bleiben wie bisher lokal im gemeinsamen Git-Datenbereich.

### Konfigurationsmigration ohne Detached-Kompatibilität

Ein expliziter CLI-Befehl `config migrate` übernimmt alte Attached-Konfigurationen. Normale Leseoperationen schreiben keine Migration. Bei ausschließlich altem Format melden sie den erforderlichen Befehl. Die Übernahme entfernt die nun redundante Attached-Moduswahl und Supervisor-Providerfelder; Detached wird nicht konvertiert.

Vor jedem Schreibvorgang: alte Datei und beide Ziele validieren, Policy/lokale Daten trennen und Konflikte ermitteln. Bereits vorhandene unterschiedliche Zielwerte führen zu einem unveränderten Arbeitsstand und konkreter Konfliktmeldung. Identische Werte sind wiederholbar. Die alte Datei bleibt als Sicherung erhalten, wird nach vollständiger Migration aber nicht mehr geladen. Teilweise geschriebene, identische Ziele erlauben erneuten Abschluss; unvollständige Migration darf keine Ausführung freischalten. Bestehende lokale Zustimmungen werden nur bei unverändert passenden Einstellungen übertragen.

Alternative eines stillen automatischen Überschreibens verworfen: Eine bereits geteilte Teamdatei könnte andere beabsichtigte Regeln enthalten. Rollback erfolgt über Code-/Projektdatei-Rücknahme und die unveränderte alte Sicherung; neue Laufzustände werden nicht automatisch rückwärts konvertiert.

### Bestehende Premium-Ausnahme als vorab begrenzte Befugnis

Keine Leiter und keine neue Eskalationskonfiguration. Supervisorprompt, Skill und Hilfetexte erklären eindeutig: Bei gültiger Ausnahme innerhalb der gespeicherten Policy wird keine weitere Nutzerfrage gestellt. Der Runner bleibt die Autorität für Limits und erlaubte Ressourcen. Defaults bleiben ein Aufruf und zehn Minuten; Auditdaten und Rückkehr zur regulären Auswahl bleiben erhalten. Betriebssystemfreigaben werden dadurch nicht erweitert.

## Risks / Trade-offs

- Lokale Zustimmungen könnten versehentlich geteilt werden -> getrennte Schemas, eng begrenzte lokale Felder, Ignore-Regel und Klontests.
- Alte Vollsnapshots könnten Git-Regeln weiterhin verdecken -> alte Quelle nach Migration ausschließen und Konflikte vor dem Schreiben melden.
- Entfernte Supervisor-Rollen können Verträge und Abschlussreserven beeinflussen -> Vertrags-, Budget- und Attached-Regressionstests anpassen; gemeinsame Recovery-Tests erhalten.
- Lokale Dateien könnten in Snapshots/Imports einfließen -> Ignore-Verhalten und Worktree-/Importtests ausdrücklich prüfen.
- Premium-Eigenständigkeit könnte als unbegrenzte Freigabe gelesen werden -> Promptregeln und negative Limit-/Berechtigungstests.

## Migration Plan

1. Attached-only-Verträge und Ausführung einführen; zugehörige Tests umstellen.
2. Getrennte Konfigurationsschemas, Speicherpfade, CLI-Schreibpfade und Migration bereitstellen.
3. Supervisorregeln und Beispiele zur begrenzten Premium-Eigenständigkeit aktualisieren.
4. Gesamte Agent-Delivery-Testsuite und Szenarien für Klonen, Migration, Worktrees und Telegram ausführen.
5. Neue Einrichtung und `config migrate` dokumentieren. Keine Commits, Veröffentlichung oder Migration realer Nutzerdaten als Teil der automatisierten Tests.
