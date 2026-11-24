## 1. Implementierung

- [x] 1.1 Geprüfte Sicherheitsprofile, Herkunft und Hostinstaller ausliefern.
- [x] 1.2 Auswahl, Compose-Start, gezielte Engine-Pfadmasken und Startdiagnose integrieren.
- [x] 1.3 Hostvoraussetzungen, portable Startart und Befehle zur Sandbox-Prüfung dokumentieren.
- [x] 1.4 Liveabnahme mit generiertem Workspace und gepinnter Codex-Fixture bereitstellen.

## 2. Verifikation

- [x] 2.1 Moduswahl, Sicherheitsoptionen, Pfadmasken und parallele Engine-Anfragen lokal prüfen.
- [x] 2.2 `make check` mit 123 Tests und vier optionalen Docker-Tests übersprungen. Strikte OpenSpec-Validierung erfolgreich.
- [x] 2.3 `make acceptance-sandbox` prüft Bubblewrap, Codex-Dateisystemschutz, Dienstisolierung und normale Workspace-Einstiege live.
- [x] 2.4 Docker-Variablen für Compose, expliziten Probe-Benutzer und Editor-Hooks bei externer Neuerstellung prüfen. Die Liveabnahme bestätigt fehlgeschlagene Hooks bei fehlenden Procfs-Ausnahmen und erfolgreiche Wiederherstellung.
