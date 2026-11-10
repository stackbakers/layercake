# Tasks

## 1. Codex-Defaults und Image-Integration

- [x] 1.1 Die im Design definierte TOML-Datei unter template/infra/codex anlegen und im Dockerfile vor dem Smoke-Test nach /etc/codex/config.toml kopieren; TOML-Parsing und vorhandene Template-Boundary-Prüfungen müssen erfolgreich sein.
- [x] 1.2 Die vorhandene Image-Smoke-Prüfung um tatsächliches Konfigurationsladen und effektive Werte aus dem lokalen App-Server ergänzen; isolierte Homes, Timeouts und Prozessbereinigung verwenden und ohne Credentials oder Modellaufrufe erfolgreich prüfen.
- [x] 1.3 Persönliche TUI-/Sandbox-Overrides und separat Permission-Profil-Overrides prüfen; effektive Werte müssen Vorrang haben, persönliche Dateien unverändert bleiben und ein unbekannter Schlüssel im Negativtest die strikte Prüfung scheitern lassen.
- [x] 1.4 Template-README um Defaults, Bedeutung von YOLO, persönliche Overrides, Inline-Abwägung und Aktivierung/Rollback ergänzen; Beispiele gegen die implementierte Konfiguration abgleichen.

## 2. Integration und Bedienungsabnahme

- [ ] 2.1 Relevante Copier- und Template-Boundary-Tests ausführen und die Auslieferbarkeit außerhalb des Repositorys bestätigen; Ergebnisse und gegebenenfalls bestehende Fehler dokumentieren.
- [ ] 2.2 Nach erforderlicher Freigabe das Image bauen und mit bestehendem Home prüfen, dass neue Codex-Starts Defaults laden und persönliche Overrides erhalten bleiben; Build-Smoke und Konfigurationsnachweis protokollieren.
- [ ] 2.3 In der tatsächlichen tmux-/xclip-Umgebung Vim-Start, i/Esc, Scrollback, Mausauswahl im tmux-Copy-Modus, PRIMARY-/CLIPBOARD-Kopieren und mehrzeiliges Einfügen ohne unbeabsichtigtes Absenden prüfen; bei fehlender Umgebung oder Fehlern diese Aufgabe offen lassen und den konkreten Blocker dokumentieren.
- [ ] 2.4 Finalen Diff auf Umfang und Konsistenz mit der Spec prüfen; nur nach erfolgreicher interaktiver Abnahme den Clipboard-Konflikt als behoben melden.
