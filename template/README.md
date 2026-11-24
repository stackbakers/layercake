# Entwicklungsumgebung

Der Linux-Host braucht Git, Docker Compose mit Buildx, Make und Python ab
3.11 mit PyYAML (zum Beispiel das Paket `python3-yaml`).

| Befehl | Wirkung |
| --- | --- |
| `make` oder `make mux` | Startet die Dienste und öffnet oder verbindet den gewählten Multiplexer. |
| `make shell` | Öffnet die gewählte Shell im Dev-Container. |
| `make up` | Baut oder bezieht die Images und startet alle ausgewählten Dienste. |
| `make build` | Baut das ausgewählte Entwicklungsimage mit Cache. |
| `make rebuild` | Führt die Build-Schritte mit aktuell bezogenen Basis-Images und ohne Buildcache aus. |
| `make config` | Prüft die effektive Compose-Konfiguration. |
| `make stop` und `make down` | Stoppen oder entfernen Container. Das Home bleibt im benannten Volume. |

Sind die ausgewählten Dienste bereits aktiv, verbinden sich `make shell` und
`make mux` direkt. Nach Änderungen an Images oder Diensten wende sie mit
`make up` an. `make mux` und `make shell` verwenden für das äußere Terminal
`TERM=xterm-256color`. Ist der passende terminfo-Eintrag im Container installiert,
kannst du mit `DEVENV_TERM="$TERM" make mux` die Fähigkeiten deines Terminals
nutzen. `COLORTERM` wird vom Aufrufer übernommen.

Die Basis setzt `LANG=C.UTF-8` für UTF-8 mit sprachneutralen Meldungen.
Weitere Sprachen lassen sich in einem Profil-Layer installieren. Das Beispiel
`examples/layers/locale-en-us` im Template-Repository erzeugt auf Debian
`en_US.UTF-8` und setzt `LANG` und `LC_ALL`. POSIX verwendet `LANG`
als Vorgabe. `LC_ALL` überschreibt alle einzelnen Locale-Kategorien.

Bash und tmux sind die Vorgaben. tmux lässt sich mit `Ctrl-b d` verlassen,
Screen mit `Ctrl-a d`. `make mux` verbindet die Sitzung erneut. Für
„Reopen in Container“ startet VS Code dieselben Dienste über `make editor`.
Der Terminalstarter verwendet die Shell des ausgewählten Profils.

## Eigenes Profil und Profilwechsel

`workspace.yaml` beschreibt den Stack und `workspace.lock` sperrt die
Commits der direkten Eltern- und Layerreferenzen. Committe beide Dateien im
jeweiligen Git-Repository. Ein Profil kann ein Elternprofil und beliebig
viele Layer haben. Der Resolver lädt die Vorfahren und verarbeitet die
Layer je Profil in der angegebenen Reihenfolge. Explizite Einstellungen
für Shell und Multiplexer gelten ab ihrer Position im Stack.

Erzeuge ein privates Profil mit `make generate PROFILE=<Team-Git-Quelle>`
im Template-Repository. Verwende für die Nutzung auf mehreren Rechnern
eine dauerhafte Git-URL oder überall dieselbe relative
Repositoryanordnung. Versioniere und teile die private Profilkonfiguration
über dein eigenes Git-Repository.

```sh
mkdir -p .local
printf '%s\n' "$HOME/private profiles/anna/debug" > .local/workspace-path
make up
```

Der Verweis akzeptiert einen absoluten Pfad oder `~/…`. Das ausgewählte
Manifest muss über seine gesperrten Eltern vom Teamprofil abstammen.
Alternativ kann `.local/workspace/` ein eigenes `workspace.yaml` mit
Lock enthalten. Ohne lokalen Verweis oder lokales Manifest gilt das
Teamprofil. Wechsle den Verweis und rufe `make up` auf, um zwischen
Profilzweigen zu wechseln.

## Layer deklarieren

Dieses Beispiel ergänzt ein Toolchain-Repository und eine lokal
bereitgestellte Datei. Der Build mit dem Toolchain-Layer setzt voraus, dass
dessen Dockerfile Zsh und Screen installiert.

```yaml
version: 1
parent:
  source: ssh://git@example.org/team/app.git
  branch: main
layers:
  - id: toolchain
    source: ssh://git@example.org/infra/toolchain.git
    major: 2
    manifest: layer.yaml
  - id: team-defaults
    contributes:
      mounts:
        /opt/team: ./fixtures
shell: /bin/zsh
multiplexer: screen
```

Jede Git-Referenz wählt genau einen vollständigen `commit`, einen
`branch` oder eine `major`-Version stabiler Tags. Ein Elternprofil
verwendet standardmäßig `workspace.yaml`. Ein separates Layer-Repository
kann `layer.yaml` mit `version: 1` und `contributes` bereitstellen.
Relative Beiträge stehen relativ zum deklarierenden Manifest. Der mit `manifest` gewählte
Pfad steht relativ zum Git-Repository. Verschiedene Manifeste im selben
Repository führen eigene Locks neben der jeweiligen Datei.

