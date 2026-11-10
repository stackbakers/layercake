# Spec Delta

## REMOVED Requirements

### Requirement: Ausschließlich Attached-Supervision
**Reason**: Die Runner-spezifische Verantwortung entfällt mit dem Wechsel zur sitzungsbasierten Schleife.
**Migration**: Den neuen delegate-change-Aufruf verwenden; alte private Daten bleiben unverändert. Keine Übernahme alter Budgets, Freigaben oder laufender Prozesse.

### Requirement: Unabhängiger Telegram-Empfänger
**Reason**: Die Runner-spezifische Verantwortung entfällt mit dem Wechsel zur sitzungsbasierten Schleife.
**Migration**: Den neuen delegate-change-Aufruf verwenden; alte private Daten bleiben unverändert. Keine Übernahme alter Budgets, Freigaben oder laufender Prozesse.

### Requirement: Explizite Bindung an dieselbe Unterhaltung
**Reason**: Die Runner-spezifische Verantwortung entfällt mit dem Wechsel zur sitzungsbasierten Schleife.
**Migration**: Den neuen delegate-change-Aufruf verwenden; alte private Daten bleiben unverändert. Keine Übernahme alter Budgets, Freigaben oder laufender Prozesse.

### Requirement: Dauerhafte Antwortübergabe
**Reason**: Die Runner-spezifische Verantwortung entfällt mit dem Wechsel zur sitzungsbasierten Schleife.
**Migration**: Den neuen delegate-change-Aufruf verwenden; alte private Daten bleiben unverändert. Keine Übernahme alter Budgets, Freigaben oder laufender Prozesse.

### Requirement: Gemeinsame Übernahme durch wartenden und reaktivierten Agenten
**Reason**: Die Runner-spezifische Verantwortung entfällt mit dem Wechsel zur sitzungsbasierten Schleife.
**Migration**: Den neuen delegate-change-Aufruf verwenden; alte private Daten bleiben unverändert. Keine Übernahme alter Budgets, Freigaben oder laufender Prozesse.

### Requirement: Sichtbarer Übergabestatus und begrenzte Wiederholung
**Reason**: Die Runner-spezifische Verantwortung entfällt mit dem Wechsel zur sitzungsbasierten Schleife.
**Migration**: Den neuen delegate-change-Aufruf verwenden; alte private Daten bleiben unverändert. Keine Übernahme alter Budgets, Freigaben oder laufender Prozesse.

### Requirement: Warten auf offene Nutzerfragen
**Reason**: Die Runner-spezifische Verantwortung entfällt mit dem Wechsel zur sitzungsbasierten Schleife.
**Migration**: Den neuen delegate-change-Aufruf verwenden; alte private Daten bleiben unverändert. Keine Übernahme alter Budgets, Freigaben oder laufender Prozesse.

## ADDED Requirements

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
- **WHEN** eine andere Sitzung gebunden wird
- **THEN** werden alte offene Nachrichten nicht automatisch in deren Auftrag übernommen

#### Scenario: Stoppen
- **WHEN** der Supervisor eine Stop- oder Pausenweisung übernimmt
- **THEN** startet er keinen weiteren Arbeitsschritt und meldet den aktuellen Stand; Plattformfreigaben werden nicht umgangen
