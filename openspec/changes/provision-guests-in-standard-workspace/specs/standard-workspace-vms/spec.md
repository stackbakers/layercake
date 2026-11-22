## ADDED Requirements

### Requirement: Standardumgebung für Docker und KVM
Der normale Entwicklungsstart MUST vorhandenen lokalen Docker-Socket und KVM mit passenden Gruppen zugänglich machen.

#### Scenario: Einstieg in die Standard-Shell
- **WHEN** der Benutzer auf einem unterstützten Linux-Host seine normale Entwicklungsumgebung öffnet
- **THEN** erreicht der Entwicklungsbenutzer den Host-Daemon und das KVM-Gerät ohne speziellen VM-Einstieg.

### Requirement: Generischer Dialog und Bootquelle
Der Skill MUST einen Gastwunsch ohne vorgeschriebene Distribution oder Medienart vervollständigen und den Gast im QEMU-Container bereitstellen.

#### Scenario: Aufruf ohne Argumente
- **WHEN** der Nutzer `$provision-vm` ohne weiteren Kontext aufruft
- **THEN** fragt der Skill zunächst nach dem Betriebssystem. Nach einer offenen Angabe wie „Ubuntu“ schlägt er eine geeignete Version vor und klärt die Edition, sofern der Einsatzzweck sie offenlässt.

#### Scenario: Vollständiger Gastwunsch
- **WHEN** Betriebssystem, Version und Einsatzzweck aus dem Auftrag hervorgehen
- **THEN** verwendet der Skill diese Angaben, wählt ein passendes QEMU-Kürzel oder Bootmedium und schlägt die erforderlichen Ressourcen vor. Er richtet den Gast entsprechend dem Medium ein und prüft den gewünschten Zugang, bevor er Bereitschaft meldet.

### Requirement: Lebensdauer und Bereinigung
Die Provisionierung MUST Operator-VMs persistent betreiben und eine automatisch erzeugte Test-Fixture nach deren Test abbauen.

#### Scenario: Erfolg, Fehler oder Abbruch eines Tests
- **WHEN** der Testprozess endet, unterbrochen wird oder die Containererstellung teilweise fehlschlägt
- **THEN** wird ausschließlich das eigene temporäre Compose-Projekt einschließlich Container, Netzwerk und Volume abgebaut. Ein Testfehler bleibt als Fehler erkennbar. Bei erfolgreicher Bereinigung werden die lokalen Laufdateien entfernt.

#### Scenario: Gleichzeitige Operator- und Test-VMs
- **WHEN** ein automatisierter Test dasselbe Betriebssystem oder denselben Wunschnamen wie eine Operator-VM verwendet
- **THEN** erhält er einen eigenen Projektnamen, Datenträger und standardmäßig einen dynamischen Host-Port. Die Operator-VM behält Konfiguration und Daten.

#### Scenario: Daemon während des Abbaus nicht erreichbar
- **WHEN** der Testlauf seine Docker-Ressourcen nicht entfernen kann
- **THEN** meldet er einen Fehler und erhält die Konfiguration für den laufbezogenen Bereinigungsbefehl.
