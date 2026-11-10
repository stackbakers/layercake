# delegation-resource-retention Specification

## Purpose

Reclaim whole completed delegation runs with conservative ownership and recovery protection, using a small serialized maintenance model.

## Requirements

### Requirement: Altdaten bleiben erhalten
Der neue Skill SHALL vorhandene private Runner-Daten unverändert lassen und SHALL weder automatische Migration noch Bereinigung oder Wiederaufnahme alter Runs anbieten.

#### Scenario: Umstieg
- **WHEN** private JSON- oder SQLite-Läufe existieren
- **THEN** bleiben sie erhalten und werden vom neuen Ablauf nicht gelesen oder ausgeführt

#### Scenario: Alter Prozess aktiv
- **WHEN** beim Umstieg ein alter Runner oder Telegram-Empfänger aktiv ist
- **THEN** wird der Wechsel bis zu dessen autorisiertem Ende angehalten; kein Prozess wird ungefragt beendet
