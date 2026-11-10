# Tasks

## 1. Codex-Defaults und Image-Integration

- [x] 1.1 Die im Design definierte TOML-Datei unter template/infra/codex anlegen und im Dockerfile vor dem Smoke-Test nach /etc/codex/config.toml kopieren; TOML-Parsing und vorhandene Template-Boundary-Prüfungen müssen erfolgreich sein.
- [x] 1.2 Die vorhandene Image-Smoke-Prüfung um tatsächliches Konfigurationsladen und effektive Werte aus dem lokalen App-Server ergänzen; isolierte Homes, Timeouts und Prozessbereinigung verwenden und ohne Credentials oder Modellaufrufe erfolgreich prüfen.
- [x] 1.3 Persönliche TUI-/Sandbox-Overrides und separat Permission-Profil-Overrides prüfen; effektive Werte müssen Vorrang haben, persönliche Dateien unverändert bleiben und ein unbekannter Schlüssel im Negativtest die strikte Prüfung scheitern lassen.
- [x] 1.4 Template-README um Defaults, Bedeutung von YOLO, persönliche Overrides, Inline-Abwägung und Aktivierung/Rollback ergänzen; Beispiele gegen die implementierte Konfiguration abgleichen.

## 2. Integration und Bedienungsabnahme

- [x] 2.1 Relevante Copier- und Template-Boundary-Tests ausführen und die Auslieferbarkeit außerhalb des Repositorys bestätigen; Ergebnisse und gegebenenfalls bestehende Fehler dokumentieren.
- [x] 2.2 Nach erforderlicher Freigabe das Image bauen und mit bestehendem Home prüfen, dass neue Codex-Starts Defaults laden und persönliche Overrides erhalten bleiben; Build-Smoke und Konfigurationsnachweis protokollieren.
- [x] 2.3 In der tatsächlichen tmux-/xclip-Umgebung Vim-Start, i/Esc, Scrollback, Mausauswahl im tmux-Copy-Modus, PRIMARY-/CLIPBOARD-Kopieren und mehrzeiliges Einfügen ohne unbeabsichtigtes Absenden prüfen; bei fehlender Umgebung oder Fehlern diese Aufgabe offen lassen und den konkreten Blocker dokumentieren.
- [x] 2.4 Finalen Diff auf Umfang und Konsistenz mit der Spec prüfen; nur nach erfolgreicher interaktiver Abnahme den Clipboard-Konflikt als behoben melden.

## Abnahmenachweis

- Image-Build für Commit `3d1e1ab` erfolgreich; der Build-Smoke bestätigte System-/User-Konfigurationsschichten, persönliche Legacy- und Permission-Profil-Overrides sowie strikte Ablehnung unbekannter Schlüssel.
- Unabhängiges Review von `0d917cd..3d1e1ab`: No findings; sechs Codex-Tests und zehn Template-Boundary-Tests bestanden.
- Nutzerabnahme am 2026-11-10 nach angeleiteter Aktivierung: „Alles funktioniert einwandfrei, auch clipboard und mehrzeilig!“ Damit sind Aktivierung und interaktive Bedienungsabnahme aus Nutzersicht bestätigt; die persönlichen Override-Formen sind durch den Build-Smoke belegt.
- Copier-Auslieferungsnachweis (2.1) am 2026-11-10 abgeschlossen: `/tmp/codex-copier-check/bin/python -m unittest tests.test_copier_releases tests.test_template_boundary -v` bestand mit 24 Tests. Die temporäre virtuelle Umgebung verwendete die vorhandene `requirements-dev.txt` mit Copier 9.19.1. Geprüft wurden unter anderem eigenständige Generierung, Archivgleichheit, Updates, Konflikte und lokale Docker-COPY-Quellen.
