# Entwicklungsumgebung

Auf dem Linux-Host brauchst du Docker mit Compose und BuildKit, Make und
Python 3. `make` öffnet tmux, `make shell` die konfigurierte Shell. Detach mit
`Ctrl-b d` lässt die Sitzung weiterlaufen. `make stop` stoppt den Container,
`make down` entfernt Container und Netz. Das Home-Volume bleibt in beiden Fällen.

- In `compose.yaml` legst du Shell, Mounts, Build-Kontexte und OpenSpec-Agenten fest.
- Im `Dockerfile` installierst du die Projekt- und Benutzerwerkzeuge.
  Installiere eine andere Shell dort und setze ihren absoluten Pfad in Compose
  unter `services.dev.environment.SHELL`. Die letzte Anweisung `USER dev`
  bestimmt den Benutzer für den Einstieg.
- Die gemeinsamen Dateien liegen unter `.devenv/` und werden mit dem Template
  aktualisiert. `.local/compose.json` wird automatisch für diesen Host erzeugt.

`make build` nutzt den Cache. `make rebuild` bezieht aktuelle Basis-Images und
führt Installationen neu aus. Danach startet `make up` die neue Image-Version.
Für Agenten mit Paketmanager-Installationen kannst du dessen `latest`-Kanal
im eigenen Dockerfile verwenden.

Gib einem Exportziel in `project.mk` die benötigten Compose-Dateien als
Voraussetzungen und rufe im Rezept `$(COMPOSE) config` auf. Der Aufruf prüft
den Netzwerkmodus nach der Dateierzeugung, bevor Compose die Konfiguration
ausgibt. Compose-Optionen wie `-f` für weitere Dateien kannst du in
`project.mk` mit `COMPOSE += -f generated.yaml` ergänzen. Generatoren, die
`.local/compose.json` brauchen, können von `prepare` abhängen.

## SSH, Zwischenablage und VS Code

Der Helfer bindet den SSH-Agenten automatisch ein, wenn `SSH_AUTH_SOCK`
auf einen lokalen Socket zeigt. Im Container zeigt `ssh-add -l` dessen
Identitäten. Für Builds mit privatem Git-Checkout gibst du in Compose
ausdrücklich `build.ssh: [default]` an und nutzt im Dockerfile einen
BuildKit-SSH-Mount.

Für grafische Anwendungen bindet der Helfer X11 oder XWayland automatisch
an, wenn `DISPLAY` auf einen lokalen X11-Socket zeigt und `xauth` auf dem
Host ein lesbares Xauthority-Cookie findet. Die Cookie-Kopie liegt in einem
privaten Verzeichnis unter `/tmp` auf dem Host. Ein leeres temporäres
Dateisystem verdeckt den alten Ablageort unter `/workspace/.local/desktop`
ab dem Containerstart.
Pro Projekt führt der Helfer Vorbereitung, Start und Cookie-Bereinigung
nacheinander aus. Nach einem erfolgreichen `make up` entfernt er Cookie-Kopien,
deren Verzeichnisse der laufende Dienst nicht mehr einbindet.

Für grafische Programme über `ssh -X` kannst du bei lokalem Docker Engine
auf Linux in der Projektdatei `compose.yaml` unter `services.dev` die Zeile
`network_mode: host` ergänzen. `make tmux`, `make shell` und VS Code
übernehmen das aktuelle SSH-Display. Das passende Xauthority-Cookie liegt
pro Display in einer privaten Datei auf einem flüchtigen Dateisystem im
Container. Der Client erreicht
den SSH-Listener auf dem Loopback-Interface des Docker-Hosts direkt.
Wenn VS Code erstmals SSH-X11 nutzt, ergänzt der Helfer den Cookie-Mount.
Weitere SSH-Displays und parallele Headless-Aufrufe verwenden den Mount des
laufenden Dienstes. Ein Headless-Start nach `make down` räumt die alte
Cookie-Kopie auf. `make config` ist auch ohne laufenden Docker-Daemon möglich.
In tmux übernehmen neu geöffnete Panes die Umgebung des letzten Attach.
Bereits geöffnete Panes behalten ihre Prozessumgebung. Wenn deren alte
SSH-Verbindung beendet ist, öffne ein neues Pane für grafische Programme.
Dieser Modus teilt das gesamte Hostnetz. Das Standard-Bridge-Netz bleibt
für Projekte geeignet, die nur Terminal, Zwischenablage oder lokales X11 brauchen.

