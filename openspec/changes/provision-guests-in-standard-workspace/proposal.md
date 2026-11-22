## Why

Im historischen Template liefen die Entwicklungschecks in einer Docker-Toolchain.
Der zusätzliche Workspace-Livetest sucht X11-Testprogramme direkt auf dem Runner.
Die generierte Umgebung stellt den Docker-Socket bisher nur auf Anforderung bereit.
Für eine VM sollen die Wünsche des Nutzers die Auswahl des Gasts bestimmen. Automatisierte Tests brauchen eine eindeutig begrenzte Lebensdauer.

## What Changes

- Lokalen Docker-Socket und verfügbares KVM-Gerät beim normalen Entwicklungsstart einbinden.
- Gastwunsch im Dialog vervollständigen, Bootquelle passend auswählen und den gewünschten Zugang prüfen. Operator-VMs bleiben erhalten, automatische Test-Fixtures werden abgebaut.
- Die vollständige Workspace-Abnahme mit X11-Testwerkzeugen im Runner ausführbar machen und eine automatische VM-Liveabnahme ergänzen.
- **BREAKING** OpenSpec-CLI, Tool-Vorauswahl und Make-Ziele aus der generierten Umgebung entfernen. Nutzer können OpenSpec mit ihrem Agenten installieren. Das Entwicklungsrepository pflegt weiterhin OpenSpec-Changes.
- Den Weg für Änderungen am Kindprojekt dokumentieren. Der Profil-Lock und das Copier-Release eines Checkouts werden unabhängig aktualisiert.

## Capabilities

### New Capabilities

- `standard-workspace-vms` beschreibt Hostzugang, Gast- und Medienwahl, Installation, Wiederverwendung und Bereitschaft.
- `workspace-acceptance` beschreibt die Laufzeitprüfung und die Grenze zwischen Entwicklungswerkzeugen und ausgeliefertem Projekt.

## Impact

Betroffen sind Basis-Images, Compose-Vorbereitung, VM-Skill, Abnahme-Runner und Dokumentation. Der automatische Socketzugriff gewährt Prozessen im Dev-Container Kontrolle über den lokalen Daemon. VM-Starts benötigen Hardwarevirtualisierung, Netzwerkzugriff und freien Speicher auf dem Linux-Host.