Ein Beitrag kann `dockerfile`, `context`, `compose` und `mounts` enthalten. Das Dockerfile beginnt mit `FROM base` und baut
auf der vorherigen Stufe auf. `context` wählt einen abweichenden Kontext
innerhalb des Git-Baums. Die Vorlage trägt das Projekt-Dockerfile und
`compose.yaml` bereits als Beiträge ein. Ein Compose-Fragment verwendet
für relative Pfade sein eigenes Verzeichnis. In Compose veröffentlichst
du Dienste mit `ports: ["8080"]` auf je einem freien Hostport.
`docker compose -f .local/compose.json port <dienst> 8080` zeigt ihn an.
Eine feste Bindung belegt Hostadresse, Protokoll und Port am ganzen Daemon.
Abgewählte Dienste geben Ports frei und behalten ihre benannten Volumes.
Schreibbare Mounts aus gesperrten Git-Bäumen verwenden pro Checkout und
Revision eine separat gespeicherte Arbeitskopie.

Compose löst auch variable `include`- und `extends.file`-Pfade auf und
wertet eingeschlossene Dateien mit deren Interpolationsumgebung aus.
`!reset` und `!override` in der Layerdatei wirken auf frühere
Compose-Beiträge. Innerhalb eines Includes gelten die Direktiven für
dessen Dateigruppe. Workspace- und Manifest-Mounts werden separat angewendet.
Bei `command` und `entrypoint` übernimmt `null` den Image-Standard,
eine leere Liste setzt das Feld leer und ein fehlendes Feld erbt den Wert
aus dem vorherigen Layer.
Ein Layer kann benannte Volumes, Netzwerke, `configs` und `secrets` aus
den Compose-Dateien und Includes eines anderen Layers verwenden.
Werte aus dieser Umgebung und bereits ausgewertete Dienstumgebungen,
Startbefehle und Build-Argumente aus variabel ausgewählten Dateien können
in der erzeugten `.local/compose.json` stehen. Die Datei hat Modus `0600`
und liegt im von Git und den mitgelieferten Build-Kontexten
ausgeschlossenen Verzeichnis `.local/`.

Bei identischen Zielpfaden mit verschiedenen Quellen wählt
`conflicts.mounts` die gewünschte Layer-ID.
Mounts aus einem Dienstfragment außerhalb von `dev` adressierst du als
`dienst:/ziel`. Mit `id` am Profil kannst du seinen eigenen Beiträgen
eine feste ID geben.

Persönliche Konfiguration gehört in einen normalen Layer. Sein Dockerfile kann
Dateien nach `/home/dev` kopieren oder sie dort mit eigenen Werkzeugen einrichten.
Docker übernimmt den Image-Inhalt beim Einhängen in ein leeres Home-Volume.
Ein bestehendes Home pflegst du selbst, etwa mit vcsh in `make shell`.

## Updates und gemeinsames Release

```sh
make update
make update SCOPE=local
make update SCOPE=local LAYER=toolchain
```

`make update` aktualisiert Referenzen im aufrufenden Profil. Im
App-Checkout schreibt `SCOPE=local` in das ausgewählte private Profil.
`LAYER` beschränkt die Änderung auf den benannten direkten externen Layer.
Prüfe den ausgegebenen Revisionswechsel und committe den Lock beim
Eigentümer. Ein Kind übernimmt einen neuen Elterncommit mit seinem
eigenen Update. Build und Rebuild verwenden die vorhandenen Locks.

Nach einem Template-Update im Elternprofil übernimmt `make update` dessen
neue Profilrevision. Die Dateien unter `.devenv/` und die Template-Skills
gehören zu jedem Checkout. Aktualisiere sie im jeweiligen Kindprojekt
ebenfalls mit `template-update`. Danach wendet `make up` auf dem Host die
neuen Image- und Laufzeitdefinitionen an.

Template-Releases übernimmst du mit dem Skill `template-update` und
Copier 9.19.1. Seine [Anleitung](.agents/skills/template-update/SKILL.md)
beschreibt den geprüften Updatebranch, die gemeinsame Lockauflösung und
die Wiederaufnahme. Ein Template-Update berücksichtigt das Teamprofil.

```sh
make build SCOPE=team
make release OUT=../team-release
```

Beide Befehle verwenden Manifest und Lock aus dem beim Aufruf aufgelösten
App-HEAD. Das Release erzeugt in einem neuen oder leeren Ausgabeordner
ein Projektarchiv, ein Herkunftsmanifest mit App-Commit und eine
SHA-256-Prüfsummendatei. Lokale Profilauswahl, Home und uncommittete
Dateien liegen außerhalb der Build- und Release-Eingaben.

## SSH, X11 und weitere Skills

