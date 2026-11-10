# attached-supervision Specification

## Purpose

Die aufrufende Sitzung koordiniert Agent-Delivery-Läufe und übernimmt validierte Supervisorentscheidungen ohne separaten Supervisorprozess.

## Requirements

### Requirement: Automatische Implementierungs-Reviewschleife
Die aktive Sitzung SHALL einen Implementierer und unabhängige Reviewer koordinieren und Befunde ohne routinemäßige Nutzerbestätigung zurückgeben. Nur der Implementierer darf Produktivcode ändern.

#### Scenario: Befunde vorhanden
- **WHEN** ein Reviewer handlungsrelevante Befunde meldet
- **THEN** erhält der Implementierer alle Befunde und liefert Korrekturen für ein erneutes Review

#### Scenario: Sauberer Durchlauf
- **WHEN** das erste Review keine Befunde meldet und die erforderlichen Prüfungen erfolgreich sind
- **THEN** endet der Auftrag ohne zusätzliches Abschlussreview

### Requirement: Fortsetzung ohne künstliche Limits
Die Sitzung SHALL ohne Zeit- und Rundengrenzen bis zu einem vollständigen Review ohne offene Findings fortsetzen. Sie SHALL nur bei Nutzerunterbrechung, erforderlicher fehlender Freigabe oder tatsächlichem Blocker anhalten und dann keinen Erfolg behaupten.

#### Scenario: Viele Reparaturrunden
- **WHEN** nach fünf oder mehr Reviews Findings verbleiben
- **THEN** läuft die Schleife weiter; bei Stagnation werden Diagnose und Modellwahl angepasst

#### Scenario: Langer Aufruf
- **WHEN** Implementierung oder Review länger dauert
- **THEN** wird wegen der Laufzeit kein Worker beendet; Status und Telegram bleiben bedienbar, soweit Werkzeuge es erlauben

### Requirement: Telegram-Nachrichten an den Supervisor
Das System SHALL Statusmeldungen senden und beliebige Textnachrichten des gebundenen privaten Chats und Benutzers dauerhaft für denselben Supervisor queuen. Token SHALL außerhalb versionierter Dateien bleiben. Queue-Annahme SHALL nicht als Bearbeitung gelten.

#### Scenario: Freitext während Implementierung
- **WHEN** eine autorisierte Nachricht während eines Agentenaufrufs eingeht
- **THEN** bleibt sie erhalten und wird dem gebundenen Supervisor zur Bearbeitung angeboten

#### Scenario: Ausfall und Duplikat
- **WHEN** die Plattformqueue ausfällt oder dasselbe Telegram-Update erneut eintrifft
- **THEN** bleibt die Nachricht offen, der Fehler sichtbar und es entsteht kein zweiter Inbox-Auftrag

#### Scenario: Fremder Absender
- **WHEN** ein nicht gebundener Benutzer oder Chat eine Nachricht sendet
- **THEN** entsteht keine Supervisorweisung

#### Scenario: Sitzung wechselt
- **WHEN** eine andere Sitzung über eine neue Bindung statt einer Übernahme gebunden wird
- **THEN** werden alte offene Nachrichten nicht automatisch in deren Auftrag übernommen

#### Scenario: Stoppen
- **WHEN** der Supervisor eine Stop- oder Pausenweisung übernimmt
- **THEN** startet er keinen weiteren Arbeitsschritt und meldet den aktuellen Stand; Plattformfreigaben werden nicht umgangen

### Requirement: Telegram bei jedem Delegationsaufruf
Jeder delegate-change-Aufruf SHALL vor Implementierungsbeginn die Telegram-Bridge prüfen und verwenden oder die bestehende autorisierte Projektbindung übernehmen. Ohne funktionsfähige Bridge SHALL die Sitzung mit ausdrücklichem Hinweis lokal weiterarbeiten. Zustellung SHALL nur nach Transportbestätigung behauptet werden.

#### Scenario: Bestehende Sitzung
- **WHEN** dieselbe Sitzung bereits gebunden ist
- **THEN** wird die Bridge weiterverwendet und kein konkurrierender Empfänger gestartet

#### Scenario: Fehlende Einrichtung
- **WHEN** Token, autorisierte Bindungsdaten oder Transportverfügbarkeit fehlen
- **THEN** wird die Einschränkung gemeldet und lokal weitergearbeitet, ohne fremde Absender automatisch zu autorisieren

### Requirement: Übernahme der Projektbindung
Eine Übernahme SHALL bestehende Chat-, Benutzer- und Botautorisierung sowie Nachrichten, Claims und Cursor erhalten. Sie SHALL dasselbe Projekt und Codex-Profil sowie freie Empfängersperren voraussetzen. Alte Supervisoraufrufe SHALL danach abgewiesen werden.

#### Scenario: Sitzungsübernahme
- **WHEN** ein neuer Supervisor die bestehende Bindung übernimmt
- **THEN** bleiben offene Nachrichten erreichbar und werden nach Abgleich tatsächlicher Bearbeitung übernommen, ohne Claims blind erneut auszuführen

#### Scenario: Empfänger läuft
- **WHEN** ein Empfänger die Sperre hält
- **THEN** wird die Übernahme abgewiesen; nur ein kontrollierbarer Empfänger wird geordnet beendet, bevor die Übernahme erneut versucht wird

#### Scenario: Unpassende Identität
- **WHEN** Bot oder Codex-Profil nicht zur Bindung passen
- **THEN** bleibt die bestehende Bindung unverändert und die Übernahme scheitert sichtbar
