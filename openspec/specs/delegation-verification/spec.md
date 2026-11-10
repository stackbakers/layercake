# delegation-verification Specification

## Purpose

Reduce redundant delegation verification while binding completion to independently reviewed source and observed execution evidence through deterministic rules.

## Requirements

### Requirement: Unabhängiges Review mit festem Ziel
Jedes Review SHALL review-agent in frischem Kontext verwenden und den gesamten beauftragten Change gegen dieselbe festgehaltene Ausgangsbasis prüfen. Der Reviewer SHALL lesend arbeiten und alle handlungsrelevanten Befunde gemeinsam melden.

#### Scenario: Korrekturrunde
- **WHEN** der Implementierer einen Befund korrigiert hat
- **THEN** prüft ein frischer Reviewer die Korrektur und den gesamten Change auf Regressionen

#### Scenario: Vorhandene Nutzeränderungen
- **WHEN** der Arbeitsbaum beim Start bereits Änderungen enthält
- **THEN** werden diese als Ausgangsstand dokumentiert, erhalten und nicht als neue Fehler des Auftrags ausgegeben

#### Scenario: Unbegründeter Befund
- **WHEN** der Implementierer einen Befund mit Evidenz bestreitet
- **THEN** entscheidet der unabhängige Reviewer beim nächsten Review; die Koordination entfernt ihn nicht eigenmächtig

### Requirement: Abschluss ohne offene Befunde
Erfolg SHALL ein vollständiges Review ohne handlungsrelevante Befunde sowie tatsächlich erfolgreiche erforderliche Prüfungen für den gelieferten Stand voraussetzen. Ein abgebrochenes oder unvollständiges Review SHALL nicht als No findings gelten.

#### Scenario: Offener Befund
- **WHEN** ein handlungsrelevanter Befund niedriger Priorität offen bleibt
- **THEN** wird weiter korrigiert oder bei einem Abbruchgrund unvollständig abgeschlossen

#### Scenario: Geänderter Stand
- **WHEN** nach dem Review weitere Änderungen entstehen
- **THEN** werden erneutes Review und betroffene Prüfungen vor Erfolg erforderlich

#### Scenario: Fehlende Prüfung
- **WHEN** eine erforderliche Prüfung nicht ausgeführt werden kann
- **THEN** wird die Einschränkung gemeldet und kein vollständiger Erfolg behauptet

#### Scenario: Unveränderter Erfolg
- **WHEN** Review und relevante Prüfungen für den unveränderten Stand erfolgreich sind
- **THEN** werden Prüfungen nicht allein für eine zusätzliche Abschlussphase wiederholt

### Requirement: Commit vor jedem Review
Jede Implementierungs- und Reparaturrunde SHALL nach gezieltem Staging eigener Änderungen durch den Implementierer mit dem commit-Skill committed und anschließend unabhängig geprüft werden. commit SHALL ausschließlich den geprüften bestehenden Index verwenden. Fremde Änderungen SHALL erhalten bleiben.

#### Scenario: Erfolgreiche Runde
- **WHEN** eine Implementierung mit Änderungen fertig ist
- **THEN** werden eigene Änderungen gestagt, mit commit committed und Commit-ID sowie Gesamtchange an review-agent übergeben

#### Scenario: Fremder Index oder fehlgeschlagener Hook
- **WHEN** fremde Änderungen gestagt sind oder der Commit fehlschlägt
- **THEN** wird vor Review angehalten, ohne fremde Änderungen zu committen, Hooks zu umgehen oder automatisch erneut zu stagen

#### Scenario: Kein Code geändert
- **WHEN** ein Befund ausschließlich durch belegte Klarstellung geklärt werden soll
- **THEN** erfolgt kein leerer Commit und der Reviewer prüft dieselbe Commitbasis mit der neuen Evidenz
