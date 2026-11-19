# Spec Delta

## Purpose

Die getrennte Verwaltung von Quellen und Revisionen macht gemeinsame und private Anpassungen unabhängig aktualisierbar.

## ADDED Requirements

### Requirement: Privater Abschluss
Eine optionale private Konfiguration MUST nach dem gemeinsamen Stack gelten. Ein Verweis in .local/workspace-path MUST ein extern versionierbares Verzeichnis mit workspace.yaml und workspace.lock auswählen. Relative Beiträge MUST relativ zur deklarierenden Datei auflösen.

#### Scenario: Auswahl pro Checkout
- **WHEN** ein Entwickler einen Pfad auf sein Dotfiles-Repository setzt
- **THEN** verwendet sein Workspace die dortigen Einstellungen, während der gemeinsame Git-Arbeitsbaum sauber bleibt. Ohne Verweis gilt die optionale .local/workspace/-Konfiguration. Ein ungültiger expliziter Pfad führt zum Fehler.

### Requirement: Gezielte Updates
make update MUST die gemeinsame Basis und Profilkette nach den Versionsvorgaben aktualisieren. SCOPE=local MUST ausschließlich private Layer aktualisieren. LAYER muss die Auflösung auf die gewählte Quelle beschränken. Rebuild MUST die gesperrten Git-Revisionen verwenden.

#### Scenario: Zweiter Rechner übernimmt privaten Stand
- **WHEN** Anna privat aktualisiert, die geänderte externe Lockdatei committet und sie in einem zweiten Checkout übernimmt
- **THEN** baut der zweite Checkout denselben privaten Layer-Stand. Gemeinsame Lockdatei, Bens privater Stand und laufende Sitzungen bleiben während des Updates erhalten.

### Requirement: Erhalt eigener Arbeit
Updates MUST Änderungen prüfbar machen und bei Konflikten lokale Arbeit erhalten. Gemeinsame Updates MUST unabhängig von privaten Quellen ausführbar sein. Release und gemeinsamer CI-Build MUST private Quellen unabhängig von lokalen Verweisen ausschließen.

#### Scenario: Konflikt im Home
- **WHEN** eine Dotfile im bestehenden Home bearbeitet wurde und der aktualisierte Layer eine abweichende Fassung ausliefert
- **THEN** bleibt die bearbeitete Datei bei der Übernahme erhalten und der Konflikt wird mit Pfad gemeldet.
