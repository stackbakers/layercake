# template-generation Specification

## Purpose

Diese Fähigkeit definiert die verlässliche und nachvollziehbare Nutzung der Projektvorlage im Lebenszyklus abgeleiteter Projekte.

## Requirements

### Requirement: Versionierte Erzeugung
Die Generierung SHALL aus einer ausdrücklich gewählten Releaseversion ein Projekt mit nachvollziehbarer Herkunft und Antworten erzeugen, ohne die Entwicklungshistorie zu übernehmen.

#### Scenario: Neue Instanz
- **WHEN** ein gültiger Projektname und Release angegeben sind
- **THEN** entsteht nur der Vorlageninhalt mit Update-Metadaten und ohne .git-Verzeichnis der Quelle

### Requirement: Validierung vor Ausgabe
Die Generierung SHALL ungültige Projektnamen und nicht unterstützte Generatorversionen vor Projektänderungen ablehnen.

#### Scenario: Ungültiger Name
- **WHEN** ein Name Pfadtrenner enthält
- **THEN** wird die Eingabe mit einer verständlichen Meldung abgewiesen

### Requirement: Geprüftes Releaseartefakt
Ein Release SHALL ein Archiv ohne Git-Verzeichnis und lokale Daten sowie Herkunft und Prüfsumme bereitstellen; gleiche Quelle, Antworten und Werkzeugversion SHALL denselben Dateibaum ergeben.

#### Scenario: Archivprüfung
- **WHEN** ein Releasearchiv entpackt wird
- **THEN** entspricht sein Inhalt einer frischen Generierung derselben Version und Antworten

### Requirement: Updatefähige Basis
Ein erzeugtes Projekt SHALL nach eigener Git-Initialisierung auf eine neuere Vorlage aktualisierbar sein.

#### Scenario: Zwei Releases
- **WHEN** ein Projekt der Version A eine lokale Anpassung besitzt und auf B aktualisiert wird
- **THEN** bleibt die Anpassung erhalten oder wird als Konflikt sichtbar

### Requirement: Einfacher Make-Einstieg
Das Entwicklungsrepository SHALL `make generate NAME=… REF=… OUT=…` und `make release NAME=… REF=… OUT=…` anbieten. SOURCE SHALL optional die Quelle überschreiben; Standard SHALL der aktuelle Template-Checkout sein. REF SHALL ein explizites stabiles Release sein. Fehlende Parameter SHALL verständlich und ohne Ausgabeänderung abgewiesen werden.

#### Scenario: Projekt generieren
- **WHEN** gültige Parameter und ein neuer Zielordner mit vorhandenem Parent angegeben werden
- **THEN** entsteht eine versionierte Projektinstanz mit den bestehenden Herkunftsprüfungen

#### Scenario: Parameter fehlt
- **WHEN** NAME, REF oder OUT fehlt
- **THEN** endet der Aufruf erfolglos mit einem Aufrufbeispiel, bevor ein Build oder Render startet

#### Scenario: Releasebundle erzeugen
- **WHEN** make release mit gültigen Parametern aufgerufen wird
- **THEN** entstehen Archiv, Manifest und Prüfsummen gemäß dem bestehenden Releasevertrag

### Requirement: Temporäre Toolchain
Generierung, Releasebundles und Root-Testtargets SHALL ihre Toolchain in einem temporären Docker-Container ausführen. Der dokumentierte Hostablauf SHALL ohne lokale Python-, Git- oder Copier-Installation auskommen. Root-bootstrap SHALL das Image vorbereiten. Container SHALL nach Ende entfernt und Fehlerstatus an Make weitergegeben werden.

#### Scenario: Frischer Host
- **WHEN** ein Checkout, Make, POSIX-Shell und ein erreichbarer lokaler Docker-Daemon verfügbar sind
- **THEN** kann make bootstrap die Toolchain vorbereiten und make generate diese ohne lokale .venv verwenden

#### Scenario: Tests laufen
- **WHEN** make check oder make test im Template-Root ausgeführt wird
- **THEN** laufen die vorhandenen Prüfungen im Toolchain-Container und Fehlschläge führen zu einem fehlgeschlagenen Make-Aufruf
- **AND** werden umgebungsbedingt ausgelassene Prüfungen sichtbar ausgewiesen

### Requirement: Sichere Container-Ausgabe und Herkunft
Die Container-Ausführung SHALL Ausgabe mit UID/GID des aufrufenden Hostbenutzers erzeugen, vorhandene Ziele erhalten und Quellzugriffe schreibgeschützt halten. Persistierte Quellen SHALL auch nach Containerende auflösbare Hostpfade oder Git-Adressen sein. Argumentwerte SHALL ohne Shell-Auswertung weitergegeben werden.

#### Scenario: Lokale Quelle und Pfad mit Leerzeichen
- **WHEN** eine lokale Quelle und ein Ausgabeparent mit Leerzeichen verwendet werden
- **THEN** wird das richtige Ziel mit Hostbenutzerrechten erzeugt und dessen Metadaten enthalten den dauerhaften lokalen Quellpfad

#### Scenario: Existierendes Ziel
- **WHEN** OUT bereits existiert, auch als leerer Ordner oder Symlink
- **THEN** schlägt die Generierung fehl und bestehende Inhalte bleiben erhalten

#### Scenario: Begrenzte Containerrechte
- **WHEN** eine Toolchainoperation startet
- **THEN** erhält sie weder Docker-Socket noch privilegierten Modus, Host-Namensräume oder zusätzliche Geräte und Capabilities

### Requirement: Dokumentierter Ausführungsort
Die Dokumentation SHALL Hostbefehle für die Toolchain, deren Voraussetzungen und Parameter sowie Containerlebenszyklus und Ausgabeorte erklären. Sie SHALL Updates dem bestehenden Skill im Zielrepository zuordnen und Toolchainoperationen von Projekt-Docker-Build und Hosteinrichtung unterscheiden.

#### Scenario: Einstieg über README
- **WHEN** ein Nutzer dem Generierungs-Quickstart folgt
- **THEN** verwendet er Make auf dem Host und benötigt keine manuell vorbereitete Python-Umgebung
- **AND** findet er den Updateablauf im Zielrepository und die separate Anleitung zum Start der generierten Entwicklungsumgebung
