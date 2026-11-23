# Projektwerkzeuge

Setze gewünschte Installationsanweisungen im Projekt-Dockerfile zwischen
`FROM base` und `USER dev`. Verwende in Compose für OpenSpec die IDs deiner
installierten Agenten.

| Agent | Dockerfile-Anweisung | OpenSpec-ID |
| --- | --- | --- |
| Codex | `RUN npm install -g @openai/codex@latest` | `codex` |
| Claude Code | `RUN npm install -g @anthropic-ai/claude-code@latest` | `claude` |
| OpenCode 2 | `RUN npm install -g @opencode/cli@latest` | `opencode` |
| DeepSeek Harness | `RUN npm install -g @deepseek-ai/dsh@latest` | `dsh` |

Codex benötigt `procps` für seinen Hintergrundprozess. Installiere das Paket
vor Codex über den Paketmanager deiner Basis. Starte DeepSeek Harness mit
`dsh web --no-open`. Die Web-Oberfläche lauscht im Container auf Loopback.
In VS Code kannst du Port 3080 weiterleiten und die ausgegebene URL öffnen.
Für Terminal-Aufrufe gibt es `dsh headless`. DeepSeek veröffentlicht die
aktuelle Version im `latest`-Kanal als Developer Preview.

`latest` folgt dem vom jeweiligen Anbieter veröffentlichten npm-Kanal.
Danach `make rebuild`, `make up` und `make openspec-init` ausführen. Melde
den Agenten aus `make shell` an. Das Home ist pro Projekt persistent.
Installationen finden im Image statt. Übertrage bei einem Containerwechsel
gewünschte Einstellungen gezielt und lass den jeweiligen Agenten seine
abgeleiteten Paket- und Daemon-Verzeichnisse selbst aufbauen.

Weitere Beispiele für Installationen auf Debian:

```dockerfile
RUN apt-get update \
    && apt-get install -y --no-install-recommends golang-go jq git-delta zsh \
    && rm -rf /var/lib/apt/lists/*
```

Auf Alpine beispielsweise `RUN apk add --no-cache go jq zsh`. Wähle die
Shell im Workspace-Manifest mit `shell: /bin/zsh`. Node und Python 3 sind in den Basis-Images bereits enthalten.

## Dotfiles aus einem zusätzlichen Dockerfile

Kopiere `dotfiles/` nach `layers/dotfiles/` in deinem Projekt und ergänze
den Layer in `workspace.yaml`:

```yaml
layers:
  - id: dotfiles
    contributes:
      context: ./layers/dotfiles
      dockerfile: ./layers/dotfiles/Dockerfile
```

Das Beispiel legt die Git-Konfiguration im Image-Home ab. Ein leeres
Home-Volume wird beim ersten Start damit befüllt. Änderungen an bestehenden
Homes kannst du selbst anwenden. Für eigene Startbefehle kann ein Layer
ein ausführbares Skript unter `/usr/local/bin/devenv-home` installieren.

## Profil-Layer

`layers/tmux/` enthält eine optionale tmux-Konfiguration mit OSC-52-
Zwischenablage und Maus-Unterstützung. Verwende das Beispiel als
versionierten Layer. In einem Git-Repository, das die Beispieldateien
enthält, lautet der Manifestpfad `examples/layers/tmux/layer.yaml`.
Die umgebende Profilkonfiguration legt die Layer-Reihenfolge und den
festgehaltenen Commit fest.

```yaml
layers:
  - id: tmux-defaults
    source: /pfad/zum/devenv-template
    manifest: examples/layers/tmux/layer.yaml
    branch: main
```

Erlaube dem Terminal für OSC 52 das Schreiben in seine Zwischenablage.
`Ctrl-b ]` fügt den letzten tmux-Puffer ein. Bei einem Terminal mit eigenem
`TERM`-Wert kann dessen Terminfo-Eintrag im Entwicklungsimage nötig sein.

Für englische Meldungen und US-Formate auf Debian verwende im selben
Profil einen Layer mit dem Manifest `examples/layers/locale-en-us/layer.yaml`.
Sein Dockerfile generiert `en_US.UTF-8`. Prüfe nach `make up` in einer
neuen Shell mit `locale` die Kategorien und mit `locale charmap` die Kodierung.
