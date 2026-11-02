# delivery-configuration Specification

## Purpose

Projektweite Agent-Delivery-Regeln werden über Git geteilt, während lokale Zustimmungen, maschinenspezifischer Zustand und Geheimnisse lokal bleiben.

## Requirements

### Requirement: Versionierbare Projektkonfiguration
Das System SHALL Projektregeln aus `.agent-delivery/config.json` lesen und Änderungen durch Einrichtung, Import, Setzen, Profile und Reset dort speichern. Die Datei SHALL regulär mit Git versionierbar sein.

#### Scenario: Teilen zwischen Klonen
- **WHEN** zwei Klone dieselbe Projektkonfiguration verwenden
- **THEN** gelten dieselben Rollen, Ressourcenregeln, Budgets und Prüfdefinitionen unabhängig von lokalen Verfügbarkeiten

#### Scenario: Änderung einer Projektregel
- **WHEN** ein Nutzer einen gültigen Budgetwert über die CLI setzt
- **THEN** ist die Änderung in `.agent-delivery/config.json` sichtbar und es wird kein vollständiger lokaler Konfigurationssnapshot geschrieben

### Requirement: Begrenzte lokale Konfiguration
Das System SHALL `.agent-delivery/config.local.json` für lokale Zustimmungen und explizit erlaubte maschinenspezifische Felder verwenden und diese Datei von Git ausschließen. Lokale Daten SHALL keine beliebigen Projektregeln überdecken.

#### Scenario: Verbotener lokaler Override
- **WHEN** die lokale Datei ein Projektbudget oder eine Rollenbindung überschreibt
- **THEN** meldet die Validierung den unzulässigen lokalen Schlüssel

#### Scenario: Lokaler Brokerpfad
- **WHEN** zwei Rechner denselben freigegebenen Broker an unterschiedlichen absoluten Pfaden installiert haben
- **THEN** wird der Programmpfad jeweils lokal gespeichert, während Hash und Prüfdefinitionen geteilt bleiben
- **AND** bindet sich die lokale Zustimmung an Pfad, Hash und Prüfdefinitionen

#### Scenario: Lokale Verfügbarkeit
- **WHEN** eine lokale Ressourcenprüfung die Verfügbarkeit aktualisiert
- **THEN** bleibt die versionierte Ressourcendefinition unverändert

### Requirement: Lokale Zustimmung bleibt lokal
Das System SHALL direkte Ausführung und Prüf-Broker nur mit passender lokaler Zustimmung erlauben. Geteilte Konfiguration oder eine sachfremde Änderung SHALL diese Zustimmung nicht erteilen.

#### Scenario: Neuer Klon
- **WHEN** die geteilte Konfiguration direkte Ausführung oder einen Broker verlangt und keine lokale Zustimmung existiert
- **THEN** stoppt der Lauf vor dieser Ausführung mit einer verständlichen Meldung

#### Scenario: Geänderter Broker
- **WHEN** Brokeridentität oder genehmigte Prüfdefinitionen nach lokaler Zustimmung geändert werden
- **THEN** gilt die bisherige Zustimmung nicht für die geänderten Einstellungen

### Requirement: Nachvollziehbare und sichere Konfigurationsübernahme
Das System SHALL bestehende lokale Attached-Konfigurationen aus dem Git-Verzeichnis verlustfrei in Projektregeln und lokale Daten aufteilen. Konflikte mit vorhandenen Zieldateien SHALL vor dem Schreiben angezeigt werden. Eine erfolgreiche Übernahme SHALL wiederholbar sein und alte Dateien nicht mehr als Override verwenden.

#### Scenario: Konfliktfreie Übernahme
- **WHEN** eine alte lokale Attached-Konfiguration existiert und keine widersprechenden Zieldaten vorliegen
- **THEN** bleiben ihre wirksamen Einstellungen und passenden lokalen Zustimmungen erhalten
- **AND** bleibt die ursprüngliche Datei als Sicherung erhalten

#### Scenario: Widersprechende Zielkonfiguration
- **WHEN** die alte Konfiguration und eine bestehende Projektdatei unterschiedliche Projektwerte enthalten
- **THEN** werden die Konflikte ohne stilles Überschreiben gemeldet und die bestehenden Dateien bleiben unverändert

### Requirement: Laufzeitdaten und Snapshots bleiben getrennt
Das System SHALL Tokens außerhalb versionierter Konfiguration halten und Laufdaten lokal speichern. Aktive Läufe SHALL ihren Konfigurationssnapshot behalten; Änderungen werden nur durch ausdrückliche Übernahme auf einen bestehenden Lauf angewendet.

#### Scenario: Projektkonfiguration während eines Laufs ändern
- **WHEN** ein Nutzer die Projektkonfiguration ändert
- **THEN** verwendet ein bestehender Lauf weiterhin seinen bisherigen Snapshot
- **AND** verwenden neue Läufe die aktualisierten Projektregeln
