# attached-supervision Specification

## Purpose

Die aufrufende Sitzung koordiniert Agent-Delivery-Läufe und übernimmt validierte Supervisorentscheidungen ohne separaten Supervisorprozess.

## Requirements

### Requirement: Ausschließlich Attached-Supervision
Das System SHALL die aufrufende Sitzung als einzigen Supervisor verwenden und SHALL keine Detached-Supervisor-Provideraufrufe oder Hintergrund-Runner anbieten. Eine gezielte Wiederaufnahme derselben gebundenen Unterhaltung SHALL diese Grenze erhalten.

#### Scenario: Übergabe an die Sitzung
- **WHEN** ein Lauf eine Supervisorentscheidung benötigt
- **THEN** liefert der Runner den Zustand und die Evidenz an die aufrufende Sitzung und akzeptiert deren validierte Entscheidung zur Fortsetzung
- **AND** startet er keinen Supervisor-Harness

#### Scenario: Entfernte Schnittstellen
- **WHEN** ein Nutzer Detached-Konfiguration oder die bisherigen Optionen `--background` oder `--supervisor-resource` verwendet
- **THEN** wird die Eingabe als nicht unterstützt zurückgewiesen, bevor Prozesse gestartet werden

#### Scenario: Fortsetzung nach Turnende
- **WHEN** eine gültige Antwort die Wiederaufnahme einer gebundenen Unterhaltung auslöst
- **THEN** bleibt diese Unterhaltung der einzige Supervisor
- **AND** gelten bestehende Freigaben, Budgetgrenzen und Entscheidungskontrollen unverändert
- **AND** startet der Empfänger keinen Delivery-Runner

### Requirement: Unabhängiger Telegram-Empfänger
Das System SHALL den optionalen Telegram-Empfänger und persistente kanalübergreifende Fragen unabhängig vom Agententurn unterstützen. Bei ausdrücklich gebundenen Sitzungen SHALL eine gültige Antwort auch nach Turnende eine gezielte Wiederaufnahme anfordern können.

#### Scenario: Telegram während einer Nutzerfrage
- **WHEN** eine aktive Attached-Sitzung auf eine Nutzerantwort wartet und der Telegram-Empfänger läuft
- **THEN** kann eine gültige Telegram-Antwort dieselbe Anfrage wie eine CLI-Antwort auflösen
- **AND** benötigt der Empfänger keinen Detached-Supervisor

#### Scenario: Empfänger ohne aktiven Agententurn
- **WHEN** der Agententurn endet, während der unabhängig gestartete Empfänger weiterläuft
- **THEN** nimmt der Empfänger weiterhin gültige Antworten entgegen
- **AND** zeigt ein ausgefallener Wiederaufnahmeweg keinen erfolgreichen Agentenempfang an

### Requirement: Explizite Bindung an dieselbe Unterhaltung
Das System SHALL automatische Wiederaufnahme nur für eine ausdrücklich registrierte Codex-Thread-UUID und die zugehörige Dialogsitzung zulassen. Telegram-Inhalte SHALL das Wiederaufnahmeziel nicht festlegen oder ändern können.

#### Scenario: Gebundene Frage
- **WHEN** eine autorisierte Antwort auf eine Frage der aktuell gebundenen Sitzung angenommen wird
- **THEN** richtet sich die Wiederaufnahme ausschließlich an deren registrierten Thread

#### Scenario: Sitzungswechsel oder Schließen
- **WHEN** eine Sitzung ersetzt oder geschlossen wird und danach eine alte Antwort eintrifft oder erneut zugestellt wird
- **THEN** löst diese keine automatische Wiederaufnahme aus
- **AND** wird sie nicht einer neuen Sitzung zugeordnet
- **AND** bleiben bereits gespeicherte Antworten für bewusste manuelle Übernahme erhalten

#### Scenario: Bestehender manueller Betrieb
- **WHEN** keine Codex-Bindung eingerichtet ist oder ein anderer Harness verwendet wird
- **THEN** bleiben bestehende Fragen, Antworten und manuelle Übernahme verfügbar
- **AND** wird kein Codex-Prozess für eine Wiederaufnahme gestartet

