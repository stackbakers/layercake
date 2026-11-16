# Proposal

## Why

Die Entwicklungsumgebung kombiniert derzeit ein persönlich vorbereitetes Debian-Core-Image, Containerbetrieb, Agentenwerkzeuge, Skills und Telegram-spezifische Konfiguration. Für eine eigenständig nutzbare, veröffentlichbare Vorlage sollen diese Teile getrennt gepflegt werden, ohne die bisher vorbereiteten Funktionen pro Projekt erneut zusammensetzen zu müssen.

## What Changes

- Vier eigenständige lokale Git-Repositories unter `/workspace` erstellen: `devenv-template`, `devenv-tools`, `devenv-personal` und `agent-skills`. Quellen sind der bestehende Checkout, `/devenv/core` und `/devenv/aitools`; die Quellen und fremde Änderungen bleiben erhalten. Kein Push und keine Veröffentlichung.
- Ein image-agnostisches Grundgerüst mit Debian als bequemem Standard, Alpine als getesteter zweiter Ausgestaltung und `custom` für eigene Images liefern. Gemeinsamer Containerbetrieb setzt keine bestimmte Paketverwaltung im Zielcontainer voraus.
- **BREAKING:** Compose als versionierte Laufzeitkonfiguration verwenden; VS Code ist optional und nicht länger Konfigurationsquelle. Make bleibt der Terminal-Einstieg. Die persönliche Core-Image-, SSH-Agent-, X11- und verpflichtende AppArmor-Abhängigkeit entfällt für den allgemeinen Betrieb.
- Werkzeuge einschließlich Coding-Agenten und OpenSpec über versionierte Docker-Buildrezepte aus `devenv-tools` bereitstellen. Persönliche Werkzeuge und Dotfiles aus `core` werden in `devenv-personal` gepflegt; keine statische/Nix-Portabilitätslösung in diesem Change.
- Allgemeine Skills mit ihren Skripten, Connectoren, Konfigurationsvorlagen und Integrationsfragmenten nach `agent-skills` auslagern. `template-update` bleibt ausschließlich beim Template und dessen Releasevertrag.
- Fertige, getestete Skill-Integrationen anbieten: insbesondere VM-Provisionierung und Delegation mit Telegram. Das Template bindet ausgewählte Integrationspakete ein, enthält aber keine Telegram-spezifische Connector- oder Konfigurationsimplementierung.
- Plattformseitige Review-Fähigkeiten nutzen: bei Codex den mitgelieferten `review-agent` zur Laufzeit prüfen; entsprechende Fähigkeiten anderer Agenten nur nach Nachweis unterstützen. Keine kopierten oder erfundenen Ersatzskills.
- **BREAKING:** Generische optionale `secrets.env` für Laufzeitvariablen einführen; vorhandene DSH-/Telegram-Dateien nur über einen dokumentierten, bewussten Migrationsweg ablösen. Projektweise Anmeldungen und Home-Zustände bleiben getrennt.
- Eigentum an Boilerplate, Projektdateien und importierten Erweiterungen festlegen; Herkunft und kompatible Versionen nachvollziehbar machen. Infrastrukturupdates dürfen keine lokalen Anpassungen oder Laufdaten überschreiben.

## Capabilities

### New Capabilities

- `repository-partition`: Eigenständige Zielrepositories, Quellenzuordnung, sichere Extraktion und getrennte Versionsabschlüsse.
- `container-workspace`: Editorunabhängiger Containerbetrieb, Varianten, Workspace und Persistenz.
- `toolchain-distribution`: Docker-basierte Werkzeugpakete und persönliche Erweiterung mit nachverfolgbaren Buildinputs.
- `skill-integration`: Optionale Skillpakete einschließlich Laufzeitintegration, Skill-eigener Connectoren und Plattformprüfung.
- `local-secrets`: Allgemeine lokale Secret-Umgebungsdatei mit kontrollierter Einbindung und Migration.

### Modified Capabilities

- `template-generation`: Auswahl von Varianten und versionierten Erweiterungen bei Erzeugung und Release.
- `template-boundary`: Dateieigentum, eigenständige Zielprojekte und Trennung von persönlicher/Skill-spezifischer Ausstattung.
- `template-updates`: Getrennte Updateverantwortung, repositorygebundener Update-Skill und bewusste Migration der bisherigen Struktur.

## Impact

Betroffen sind `template/`, Root-Adapter, `copier.yml`, Build-/Releasewerkzeuge, `.devcontainer/`, Skillquellen und ihre Tests sowie die Referenz-Dockerfiles aus `/devenv/core` und `/devenv/aitools`. Neue Abhängigkeiten zwischen Repositories werden über feste Revisionen und materialisierte Quellen beziehungsweise Images abgebildet; generierte Projekte benötigen keine benachbarten Checkouts.

Die vorhandenen Delegations-, Telegram-, Ressourcen-Erhaltungs- und Codex-Default-Verträge werden mit ihren zuständigen Komponenten übernommen, nicht durch die Auslagerung still geändert. Der spezielle Engine-/Sandbox-Betrieb bleibt als ausdrücklich gewählte Kompatibilitätsintegration erhalten. Debian-/Alpine-Tests decken den allgemeinen Betrieb ab; VM-, Sandbox- und echte Telegram-Abnahmen benötigen gesondert geeignete und autorisierte Umgebungen.

Dieser Change plant und implementiert später die lokale Aufteilung; universelle VCS-Abstraktion, Windows-Container, ein neues CLI-/Plugin-Framework, Credential-Sharing und automatische Veröffentlichung sind nicht Teil des Umfangs.
