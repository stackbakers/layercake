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

### Requirement: Begrenzte Fortsetzung
Die Sitzung SHALL bei Rundengrenze, Stagnation, fehlender Freigabe oder Infrastrukturblocker mit offenen Befunden und konkretem Grund anhalten; sie SHALL keinen Erfolg behaupten.

#### Scenario: Rundengrenze
- **WHEN** fünf Reviews ohne Abschluss erfolgt sind und keine andere Grenze vereinbart wurde
- **THEN** endet die automatische Schleife mit einem unvollständigen Ergebnis

#### Scenario: Stagnation
- **WHEN** derselbe Befund nach zwei Korrekturversuchen ohne belegbaren Fortschritt fortbesteht
- **THEN** wird die Schleife als blockiert gemeldet

#### Scenario: Unterbrechung
- **WHEN** die Sitzung endet oder der Nutzer abbricht
- **THEN** startet kein Hintergrundprozess; eine spätere Fortsetzung erfordert erneute Prüfung von Auftrag, Arbeitsstand und bisherigen Befunden