### Requirement: Dauerhafte Antwortübergabe
Das System SHALL angenommene Antworten vor einem Wiederaufnahmeversuch dauerhaft speichern und deren offene Übergabe nach Neustart erkennen. Nur die erste gültige Antwort SHALL dieselbe Frage auflösen; wiederholte Zustellung SHALL keine neue fachliche Antwort erzeugen.

#### Scenario: Unterbrechung nach Speicherung
- **WHEN** der Empfänger nach Antwortspeicherung und vor der Wiederaufnahme unterbrochen wird
- **THEN** bleiben Antwort und ausstehende Übergabe erhalten
- **AND** kann die Übergabe nach Neustart ohne erneute Nutzereingabe fortgesetzt werden

#### Scenario: Ungültige oder wiederholte Eingabe
- **WHEN** eine unautorisierte, doppelte oder bereits überholte Antwort eintrifft
- **THEN** entsteht daraus kein zusätzlicher Übergabeauftrag

#### Scenario: Freier Dialog
- **WHEN** eine Nachricht keine gültige Antwort auf eine offene strukturierte Frage ist
- **THEN** löst sie keine automatische Wiederaufnahme nach diesem Verfahren aus
- **AND** bleibt die bestehende Behandlung freier Dialognachrichten erhalten

### Requirement: Gemeinsame Übernahme durch wartenden und reaktivierten Agenten
Das System SHALL für gebundene Antworten eine gemeinsame exklusive Übernahme durch Wartepfad und reaktivierten Turn vorsehen. Bereits bestätigte Antworten SHALL nicht erneut verarbeitet werden. Nach einer Unterbrechung mit unklarem Verarbeitungsergebnis SHALL eine Zustandsprüfung vor weiterer fachlicher Ausführung erforderlich sein.

#### Scenario: Wettlauf zwischen Warten und Wiederaufnahme
- **WHEN** Wartepfad und Wiederaufnahme dieselbe Antwort übernehmen wollen
- **THEN** erhält nur einer die Berechtigung zur Verarbeitung
- **AND** führt der andere keine zweite Supervisorentscheidung aus

#### Scenario: Unterbrechung während der Verarbeitung
- **WHEN** die Verarbeitung nach Übernahme und vor Bestätigung unterbrochen wird
- **THEN** bleibt die Antwort sichtbar als ungeklärt markiert
- **AND** werden mögliche bereits ausgeführte Aktionen vor einer erneuten Verarbeitung abgeglichen

### Requirement: Sichtbarer Übergabestatus und begrenzte Wiederholung
Das System SHALL Antwortspeicherung, angeforderte Wiederaufnahme und bestätigte Übernahme getrennt ausweisen. Wiederaufnahmefehler SHALL sichtbar bleiben und begrenzt wiederholbar sein, ohne dass der Nutzer die Antwort erneut eingeben muss. Ein erfolgreicher Queue-Aufruf allein SHALL keine bestätigte Übernahme bedeuten.

#### Scenario: Fehlender Daemon oder Resume-Warnung
- **WHEN** die Wiederaufnahme scheitert oder das Werkzeug trotz erfolgreichem Exit eine Resume-Warnung meldet
- **THEN** bleibt die gespeicherte Antwort erhalten und die Übergabe unbestätigt
- **AND** zeigt der Status Ursache und eine manuelle Wiederholungs- oder Übernahmemöglichkeit
- **AND** entsteht keine unbegrenzte Folge von Queue-Aufrufen

#### Scenario: Bestätigte Übernahme
- **WHEN** der zuständige Supervisor die Verarbeitung bestätigt
- **THEN** wird die Übergabe als bestätigt angezeigt und nicht erneut angefordert

### Requirement: Warten auf offene Nutzerfragen
Der Attached-Supervisor SHALL bei einer offenen Nutzerfrage den vorgesehenen Warteablauf fortführen, solange die Sitzung verfügbar ist und der Nutzer nicht abbricht. Ein Werkzeug-Yield oder Wartezeitlimit SHALL weder als Antwort noch als Anlass zum abschließenden Turnende behandelt werden.

#### Scenario: Werkzeug liefert ohne Antwort zurück
- **WHEN** ein Wartewerkzeug ohne Nutzerantwort an den Supervisor zurückgibt
- **THEN** setzt der Supervisor den Warteablauf ohne Workerstart fort
- **AND** beendet er den Turn nicht allein wegen dieser Rückgabe
