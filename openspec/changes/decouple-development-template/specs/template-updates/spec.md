## MODIFIED Requirements

### Requirement: Projektanpassungen erhalten
Der Skill SHALL Änderungen auf einem separaten Updatebranch zusammenführen und Projektanpassungen erhalten oder Konflikte offenlegen. Projektbesessene Dateien, eigene Skills, lokale Secrets und Laufdaten SHALL erhalten bleiben; verwaltete Fremdkomponenten SHALL nur durch einen ausdrücklich beauftragten kompatiblen Komponentenwechsel aktualisiert werden.

#### Scenario: Konflikt
- **WHEN** Projekt und Vorlage dieselbe Stelle ändern
- **THEN** bleibt der Konflikt zur Klärung erhalten; Hauptbranch und lokale Zustimmungen bleiben unverändert

#### Scenario: Erweiterungen und lokale Dateien
- **WHEN** ein Projekt mit eigenen Compose-/Dockerfile-Anpassungen, externen Skills und lokaler `secrets.env` aktualisiert wird
- **THEN** bleiben diese Inhalte erhalten, sofern ihre Änderung nicht gesondert beauftragt wurde

### Requirement: Explizite Altprojektmigration
Eine Migration SHALL eine geprüfte Zuordnung zur neuen Templatebasis verlangen und fachliche Inhalte bewahren. Der Wechsel auf die neue Repository-/Variantenstruktur SHALL die bisherigen Image-, Sicherheits-, Persistenz- und Secret-Einstellungen ausdrücklich zuordnen; ein Distributionswechsel SHALL nicht automatisch erfolgen.

#### Scenario: Unklare Herkunft
- **WHEN** die bisherige Basis nicht belegbar ist
- **THEN** stoppt die Migration ohne erfundene Metadaten oder Löschung von Projektinhalten

#### Scenario: Bisheriger spezieller Sandboxbetrieb
- **WHEN** ein Projekt den bestehenden Engine-/Sandbox-Start verwendet
- **THEN** wird die Zielkonfiguration bewusst ausgewählt und der Sicherheitsmodus nicht still durch den allgemeinen Compose-Start ersetzt

#### Scenario: Bisherige Secretdateien
- **WHEN** eine Migration alte DSH-/Telegram-Dateien vorfindet
- **THEN** werden deren Übergang und mögliche Konflikte ohne Ausgabe der Werte behandelt und die Quelldateien nicht automatisch gelöscht

## ADDED Requirements

### Requirement: Getrennte Herkunfts- und Kompatibilitätsprüfung
Template- und Erweiterungsupdates SHALL ihre jeweiligen Quellenstände und Schnittstellenkompatibilität vor Änderungen prüfen. Ein ungeeigneter Zielstand SHALL ohne Teilaktualisierung der bestehenden Integration abgewiesen werden.

#### Scenario: Skill erfordert neuere Schnittstelle
- **WHEN** ein ausgewähltes Skillrelease nicht zur installierten Template-Integration passt
- **THEN** wird der erforderliche kompatible Stand gemeldet und die bestehende Konfiguration erhalten

### Requirement: Prüfung über mehrere Releasezustände
Der Updatevertrag SHALL an mindestens zwei Templatezuständen und einem separaten Erweiterungswechsel geprüft werden. Die Prüfung SHALL Projektdateien, lokale Secrets, eigene Skills und verwaltete Integrationsdateien unterscheiden.

#### Scenario: Infrastruktur und Skill unabhängig aktualisieren
- **WHEN** ein Testprojekt zuerst die Infrastruktur und anschließend ein ausgewähltes Skillpaket aktualisiert
- **THEN** ändern sich jeweils nur die beauftragten verwalteten Bereiche
- **AND** bleiben Projektanpassungen und lokale Zustände erhalten
