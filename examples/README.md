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
Shell in Compose. Node und Python 3 sind in den Basis-Images bereits enthalten.

## Dotfiles aus einem zusätzlichen Dockerfile

Kopiere das Beispielverzeichnis `dotfiles/` in dein Projekt. Ergänze einen
Build-Service in `compose.yaml` und verkette ihn mit `dev`:

```yaml
  dotfiles:
    build:
      context: ./dotfiles
  dev:
    # Zu den vorhandenen dev-Einstellungen hinzufügen.
    build:
      additional_contexts:
        dotfiles: service:dotfiles
```

Ergänze vor `USER dev` im Projekt-Dockerfile:

```dockerfile
COPY --from=dotfiles /dotfiles /opt/example-dotfiles
COPY --chmod=0755 dotfiles/home.sh /usr/local/bin/devenv-home
```

Der Einstieg führt den Hook als `dev` aus. Der Beispiel-Hook übernimmt die
Datei bei Bedarf und lässt spätere Benutzeränderungen bestehen. Andere
Dotfile-Werkzeuge können denselben Hook verwenden. Für ein vcsh-Image mit
eigenem Dockerfile etwa dessen Build-Service auf `base` aufbauen, SSH für den
Build angeben und danach vom vcsh-Image im Projekt-Dockerfile ableiten. Den
Home-Pfad `/home/dev` für die Build-Ausgabe separat halten, damit beim Start
das beschreibbare, persistente Home des Projekts zur Verfügung steht.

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