tmux kopiert mit `y`, `Ctrl-c` oder beim Loslassen der Mausauswahl per OSC 52
in die Zwischenablage des lokalen Terminals. Erlaube dafür in den
Terminaleinstellungen das Schreiben per OSC 52. Wähle zum Einfügen das
Ziel-Pane und nutze die Einfügetaste des Terminals, in Ghostty etwa
`Ctrl+Shift+V`. Das funktioniert auch über SSH zu einem Host ohne grafische
Sitzung. Über `Ctrl-b ]` fügst du den letzten tmux-Puffer ein. Für
`TERM=xterm-ghostty` braucht der Container den
[Ghostty-Terminfo-Eintrag](https://ghostty.org/docs/help/terminfo).

Fehlt eine persönliche tmux-Konfiguration im Home oder unter
`XDG_CONFIG_HOME`, legt der Container `~/.tmux.conf` mit dieser Zeile an.
Füge sie bei einer eigenen tmux-Konfiguration vor deinen Anpassungen ein:

```tmux
source-file /usr/local/share/devenv/tmux.conf.default
```

Die Vorgabe liegt im Image außerhalb des Home-Volumes. Eigene Dateien
bleiben beim Containerstart erhalten. Nach einem Neubau wird die Vorgabe
beim nächsten tmux-Start geladen. Wenn sich ein gebundener Socket bei
gleichem Pfad ersetzt, erstelle den Container mit `make down && make up` neu.

VS Code verwendet über „Reopen in Container“ denselben Dienst, Workspace und
Home-Speicher. Für SSH-X11 legt `make editor` eine private Cookie-Kopie
unter `/dev/shm` auf dem Host ab. Der Start-Hook kann sie nach „Rebuild
Container“ in das flüchtige Dateisystem des neuen Containers übernehmen.
Das Profil „Development“ startet die konfigurierte Shell über einen Starter
im Image und reicht die Argumente von VS Code weiter. Für lokales X11 kommen
die Werte aus der Compose-Umgebung. Bei abweichender Host-UID stellt der
Start-Hook eine für `dev` lesbare Cookie-Kopie bereit. Nach einem Template-Update
aktualisiert `make build` den Starter im Image. Laufzeit-Tokens können in
der ignorierten `secrets.env` stehen.

## OpenSpec und weitere Skills

Trage unter `services.dev.environment.OPENSPEC_TOOLS` die gewünschten
OpenSpec-IDs ein (z. B. `"codex,claude"`). `make openspec-init` richtet die
Projektdaten und Adapter ein. Bei `"none"` entsteht nur die OpenSpec-Struktur.
`make openspec-update` aktualisiert die eingerichteten Adapter mit OpenSpec.
Nach einer Änderung der Auswahl rufst du `make openspec-init` erneut auf.
Die Vorgabe umfasst Explore, Propose, Apply, Verify, Sync und Archive.

`provision-vm` kann mit `--dry-run` eine VM-Vorschau erstellen. Für einen
tatsächlichen VM-Start aktiviert der Betreiber die Anbindung an den lokalen
Docker-Daemon beim Einstieg mit
`DEVENV_DOCKER_SOCKET=/var/run/docker.sock make tmux`. Für wiederholte
Aufrufe exportiere die Variable in der Host-Sitzung. Der Socket gibt dem
Container Zugriff auf den Host-Daemon. Die VM selbst braucht KVM und TUN
auf dem Host. Freigaben und weitere Voraussetzungen stehen im Skill.

`commit` und `delegate-change` kannst du bei Bedarf aus dem separaten
Agent-Skills-Repository beziehen. Die Telegram-Konfiguration gehört zu
`delegate-change` und verwendet die projektspezifischen Laufzeit-Secrets.

## Eigene Git-Historie und Vorlagenupdates

Versioniere die Projektdateien samt `.copier-answers.yml`. Verfügbare
Template-Updates bezieht der Skill `template-update` aus der dort
gespeicherten Git-Quelle. Der Skill benötigt Git und Copier 9.19.1
(z. B. `pipx install copier==9.19.1`). Er wählt das neueste stabile Release,
prüft das Update auf einem separaten Branch und integriert es lokal.
Eigene Installationen und Mounts stehen weiterhin in Dockerfile und Compose.
Nach einem geprüften Update zeigen `make config` und bei Bedarf
`make rebuild` und `make up` die neue Umgebung.
