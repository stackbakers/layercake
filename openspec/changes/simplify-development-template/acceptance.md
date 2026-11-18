# Abnahme

| Prüfung | Ergebnis |
| --- | --- |
| Generierung, Build und Shell aus frischem Projekt | Debian und Alpine mit Compose 5.0.0 und 5.7.1 |
| Host-Anbindung | Test-SSH-Agent und Xvfb. PRIMARY und CLIPBOARD in beide Richtungen über tmux, Reattach und alternatives `/bin/sh`. |
| Persistenz | Bearbeitete tmux-Konfiguration nach Container-Recreate erhalten. |
| Editoreinstieg | Dev Containers CLI startet ein frisches Projekt und erreicht denselben Compose-Dienst als `dev` in `/workspace` mit `/home/dev`. |
| Werkzeuge | Cached Build behält npm-Testpaket 1.0.0, Rebuild übernimmt 2.0.0. Zusätzlicher Dockerfile-Kontext und Personal-Stufe mit zehn vcsh-Quellen geprüft. |
| OpenSpec und VM | Adapter ohne Agent-Vorgabe und mit vier ausgewählten IDs geprüft. OpenSpec 2.1.0, VM-Vorschau im Dev-Dienst. |
| Agentenstart | Debian und Alpine. Codex 0.170.0 und Claude Code 2.1.327 bis zur Willkommensoberfläche, OpenCode 2.3.2 bis zum Eingabefeld, DSH 0.2.2-rc.1 mit Web-Oberfläche auf Container-Loopback. |
| Vorlagenupdate | v1-Layout samt eigenen Paketen, Mounts, Skills und lokalen Secrets migriert. Im separaten Fixture Update von `v1.0.3` auf `v1.1.0` (Quellcommit `3e84944`) lokal integriert (Projektcommit `fba63ad`). Compose geprüft. Zur Übernahme der Image-Änderungen folgen `make rebuild` und `make up`. |
| Automatisierte Prüfungen | 68 Tests, davon 4 zusätzliche Toolchain-Docker-Tests mit eigenem Opt-in übersprungen. OpenSpec-Validierung mit `--strict`. |

Der Betreiber hat X11-Copy/Paste mit der überarbeiteten tmux-Konfiguration,
SSH und VS Code auf dem Linux-Desktop im Projekt
`.local/desktop-acceptance` bestätigt.

Die abschließende Containerprüfung auf Debian und Alpine hat das Laden der
Image-Vorgabe, die konfigurierte Shell und die Mausbindungen verifiziert.
Eine eigene `~/.tmux.conf` blieb bytegleich. Eine vorhandene Konfiguration
unter `XDG_CONFIG_HOME` wurde geladen, ohne dass eine Datei im Home sie
verdeckte.
