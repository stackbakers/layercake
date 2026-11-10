## MODIFIED Requirements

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

## ADDED Requirements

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
