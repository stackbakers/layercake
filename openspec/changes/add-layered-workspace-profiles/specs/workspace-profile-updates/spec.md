# Spec Delta

## Purpose

Die getrennte Verwaltung von Quellen und Revisionen macht gemeinsame und private Anpassungen unabhängig aktualisierbar.

## ADDED Requirements

### Requirement: Aktives Profil pro Checkout
Ein Checkout MUST das Teamprofil als Standard verwenden und lokal ein beliebig tief davon abgeleitetes Profil auswählen können. Der Verweis .local/workspace-path MUST ein extern versionierbares Verzeichnis mit workspace.yaml und workspace.lock unterstützen. Relative Beiträge MUST relativ zur deklarierenden Datei auflösen.

#### Scenario: Lokale Auswahl
- **WHEN** ein Entwickler ein Enkelprofil aus seinem eigenen Repository auswählt
- **THEN** verwendet der Workspace dessen gesperrte Elternkette. Bei fehlendem Verweis gilt das Profil in .local/workspace/, falls vorhanden, andernfalls das Teamprofil. Ein ungültiger expliziter Verweis oder ein Profil ohne Abstammung vom Teamprofil führt vor dem Build zum Fehler.

### Requirement: Updates im verwaltenden Profil
make update MUST direkte Eltern- und Layerreferenzen des adressierten Profils aktualisieren. SCOPE=local MUST das lokal ausgewählte Profil adressieren. LAYER MUST die Auswahl auf einen direkten Layer begrenzen. Ein Rebuild MUST die gespeicherten Revisionen entlang der gesamten Kette verwenden.

#### Scenario: Unabhängige Übernahme
- **WHEN** Anna einen aktualisierten Debug-Lock committet
- **THEN** verwendet Kunde-A weiterhin die bisherige Debug-Revision, bis sein eigenes Update die neue Revision übernimmt. Laptop und Teamprofil behalten ihre Locks.

#### Scenario: Zweiter Rechner übernimmt privaten Stand
- **WHEN** Anna privat aktualisiert, die geänderte externe Lockdatei committet und sie in einem zweiten Checkout übernimmt
- **THEN** baut der zweite Checkout denselben privaten Layer-Stand. Gemeinsame Lockdatei, Bens privater Stand und laufende Sitzungen bleiben während des Updates erhalten.

### Requirement: Erhalt eigener Arbeit
Updates MUST Änderungen prüfbar machen und bei Konflikten lokale Arbeit erhalten. Gemeinsame Updates MUST unabhängig von privaten Quellen ausführbar sein. Release und gemeinsamer CI-Build MUST private Quellen unabhängig von lokalen Verweisen ausschließen.

#### Scenario: Dotfiles aus einem Dockerfile-Layer
- **WHEN** ein Layer eine Konfigurationsdatei nach `/home/dev` kopiert und Docker das leere Home-Volume einhängt
- **THEN** enthält das Home die Datei aus dem Image.

#### Scenario: Profilwechsel mit bestehendem Home
- **WHEN** ein anderes Profil ein geändertes Image für denselben Checkout bereitstellt
- **THEN** MUST das Template dasselbe Home-Volume verwenden und seine Dotfiles der Verwaltung durch den Anwender überlassen.

#### Scenario: Team-Build aus einem persönlich konfigurierten Checkout
- **WHEN** Annas lokaler Verweis gesetzt bleibt und die private Profilquelle unerreichbar ist
- **THEN** MUST `make build SCOPE=team` das gemeinsame Image bauen und `make release OUT=<Verzeichnis>` das Projektarchiv erzeugen. Für beide gilt das Teamprofil samt Lock aus HEAD des App-Checkouts. Teammarker sind im jeweiligen Artefakt vorhanden und private Marker fehlen.

#### Scenario: Benachbarte Git-Quelle beim HEAD-Export
- **WHEN** das Teammanifest in App-HEAD auf `../org-layer` verweist, der Lock Commit A festhält und das ursprüngliche Nachbarrepository inzwischen Commit B sowie uncommittierte Änderungen enthält
- **THEN** MUST `make build SCOPE=team` und `make release OUT=<Verzeichnis>` die Git-Quelle relativ zum ursprünglichen Manifestort finden und Commit A verwenden. Das Image enthält den Beitrag aus A und das Projektarchiv den App-Lock mit A.
- **AND** ist A auch im Cache nicht verfügbar, MUST bei fehlendem Zugriff auf A jeder Befehl vor Ausgabe seines Artefakts mit Quelle und Revision fehlschlagen.
