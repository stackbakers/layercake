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

### Requirement: Konfiguration ohne Einrichtung
Der Skill SHALL Klartextaufträge und vorhandene OpenSpec-Changes ohne Runner-Einrichtung annehmen. Er SHALL die Rundengrenze und ausdrücklich gewünschte verfügbare Rollenmodelle berücksichtigen; er SHALL keine alten Runner-Konfigurationen als Freigabe verwenden.

#### Scenario: Standardaufruf
- **WHEN** ein Auftrag ohne Optionen vorliegt
- **THEN** gelten fünf Reviewrunden und die verfügbaren Agentenressourcen der Sitzung

#### Scenario: Fehlende Voraussetzung
- **WHEN** Agentendelegation oder review-agent nicht verfügbar ist
- **THEN** wird vor Implementierungsbeginn die fehlende Voraussetzung gemeldet; es gibt keinen stillen Ersatzreviewer

#### Scenario: OpenSpec-Auftrag
- **WHEN** ein vorhandener Change zur Umsetzung übergeben wird
- **THEN** werden dessen Anforderungen und Aufgaben berücksichtigt; Archivierung oder Commit erfolgen nur bei entsprechendem Auftrag

