## Why

Die Basis-Images enthalten Bubblewrap. Die Docker-Standardeinstellungen
verhindern auf dem vorgesehenen AppArmor-Host das Einrichten der für die
Codex-Sandbox erforderlichen Namespaces und Mounts.

## What Changes

- Das geprüfte AppArmor-Profil und das zugehörige Seccomp-Profil mit dem
  Template ausliefern. Die Installation des AppArmor-Profils bleibt eine
  ausdrückliche Hostaktion.
- Die Workspace-Sandbox beim regulären Start des Dienstes `dev`
  auswählen und wirksam prüfen. Für den neuen Procfs-Mount die Docker-Pfadmasken
  unter `/proc` gezielt ausnehmen.
- Auf anderen Hosts den Standardstart ermöglichen. Einen lokalen Modus
  für Start, Konfiguration und Fehlerdiagnose dokumentieren.
- Eine Liveabnahme für Bubblewrap, Codex und den Compose-Lebenszyklus ergänzen.

## Capabilities

### New Capabilities

- `workspace-sandbox` beschreibt Sandbox-Auswahl, Containererstellung und Laufzeitprüfung.

## Impact

Betroffen sind die generierte Compose-Konfiguration, die Laufzeitvorbereitung,
die Hostdokumentation und der Abnahme-Runner. Der Sandbox-Start benötigt ein
geladenes Hostprofil. Codex bleibt ein separat installierbares Werkzeug.
