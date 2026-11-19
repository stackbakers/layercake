# Spec Delta

## Purpose

Profile ermöglichen Teams und Einzelpersonen, aus derselben Grundumgebung eigenständige Entwicklungsumgebungen abzuleiten.

## ADDED Requirements

### Requirement: Lineare Ableitung
Ein Profil MUST höchstens ein Elternprofil und eine geordnete Liste wiederverwendbarer Layer unterstützen. Jedes Profil MUST als Generatorquelle und als Elternprofil beliebig vieler weiterer Profile verwendbar sein, auch nach einer persönlichen Ableitung.

#### Scenario: Projekt aus einem Enkelprofil
- **WHEN** ein Teamprofil ein Organisationsprofil mit Volume erweitert und selbst eine Toolchain ergänzt
- **THEN** enthält ein daraus erzeugtes eigenständiges Git-Projekt beide Beiträge in Eltern-Kind-Reihenfolge und kann erneut als Profilbasis dienen.

#### Scenario: Verzweigung und Profilwechsel
- **WHEN** Anna vom Teamprofil ableitet, Laptop und Debug als Kinder ihres Profils definiert und Kunde-A von Debug ableitet
- **THEN** kann sie im selben App-Checkout zwischen Laptop und Kunde-A wechseln. Der effektive Stack enthält die Beiträge des jeweils gewählten Elternpfads. App-Quellen, Branch und Teammanifest bleiben beim Wechsel erhalten.

### Requirement: Eindeutige Beiträge
Das System MUST Docker-Buildstufen, Compose-Dienste und Mounts sowie Dotfile-Zuordnungen unabhängig kombinieren. Zyklen, Mehrfacheltern, widersprüchliche Revisionen und ungeklärte Zielkonflikte MUST vor dem Build mit Herkunft gemeldet werden.

#### Scenario: Konkurrierende Mounts
- **WHEN** zwei Layer verschiedene Quellen für denselben Zielpfad wählen
- **THEN** benennt die Prüfung beide Beiträge und verlangt eine ausdrückliche Auswahl im abgeleiteten Profil.

### Requirement: Terminalunabhängiger Einstieg
Die Basis MUST Git, Containerbetrieb, persistentes Home, die Skills provision-vm und template-update, optionale SSH-Agent- und lokale X11-Anbindung sowie konfigurierbare Shell- und Multiplexer-Einstiege bereitstellen.

#### Scenario: Entwickler wechselt Multiplexer
- **WHEN** ein Layer Zsh und Screen installiert und auswählt
- **THEN** öffnet make shell Zsh und make mux verbindet nach Detach erneut dieselbe Screen-Sitzung, auch ohne DISPLAY und SSH-Agent.

### Requirement: Automatische Abnahme
make acceptance MUST auf einem geeigneten Linux-Runner Generierung, echte Builds und Laufzeit, SSH, lokales X11, Headless-Betrieb, Konflikte und persistente Homes prüfen. Fehlende Pflichtvoraussetzungen MUST einen nicht erfolgreichen Status ergeben.

#### Scenario: Drei unabhängige Checkouts
- **WHEN** zwei Entwickler unterschiedliche private Einstellungen nutzen und CI ausschließlich das Teamprofil baut
- **THEN** prüft die Suite Shell, Sitzung und Toolchain im Container, die Erreichbarkeit des Teamdienstes, den Inhalt des Mounts und die Abwesenheit privater Testmarker im gemeinsamen Image und Releasearchiv.

### Requirement: Profilidentität und externe Quellen

Der Generator MUST Profilreferenzen über Git-Quelle, repositoryrelativen Manifestpfad und gesperrten Commit auflösen. Der öffentliche Make-Einstieg MUST getrennte lokale Quellen und autorisierte SSH-Quellen entlang der Elternkette unterstützen.

#### Scenario: Zwei Profile im selben Commit
- **WHEN** Laptop und Debug in zwei Unterverzeichnissen desselben Commits liegen und Kunde-A Debug als Elternteil angibt
- **THEN** lädt der Generator das Debug-Manifest und erkennt beide Profile bei der Abstammungs- und Zyklusprüfung als eigenständig. Ein aus dem Debug-Manifest deklarierter Beitrag ./dotfiles MUST beim Build den Inhalt aus dem Debug-Unterverzeichnis liefern, auch wenn das Repository an der Wurzel einen gleichnamigen Beitrag enthält.

#### Scenario: Getrennte Generatorquellen
- **WHEN** make generate ein lokales Template, einen separaten Profilcheckout und ein über SSH erreichbares Elternrepository mit bereitgestelltem Agenten verwendet
- **THEN** enthält das generierte Projekt die Beiträge der gewählten Kette und kann die gespeicherten Quellen nach Ende des Toolchaincontainers erneut auflösen.

### Requirement: Checkout und Dienste

Jeder Checkout MUST eigene Entwicklungscontainer und ein eigenes Home erhalten. Derselbe veröffentlichte Teamdienst MUST in beiden Klonen mit dynamisch zugewiesenen Hostports parallel erreichbar sein. Up MUST alle aktiven Laufzeitdienste einschließlich ihrer Abhängigkeiten starten und abgewählte verwaltete Dienstcontainer dieses Checkouts unter Erhalt ihrer benannten Volumes entfernen.

#### Scenario: Profilwechsel bei zwei laufenden Klonen
- **WHEN** Anna und Ben zwei Klone derselben App ohne manuelle Namensvorgabe starten und Anna einen Dienst mit veröffentlichtem Port abwählt
- **THEN** sind beide Instanzen des Teamdienstes über ihre getrennt ermittelten Hostports erreichbar, beide Homes getrennt, Bens Container läuft durch, Annas Dienst gibt den Port frei und findet bei erneuter Aktivierung seine vorherigen Volumedaten.

#### Scenario: Fester Hostport bereits belegt
- **WHEN** zwei Klone denselben festen Hostport auf derselben Adresse mit demselben Protokoll anfordern
- **THEN** MUST der zweite Start den Portkonflikt melden. Der zuerst gestartete Dienst bleibt erreichbar.
