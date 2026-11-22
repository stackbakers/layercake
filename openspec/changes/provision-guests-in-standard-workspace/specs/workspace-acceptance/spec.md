## ADDED Requirements

### Requirement: Automatische Abnahme ohne Host-Xvfb
Das Entwicklungsrepository MUST die X11-Werkzeuge für die Workspace-Liveabnahme bereitstellen.

#### Scenario: Headless-Host
- **WHEN** der Nutzer `make acceptance` auf einem Linux-Docker-Host ohne Xvfb ausführt
- **THEN** startet der Test seinen eigenen X11-Display im Runner und prüft die Verbindung aus dem generierten Entwicklungscontainer.

#### Scenario: Hardware-Abnahme der Gäste
- **WHEN** die VM-Liveabnahme auf einem geeigneten KVM-Host ausgeführt wird
- **THEN** startet sie in einem frisch generierten Workspace eine isolierte Test-Fixture, prüft QEMU und die Webkonsole und kontrolliert nach dem Test, dass ihre Ressourcen entfernt sind.

### Requirement: Eigentum der Werkzeuge und Template-Updates
Das Basis-Template MUST Agentenwerkzeuge den Nutzern überlassen und den Updatepfad pro Checkout benennen.

#### Scenario: OpenSpec im erzeugten Projekt
- **WHEN** eine neue Basisumgebung generiert wird
- **THEN** enthält sie weder OpenSpec-Installation noch Adaptervorgabe oder OpenSpec-Make-Ziele. Eigene Projektspezifikationen bleiben beim Update geschützt.

#### Scenario: Aktualisierter Eltern-Lock
- **WHEN** ein Kindprojekt ein neueres Elternprofil mit `make update` übernimmt
- **THEN** beschreibt seine Anleitung das eigene Copier-Update für lokale Template-Dateien und den anschließenden Image-Start.
