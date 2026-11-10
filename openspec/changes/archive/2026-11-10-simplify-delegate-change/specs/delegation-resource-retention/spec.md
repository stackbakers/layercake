# Spec Delta

## REMOVED Requirements

### Requirement: Artifacts belong to a single run
**Reason**: Die Runner-spezifische Verantwortung entfällt mit dem Wechsel zur sitzungsbasierten Schleife.
**Migration**: Den neuen delegate-change-Aufruf verwenden; alte private Daten bleiben unverändert. Keine Übernahme alter Budgets, Freigaben oder laufender Prozesse.

### Requirement: Only finalized unprotected new-format runs are eligible
**Reason**: Die Runner-spezifische Verantwortung entfällt mit dem Wechsel zur sitzungsbasierten Schleife.
**Migration**: Den neuen delegate-change-Aufruf verwenden; alte private Daten bleiben unverändert. Keine Übernahme alter Budgets, Freigaben oder laufender Prozesse.

### Requirement: Maintenance is serialized with execution
**Reason**: Die Runner-spezifische Verantwortung entfällt mit dem Wechsel zur sitzungsbasierten Schleife.
**Migration**: Den neuen delegate-change-Aufruf verwenden; alte private Daten bleiben unverändert. Keine Übernahme alter Budgets, Freigaben oder laufender Prozesse.

### Requirement: Run deletion is recoverable and identity checked
**Reason**: Die Runner-spezifische Verantwortung entfällt mit dem Wechsel zur sitzungsbasierten Schleife.
**Migration**: Den neuen delegate-change-Aufruf verwenden; alte private Daten bleiben unverändert. Keine Übernahme alter Budgets, Freigaben oder laufender Prozesse.

### Requirement: Accounting and reserve checks bound allocation
**Reason**: Die Runner-spezifische Verantwortung entfällt mit dem Wechsel zur sitzungsbasierten Schleife.
**Migration**: Den neuen delegate-change-Aufruf verwenden; alte private Daten bleiben unverändert. Keine Übernahme alter Budgets, Freigaben oder laufender Prozesse.

## ADDED Requirements

### Requirement: Altdaten bleiben erhalten
Der neue Skill SHALL vorhandene private Runner-Daten unverändert lassen und SHALL weder automatische Migration noch Bereinigung oder Wiederaufnahme alter Runs anbieten.

#### Scenario: Umstieg
- **WHEN** private JSON- oder SQLite-Läufe existieren
- **THEN** bleiben sie erhalten und werden vom neuen Ablauf nicht gelesen oder ausgeführt

#### Scenario: Alter Prozess aktiv
- **WHEN** beim Umstieg ein alter Runner oder Telegram-Empfänger aktiv ist
- **THEN** wird der Wechsel bis zu dessen autorisiertem Ende angehalten; kein Prozess wird ungefragt beendet

