## ADDED Requirements

### Requirement: Auswahl der Workspace-Sandbox

Der generierte Workspace MUST auf einem geeigneten Linux-amd64-Docker-Host
das installierte AppArmor-Profil automatisch erkennen können und eine
explizite lokale Auswahl unterstützen.

#### Scenario: Profil auf dem Docker-Host geladen

- **WHEN** das Enforce-Profil erkennbar ist und die Voraussetzungen erfüllt sind
- **THEN** wendet der reguläre Start die Sandbox-Richtlinien für `dev` an.

#### Scenario: Profilstatus aus dem aufrufenden Container unsichtbar

- **WHEN** der Nutzer die Sandbox lokal einschaltet und Docker die Richtlinien unterstützt
- **THEN** versucht der reguläre Start deren Anwendung und meldet einen fehlgeschlagenen Laufzeitcheck.

#### Scenario: Host ohne verfügbare Workspace-Sandbox

- **WHEN** die automatische Auswahl keine passende Hostkonfiguration erkennt oder der Nutzer sie ausschaltet
- **THEN** startet der Workspace mit der normalen Docker-Konfiguration.

### Requirement: Begrenzte und wirksame Sicherheitskonfiguration

Der Sandbox-Start MUST die AppArmor- und Seccomp-Richtlinien auf `dev`
anwenden und sämtliche Docker-Pfadmasken außerhalb von `/proc` erhalten.

#### Scenario: Entwicklungscontainer mit Sandbox

- **WHEN** Compose den ausgewählten Entwicklungscontainer erstellt
- **THEN** erhält `dev` das benannte Enforce-Profil, das Seccomp-Profil und die auf `/proc` begrenzten Ausnahmen.
- **AND** weitere Compose-Dienste behalten ihre jeweiligen Sicherheitseinstellungen.

#### Scenario: Normaler Workspace-Einstieg

- **WHEN** ein Nutzer `make up`, `make shell`, `make mux` oder den Editor verwendet
- **THEN** verwendet der Starter die gewählte Richtlinie und prüft bei aktiver Sandbox AppArmor und Bubblewrap.
- **AND** Compose verwaltet Container, Mounts, Netzwerke und das persistente Home-Volume.

#### Scenario: Compose verwendet Docker-Clientvariablen

- **WHEN** ein Workspace-Beitrag Docker-Clientvariablen für die Interpolation verwendet
- **THEN** verwendet Compose beim Sandbox-Start die ursprünglichen Werte.

#### Scenario: VS Code ersetzt den vorbereiteten Container

- **WHEN** VS Code den vorbereiteten Container über seinen Compose-Lebenszyklus neu erstellt oder sich später wieder verbindet
- **THEN** prüfen die Editor-Hooks als `dev` den tatsächlich verwendeten Container bei aktiver Sandbox.
- **AND** ein fehlgeschlagener Check nennt den Wiederherstellungsweg auf dem Docker-Host.

#### Scenario: Liveabnahme der Sandbox

- **WHEN** die Liveabnahme auf einem unterstützten Host mit geladenem Profil ausgeführt wird
- **THEN** laufen Bubblewrap und `codex sandbox -- /bin/true` im generierten Entwicklungscontainer erfolgreich.
- **AND** der Abnahmetest prüft den verweigerten Codex-Schreibzugriff und den Compose-Lebenszyklus.
