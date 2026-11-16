## MODIFIED Requirements

### Requirement: Abgegrenzte Auslieferung
Das Template SHALL ausschließlich freigegebene Projektdateien und ausdrücklich ausgewählte, versionierte Erweiterungen enthalten; Entwicklungs-Specs, Changes, Testabhängigkeiten, lokale Zustimmungen, Secrets und Laufdaten SHALL ausgeschlossen sein. Skill-eigene Connectoren und Konfigurationsvorlagen SHALL nur über das ausgewählte Skillpaket ausgeliefert werden.

#### Scenario: Frisches Projekt
- **WHEN** ein Projekt aus der Vorlage entsteht
- **THEN** enthält es weder die Delivery-Regeln noch die OpenSpec-Inhalte der Template-Entwicklung

#### Scenario: Delegationspaket ausgewählt
- **WHEN** ein Nutzer `delegate-change` auswählt
- **THEN** enthält das Projekt dessen freigegebene Paketinhalte mit Herkunftsnachweis, aber keine private Telegram-Bindung oder Quelldaten des Entwicklungsprojekts

### Requirement: Eigenständige Nutzung
Die ausgelieferten Start- und Buildwerkzeuge SHALL ohne Zugriff auf das Entwicklungsrepository funktionieren. Generierte Projekte SHALL weder benachbarte Checkouts unter `/workspace` oder `/devenv` noch einen Editor benötigen; ausdrücklich ausgewählte externe Quellen SHALL materialisiert oder als erreichbare versionierte Abhängigkeit dokumentiert sein.

#### Scenario: Getrennter Pfad
- **WHEN** die Vorlage außerhalb des Quellrepositorys liegt
- **THEN** lösen Docker-COPY, Skill-Links und Make-Aufrufe ausschließlich vorhandene Projektdateien oder dokumentierte externe Voraussetzungen auf

### Requirement: Getrennte Projektanpassungen
Die Vorlage SHALL dokumentierte Erweiterungspunkte für Projektpakete, Compose-Dienste und Make-Ziele anbieten. Projektkonfiguration, eigene Dockerfiles und Projektziele SHALL nach initialer Erzeugung projektbesessen sein; verwaltete Infrastruktur und importierte Komponenten SHALL getrennt ausgewiesen werden.

#### Scenario: Projekt erweitert Umgebung
- **WHEN** ein Projekt zusätzliche Dienste und Prüfungen definiert
- **THEN** kann es diese ohne Änderung der zentral gepflegten Infrastruktur ergänzen

#### Scenario: Template aktualisieren
- **WHEN** ein Templateupdate eine neue Infrastrukturversion bereitstellt
- **THEN** werden projektbesessene Dateien nicht als gewöhnliche Template-Boilerplate überschrieben
- **AND** werden erforderliche Schnittstellenänderungen durch einen dokumentierten Migrationsweg behandelt

## ADDED Requirements

### Requirement: Keine persönliche Pflichtausstattung
Das allgemeine Template SHALL ohne persönliche Dotfiles, privates Core-Image, konkrete Chatbindung oder gemeinsam genutztes Host-Home nutzbar sein. Persönliche Erweiterungen SHALL ausdrücklich auswählbar sein.

#### Scenario: Fremder Nutzer
- **WHEN** ein Nutzer ohne Zugriff auf persönliche Quellen eine öffentliche Standardausgestaltung erzeugt
- **THEN** kann er die Umgebung nach den dokumentierten öffentlichen Voraussetzungen starten

### Requirement: Repositorygebundener Update-Skill
`template-update` SHALL im Template-Repository gepflegt und mit dessen Release ausgeliefert werden. Das allgemeine Skill-Repository SHALL keine konkurrierende Implementierung oder Aktualisierung dieses Skills bereitstellen.

#### Scenario: Allgemeines Skillupdate
- **WHEN** ein Projekt seine externen Skills aktualisiert
- **THEN** bleiben Implementierung und Versionszuordnung von `template-update` beim installierten Template-Release