Ist `SSH_AUTH_SOCK` ein lokaler Socket, bindet der Starter den Agenten ein.
`ssh-add -l` zeigt die verfügbaren Schlüssel. Für SSH während eines
Docker-Builds kannst du Compose `build.ssh: [default]` und einen
BuildKit-SSH-Mount im Dockerfile verwenden.

Ein lokaler X11- oder XWayland-Display wird mit passendem Xauthority-Cookie
eingebunden, wenn `DISPLAY`, Socket und `xauth` vorhanden sind. Für
`ssh -X` über Linux mit `network_mode: host` in einem Compose-Beitrag
übernehmen `make mux` und `make shell` das aktuelle SSH-Display samt
Cookie pro Einstieg. Der Editorstarter verwendet das lokale Desktop-Display.
Runtime-Tokens können in der ignorierten `secrets.env` stehen.

Beim normalen Start bindet die Umgebung den vorhandenen lokalen Docker-Socket
und das Hostgerät `/dev/kvm` mit ihren Gruppen-IDs ein. Prozesse im
Entwicklungscontainer können über den Socket den Host-Daemon steuern.
`DEVENV_DOCKER_SOCKET` überschreibt den Socketpfad, ein explizit leerer Wert
deaktiviert die Einbindung. Der VM-Skill startet Geschwistercontainer auf dem
Linux-x86_64-Host. Mit `$provision-vm` beginnt der Dialog bei der
Wahl des Betriebssystems. Bekannte Wünsche wie Release oder Desktop kannst
du direkt mitgeben. Der Skill wählt ein geeignetes Bootmedium, schlägt passende
Ressourcen vor und prüft den Gastzugang. Operator-VMs behalten ihre Disk.
Automatisierte Testläufe erhalten eine eigene temporäre VM mit Bereinigung.
[VM-Anleitung](.agents/skills/provision-vm/SKILL.md)

## Bubblewrap und Codex-Sandbox

Beide Basis-Images enthalten Bubblewrap. Die Workspace-Sandbox unterstützt
einen Linux-`amd64`-Host mit lokalem rootful Docker, Seccomp, AppArmor mit
ABI 4 und verfügbaren User-Namespaces. Der Hostadministrator kann nach
Prüfung das mitgelieferte Profil installieren und laden.

```sh
sudo sh .devenv/sandbox/install-host.sh
```

Der Installer schreibt `/etc/apparmor.d/devenv-agent-delivery-v1` und
lädt dieses Profil. Docker-Standardprofile und globale Kernel-Einstellungen
bleiben erhalten. Die gestartete Entwicklungsumgebung verwendet dann für
`dev` das benannte Enforce-Profil, das mitgelieferte Seccomp-Profil und
die Docker-Pfadmasken außerhalb von `/proc`. Diese Ausnahme ermöglicht
Bubblewrap, ein eigenes Procfs im neuen PID-Namespace einzuhängen.
Andere Compose-Dienste behalten ihre jeweiligen Sicherheitseinstellungen.

Standardmäßig erkennt `make` das geladene Enforce-Profil, wenn der
Host die AppArmor-Liste lesbar macht. Andernfalls erkennt es die
mitgelieferte Profildatei unter `/etc/apparmor.d`. Für den Aufruf aus
einem anderen Container am lokalen Docker-Socket ist die Hostdatei
oft unsichtbar. Setze dort die Auswahl einmal im Projekt.

```sh
mkdir -p .local
printf '%s\n' on > .local/sandbox
make up
```

`DEVENV_SANDBOX=on` setzt die Auswahl für einen Aufruf.
`DEVENV_SANDBOX` hat Vorrang vor `.local/sandbox`. `off` wählt die
normale Docker-Konfiguration, `auto` verwendet die Erkennung. Auf
anderen Hosts kann der Workspace im Standardmodus weiterlaufen.
`make up`, `make shell`, `make mux` und der VS-Code-Einstieg über
`make editor` wenden die Auswahl beim Start an. Für Neuerstellung
und Änderung der Auswahl verwende `make up`.

```sh
make shell
bwrap --unshare-user --unshare-pid --unshare-net --ro-bind / / --dev /dev --proc /proc -- /bin/true
codex sandbox -- /bin/true
```

Der zweite Test benötigt die separat in einem Profil oder im Home
installierte Codex-CLI. Die Befehle prüfen die Sandbox ohne Modellaufruf.
Bei einem AppArmor-Fehler prüfe auf dem Docker-Host das geladene Profil.
Bei einem Bubblewrap-Fehler prüfe die Ausgabe von `make up` und die
Hostregeln für User-Namespaces. VS Code prüft den tatsächlich gestarteten
Container bei jedem Start und beim Verbinden. Ein nativer „Rebuild
Container“ kann den vorbereiteten Container über Compose neu erstellen.
Wenn der Sandbox-Check danach fehlschlägt, führe auf dem Docker-Host
`make down` gefolgt von `make up` aus. Öffne anschließend
„Reopen in Container“. Das Home-Volume bleibt dabei erhalten.
