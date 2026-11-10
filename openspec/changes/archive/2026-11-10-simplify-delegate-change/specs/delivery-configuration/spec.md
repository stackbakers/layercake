# Spec Delta

## REMOVED Requirements

### Requirement: Versionierbare Projektkonfiguration
**Reason**: Die Runner-spezifische Verantwortung entfällt mit dem Wechsel zur sitzungsbasierten Schleife.
**Migration**: Den neuen delegate-change-Aufruf verwenden; alte private Daten bleiben unverändert. Keine Übernahme alter Budgets, Freigaben oder laufender Prozesse.

### Requirement: Begrenzte lokale Konfiguration
**Reason**: Die Runner-spezifische Verantwortung entfällt mit dem Wechsel zur sitzungsbasierten Schleife.
**Migration**: Den neuen delegate-change-Aufruf verwenden; alte private Daten bleiben unverändert. Keine Übernahme alter Budgets, Freigaben oder laufender Prozesse.

### Requirement: Lokale Zustimmung bleibt lokal
**Reason**: Die Runner-spezifische Verantwortung entfällt mit dem Wechsel zur sitzungsbasierten Schleife.
**Migration**: Den neuen delegate-change-Aufruf verwenden; alte private Daten bleiben unverändert. Keine Übernahme alter Budgets, Freigaben oder laufender Prozesse.

### Requirement: Nachvollziehbare und sichere Konfigurationsübernahme
**Reason**: Die Runner-spezifische Verantwortung entfällt mit dem Wechsel zur sitzungsbasierten Schleife.
**Migration**: Den neuen delegate-change-Aufruf verwenden; alte private Daten bleiben unverändert. Keine Übernahme alter Budgets, Freigaben oder laufender Prozesse.

### Requirement: Laufzeitdaten und Snapshots bleiben getrennt
**Reason**: Die Runner-spezifische Verantwortung entfällt mit dem Wechsel zur sitzungsbasierten Schleife.
**Migration**: Den neuen delegate-change-Aufruf verwenden; alte private Daten bleiben unverändert. Keine Übernahme alter Budgets, Freigaben oder laufender Prozesse.

## ADDED Requirements

### Requirement: Aufwandsbezogene Rollenwahl
Der Supervisor SHALL Implementierer je Runde aus GPT-6.1 Terra oder Sol Low/Medium/High nach Aufwand wählen. Das erste Review SHALL GPT-6 Astra High ausführen; spätere Reviews SHALL Astra Low/Medium/High nach Aufwand ausführen. GPT-6.1 Sol High SHALL als Supervisor empfohlen werden, ohne einen Modellwechsel vorzutäuschen.

#### Scenario: Fehlerbehebung
- **WHEN** Reviewbefunde zur Reparatur vorliegen
- **THEN** wählt und begründet der Supervisor Implementierermodell und Aufwand erneut

#### Scenario: Nicht verfügbares Modell
- **WHEN** ein erforderliches Modell nicht verfügbar ist
- **THEN** wird die Einschränkung gemeldet und kein anderes Modell stillschweigend eingesetzt

### Requirement: Einstieg ohne Runner-Konfiguration
Der Skill SHALL Klartextaufträge und vorhandene OpenSpec-Changes ohne Runner-Einrichtung annehmen und commit, review-agent sowie Agentenwerkzeuge vor Implementierung prüfen. Telegram SHALL ausschließlich lokal konfiguriert werden; alte Runnerfreigaben gelten nicht weiter.

#### Scenario: Fehlender Skill
- **WHEN** commit oder review-agent nicht verfügbar ist
- **THEN** wird vor Implementierungsbeginn die fehlende Voraussetzung gemeldet
