# bounded-premium-execution Specification

## Purpose

Der Attached-Supervisor kann bereits erlaubte Premium-Ausnahmen selbstständig und nachvollziehbar für begrenzte Implementierungsaufrufe einsetzen.

## Requirements

### Requirement: Eigenständige Premium-Ausnahme
Der Supervisor SHALL eine gültige Premium-Ausnahme ohne zusätzliche Nutzerfrage ausführen dürfen, wenn Ressource, Zweck, Schreibbereich und alle konfigurierten Grenzen dies erlauben. Die Entscheidung SHALL Begründung, Alternativen und Rückkehr zur regulären Ressourcenauswahl dokumentieren.

#### Scenario: Erlaubte Ausnahme
- **WHEN** der Supervisor eine vollständig begründete Ausnahme für eine erlaubte Implementierungsressource innerhalb aller Limits übermittelt
- **THEN** wird der Implementierungsaufruf ohne zusätzliche Bestätigungsabfrage ausgeführt
- **AND** wird die Entscheidung mit Ressourcenwahl und Begrenzung protokolliert

### Requirement: Bestehende Grenzen bleiben verbindlich
Das System SHALL die Premium-Policy, Ressourcenbindung, Aufruf- und Zeitgrenzen, Schreibbereiche und Gesamtbudgets weiterhin erzwingen. Die Standardwerte SHALL ein Premium-Aufruf und zehn Minuten pro Premium-Aufruf bleiben.

#### Scenario: Verbotene oder ausgeschöpfte Ausnahme
- **WHEN** die Policy Premium verbietet, die Ressource unzulässig ist oder ein erforderliches Budget ausgeschöpft ist
- **THEN** startet kein Premium-Aufruf und die Begrenzung wird gemeldet
- **AND** erhöht der Supervisor keine harten Grenzen eigenmächtig

#### Scenario: Fehlende Begründung
- **WHEN** eine Ausnahme erforderliche Begründung oder Evidenz nicht enthält
- **THEN** wird die Entscheidung vor dem Aufruf abgelehnt

### Requirement: Begrenzung auf den genehmigten Aufruf
Das System SHALL eine Premium-Ausnahme nur für ihren vorgesehenen Implementierungsaufruf anwenden. Weitere Aufrufe benötigen jeweils eine gültige Ausnahme innerhalb des verbleibenden Budgets. Die Ausnahme SHALL keine privilegierten Betriebssystemaktionen freigeben.

#### Scenario: Nachfolgender Aufruf
- **WHEN** ein Premium-Aufruf beendet ist und weitere Implementierungsarbeit folgt
- **THEN** gilt wieder die reguläre Ressourcenauswahl, sofern keine weitere gültige Ausnahme vorliegt

#### Scenario: Privilegierte Aktion
- **WHEN** ein Premium-Implementierer eine gesondert freigabepflichtige Aktion benötigt
- **THEN** ersetzt die Premium-Ausnahme die dafür geltende Freigabe nicht
