## Purpose

Diese Fähigkeit definiert die optionale, versionierte Bereitstellung vollständiger Skillpakete einschließlich ihrer Werkzeuge, Konfigurationen und Laufzeitintegration.

## ADDED Requirements

### Requirement: Vollständige Skillpakete aus separater Quelle
Allgemeine Skills SHALL einzeln aus einem separaten versionierten Repository auswählbar sein. Ein Paket SHALL seine Anleitung, Skripte, Ressourcen, Provideradapter und erforderlichen Integrationsfragmente vollständig enthalten; das Projekt SHALL die verwendete Herkunft nachweisen.

#### Scenario: Auswahl eines Skills
- **WHEN** ein Projekt einen Skill aus einer festgelegten Revision übernimmt
- **THEN** sind alle benötigten Paketressourcen ohne Links in den Quellcheckout verfügbar
- **AND** werden ungewählte Skills nicht automatisch installiert

### Requirement: Connector und Konfiguration gehören zum Skill
Anwendungsspezifische Connectoren, Variablendefinitionen, Bindungsanleitungen und Konfigurationsvorlagen SHALL im jeweiligen Skillpaket gepflegt werden. Das Template SHALL nur allgemeine Mechanismen zum Einbinden der ausgewählten Pakete bereitstellen.

#### Scenario: Telegram-Integration
- **WHEN** `delegate-change` eingebunden wird
- **THEN** stammen Connector, Telegram-Konfiguration und Diagnosen aus derselben Skillrevision
- **AND** enthält die generische Template-Infrastruktur keine eigene Telegram-Implementierung oder Telegram-spezifische Secretdatei-Anbindung

### Requirement: Vorbereitete Laufzeitintegration
Die Auswahl einer unterstützten Skillintegration SHALL die dokumentierten Werkzeuge und Containerfragmente bereitstellen, ohne deren manuelle Rekonstruktion pro Projekt zu verlangen. Benötigte Hostfähigkeiten und effektive Laufzeitrechte SHALL sichtbar bleiben; unbekannte oder inkompatible Integrationen SHALL verständlich scheitern.

#### Scenario: VM-Unterstützung auswählen
- **WHEN** `provision-vm` mit unterstützter Integration gewählt wird
- **THEN** werden Python, Docker CLI/Compose und die konfigurierte Host-Daemon-Anbindung vorbereitet
- **AND** erzeugt der Skill die VM-spezifische Konfiguration weiterhin selbst

#### Scenario: Geräte gehören zur VM
- **WHEN** die VM-Integration den Entwicklungscontainer vorbereitet
- **THEN** werden KVM/TUN und `NET_ADMIN` nicht automatisch diesem Entwicklungscontainer zugewiesen
- **AND** bleiben geeigneter Host und konkrete Freigabe Voraussetzungen des eigentlichen VM-Starts

### Requirement: Native Plattformfähigkeiten nachweisen
Delegationsskills SHALL benötigte native Agenten-, Review- und Queue-Funktionen in der tatsächlichen Zielumgebung prüfen. Der mit Codex bereitgestellte `review-agent` SHALL nicht als eigener Ersatzskill kopiert werden. Andere Provider SHALL nur nach nachgewiesenem äquivalentem Ablauf als unterstützt gelten.

#### Scenario: Native Codex-Reviewfähigkeit
- **WHEN** Delegation in einer Codex-Umgebung gestartet wird
- **THEN** werden der auflösbare `review-agent`, weitere erforderliche Skills und native Agentenfunktionen geprüft

#### Scenario: Andere Plattform ohne bestätigte Reviewfunktion
- **WHEN** die gewählte Plattform keine bestätigte benötigte Reviewfunktion bereitstellt
- **THEN** wird Delegation mit einer konkreten Voraussetzungsmeldung gestoppt, ohne einen Ersatzablauf zu erfinden
- **AND** bleibt die allgemeine Entwicklungsumgebung benutzbar

### Requirement: Telegram-Verhalten und Zustand erhalten
Die Auslagerung SHALL das Telegram-Feature von `delegate-change` einschließlich kontrollierter Bindungsübernahme, Inbox/Outbox, Claims und dokumentierter lokaler Fortsetzung erhalten. Ein allgemeiner Containerstart SHALL weder eine neue Autorisierung erfinden noch einen konkurrierenden Empfänger starten.

#### Scenario: Connector aktualisieren
- **WHEN** die Skillrevision bei vorhandener Telegram-Bindung aktualisiert wird
- **THEN** bleiben offene Nachrichten, Claims und Bindungsdaten erhalten und die vorhandenen Übergaberegeln gelten weiter

#### Scenario: Noch keine Telegram-Einrichtung
- **WHEN** ein Projekt ohne Token oder autorisierte Bindung startet
- **THEN** wird kein Telegram-Empfänger automatisch autorisiert gestartet
- **AND** meldet ein späterer Delegationsaufruf die fehlende Einrichtung gemäß seinem bestehenden lokalen Fortsetzungsvertrag

### Requirement: Unabhängige Skillupdates mit Eigentumsschutz
Skillupdates SHALL die Herkunft und Kompatibilität prüfen und fremde Skills oder lokale Änderungen an importierten Dateien erhalten. Templateupdates SHALL allgemeine Skillrevisionen nicht ungefragt ändern.

#### Scenario: Namenskollision
- **WHEN** ein importierter Skill einen vorhandenen eigenen Projektskill gleichen Namens ersetzen würde
- **THEN** wird die Änderung vor dem Überschreiben abgebrochen und der Konflikt gemeldet

#### Scenario: Inkompatibles Paket
- **WHEN** die gewählte Skillrevision die vorhandene Integrationsschnittstelle nicht unterstützt
- **THEN** bleiben der bisherige Skillstand und die bisherige Containerkonfiguration erhalten
