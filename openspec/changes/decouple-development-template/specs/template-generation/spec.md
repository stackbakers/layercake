## MODIFIED Requirements

### Requirement: Einfacher Make-Einstieg
Das Entwicklungsrepository SHALL `make generate NAME=… REF=… OUT=…` und `make release NAME=… REF=… OUT=…` anbieten. SOURCE SHALL optional die Quelle überschreiben; Standard SHALL der aktuelle Template-Checkout sein. REF SHALL ein explizites stabiles Release sein. VARIANT SHALL optional `debian`, `alpine` oder `custom` wählen; Standard SHALL `debian` sein. Fehlende Pflichtparameter oder ungültige Auswahlen SHALL verständlich und ohne Ausgabeänderung abgewiesen werden.

#### Scenario: Projekt generieren
- **WHEN** gültige Parameter und ein neuer Zielordner mit vorhandenem Parent angegeben werden
- **THEN** entsteht eine versionierte Projektinstanz mit den bestehenden Herkunftsprüfungen

#### Scenario: Parameter fehlt
- **WHEN** NAME, REF oder OUT fehlt
- **THEN** endet der Aufruf erfolglos mit einem Aufrufbeispiel, bevor ein Build oder Render startet

#### Scenario: Releasebundle erzeugen
- **WHEN** make release mit gültigen Parametern aufgerufen wird
- **THEN** entstehen Archiv, Manifest und Prüfsummen gemäß dem bestehenden Releasevertrag

#### Scenario: Variante wählen
- **WHEN** eine unterstützte Variante ausgewählt wird
- **THEN** werden deren konkrete Projektdateien erzeugt und die Auswahl in den Erzeugungsmetadaten erhalten
- **AND** wird eine unbekannte Variante vor Ausgabeänderungen abgewiesen

## ADDED Requirements

### Requirement: Ein gemeinsames Grundgerüst für Varianten
Debian-, Alpine- und Custom-Ausgestaltungen SHALL aus derselben versionierten Templatequelle entstehen. Distributionsspezifische Vorgaben SHALL die gemeinsame Infrastruktur ergänzen, ohne getrennte Kopien ihres Verhaltens zu erfordern.

#### Scenario: Gemeinsame Fehlerkorrektur
- **WHEN** eine allgemeine Start- oder Workspace-Korrektur im Template erfolgt
- **THEN** erhalten neu erzeugte Debian- und Alpine-Projekte dieselbe Korrektur

### Requirement: Versionierte Auswahl externer Komponenten
Die Generierung SHALL ausgewählte Werkzeug- und Skillquellen auf konkrete Revisionen auflösen und deren freigegebene Dateien mit Herkunftsnachweis bereitstellen. Fremde Git-Verzeichnisse, Secrets und Laufdaten SHALL nicht übernommen werden.

#### Scenario: Lokale Entwicklung ohne Veröffentlichung
- **WHEN** ausgewählte Quellen als geprüfte lokale Repositories vorliegen
- **THEN** kann ein Projekt ohne vorherigen Push oder Registry-Upload erzeugt werden
- **AND** dokumentiert es die tatsächlich verwendeten Revisionen statt nur beweglicher Branchnamen

#### Scenario: Fehlende Komponente
- **WHEN** eine ausdrücklich ausgewählte Quelle oder Revision nicht erreichbar ist
- **THEN** scheitert die Generierung ohne scheinbar vollständiges Releaseartefakt

### Requirement: Varianten als geprüfte Auslieferungen
Die Releaseprüfung SHALL tatsächlich generierte Debian- und Alpine-Projekte auf ihre grundlegenden Build- und Laufzeitverträge prüfen. Ein Beispiel ohne erfolgreiche erforderliche Prüfung SHALL nicht als unterstützte Variante ausgewiesen werden.

#### Scenario: Alpine-Werkzeug scheitert
- **WHEN** ein erforderliches Standardwerkzeug der Alpine-Ausgestaltung nicht funktioniert
- **THEN** gilt deren Releaseprüfung als fehlgeschlagen und das Werkzeug wird nicht still aus dem Prüfumfang entfernt
