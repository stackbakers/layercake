## Purpose

Diese Fähigkeit stellt einen dienstneutralen lokalen Weg bereit, Laufzeitvariablen mit Tokens oder Schlüsseln in die Entwicklungsumgebung einzubringen.

## ADDED Requirements

### Requirement: Optionale lokale Laufzeitdatei
Das Template SHALL eine optionale `secrets.env` und eine geheimnisfreie Beispieldatei unterstützen. Die Initialisierung SHALL eine neue lokale Datei restriktiv mit Modus 0600 anlegen und vorhandene Dateien unverändert erhalten. Der allgemeine Containerbetrieb SHALL ohne Secretdatei möglich sein.

#### Scenario: Fehlende Datei
- **WHEN** das Projekt ohne `secrets.env` gestartet wird
- **THEN** startet die allgemeine Umgebung ohne erzwungene Provider-Anmeldung

#### Scenario: Erneute Initialisierung
- **WHEN** eine vorhandene `secrets.env` bei erneuter Initialisierung gefunden wird
- **THEN** bleiben Inhalt und bewusst gesetzte Werte erhalten

### Requirement: Begrenzte Laufzeitweitergabe
Secretwerte SHALL ausschließlich über die dokumentierte Umgebungsdatei-Syntax an den vorgesehenen Entwicklungsservice gelangen. Sie SHALL weder als Shellcode ausgewertet noch automatisch als Buildargumente oder an andere Dienste weitergegeben werden. Leere Template-Defaults SHALL vorhandene Secretwerte nicht verdecken.

#### Scenario: Sonderzeichen in einem Wert
- **WHEN** ein künstlicher Token mit Sonderzeichen gemäß der dokumentierten Syntax gesetzt ist
- **THEN** erhält der Entwicklungsprozess den beabsichtigten Wert ohne Befehlsausführung

#### Scenario: Build und zusätzlicher Dienst
- **WHEN** ein Image gebaut oder ein VM-/Hilfsdienst gestartet wird
- **THEN** erhält dieser die Secretwerte nicht ohne gesonderte ausdrückliche Konfiguration

### Requirement: Ausschluss aus versionierten und veröffentlichten Artefakten
Die lokale Secretdatei SHALL aus Git-Erfassung, Docker-Buildkontext, Templateausgabe und Releasearchiven ausgeschlossen sein. Allgemeine Validierung und Erfolgsberichte SHALL keine Secretwerte ausgeben; nur die geheimnisfreie Beispieldatei SHALL ausgeliefert werden.

#### Scenario: Release mit lokalen Testsecrets
- **WHEN** ein Release aus einem Checkout mit künstlichen lokalen Secretmarkern erstellt wird
- **THEN** enthält weder das Archiv noch ein Buildinput oder der normale Prüfbericht diese Marker

### Requirement: Dienstspezifische Anleitung außerhalb des Templates
Benötigte Variablennamen und Einrichtungsschritte SHALL von der jeweiligen Werkzeug- oder Skillkomponente dokumentiert werden. Die Template-Infrastruktur SHALL die Datei ohne spezielles DSH- oder Telegram-Konfigurationsschema einbinden.

#### Scenario: Neues Werkzeug mit Token
- **WHEN** ein Anwender die dokumentierte Variable eines zusätzlichen Werkzeugs in `secrets.env` einträgt
- **THEN** ist keine Änderung am generischen Templatecode erforderlich

### Requirement: Bewusste Migration und Aktivierung
Der Wechsel vorhandener DSH-/Telegram-Secretdateien zur allgemeinen Datei SHALL ausdrücklich erfolgen und bestehende Quellen erhalten. Doppelte Schlüssel SHALL ohne stilles Überschreiben gemeldet werden. Änderungen der Laufzeitwerte SHALL durch bewusste Container-Neuerstellung ohne erforderlichen Imagebau aktiviert werden können.

#### Scenario: Bestehende widersprüchliche Werte
- **WHEN** alte Secretdatei und neue `secrets.env` verschiedene Werte desselben Schlüssels enthalten
- **THEN** wird die Migration ohne Wertausgabe angehalten und keine automatische Vorrangentscheidung getroffen

#### Scenario: Token aktualisieren
- **WHEN** der Nutzer einen Token ändert und den Container bewusst neu erstellt
- **THEN** verwendet der neue Entwicklungsprozess den neuen Wert ohne Image-Rebuild
