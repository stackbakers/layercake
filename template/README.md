# Projektumgebung

Docker-/VS-Code-Umgebung aus einer versionierten Copier-Vorlage. Keine
Quellhistorie, Entwicklungstests, OpenSpec-Inhalte oder Delivery-Konfiguration.

## Quickstart

Host: Python 3, Make, Docker Compose ≥2.24, Linux x86_64, AppArmor ABI 4,
Usernamespaces. Basisimage: Debian mit vorhandenem Nicht-root-Benutzer;
Defaults `devenv/core:latest`, `vscode`. UID/GID passend zum Host konfigurieren.
SSH-Agent mit gültigem `SSH_AUTH_SOCK` vor `make init` bereitstellen.

```sh
make init                       # vorhandene .env bleibt erhalten
# .env prüfen: Projektname, Image, Benutzer, Home und SSH-Agent
# Einmalig auf dem Host nach administrativer Freigabe:
sudo sh infra/security/install-host.sh
make host-check
make up
make shell                      # alternativ: make tmux
```

VS Code: **Dev Containers: Reopen in Container**. `initializeCommand` startet
Make auf dem Host; Post-Start prüft die Sandbox. Neubau: auf dem Host
`make stop`, `make recreate`, dann Reopen; kein **Rebuild Container**.

[Sicherheitsmodell, Hostinstallation und Diagnose](docs/security.md).

## Eigene Git-Historie und Vorlagenupdates

```sh
git init
git add .
git commit -m "Initialize generated project"
```

- `.copier-answers.yml` versionieren: Quelle, Release-Ref, vollständiger Quellcommit,
  Antworten. Keine Secrets und keine manuellen Metadatenänderungen.
- `.env.example` enthält den generierten Projektnamen; `.env` bleibt lokal.
- Updates: Python ≥3.10, Git ≥2.27, Copier exakt **9.19.1**, beispielsweise
  `pipx install 'copier==9.19.1'`. `COPIER_PYTHON`: Interpreter der Copier-Umgebung;
  sowohl Prüfwerkzeug als auch `-m copier` damit ausführen.
- Quelle und unveränderte Release-Tags müssen erreichbar sein. Worktree/Index
  sauber; lokale Anpassungen vorher bewusst committen.
- `$template-update`: explizites Release oder neuestes kompatibles stabiles Release
  derselben Major-Linie; Zielcommit vor Änderungen berichten. Kein HEAD/Downgrade.
- Ein Render auf eigenem Branch; Herkunft, Diff, Konfliktmarker, `.rej` und
  unmerged Index prüfen. Integration erst nach erfolgreichen Projektchecks.
- Konflikte/Fehler: Branch und Lösungen erhalten, dokumentierte Wiederaufnahme;
  kein zweiter Render. Änderungen am Hauptbranch blockieren die Integration.
- Updateauftrag: nötige lokale Commits und Integration. Push, Veröffentlichung,
  Containerneustart und privilegierte Hostaktionen separat beauftragen.
- Fehlende Basis: anhalten; Altprojektmigration nur mit ausdrücklichem Auftrag,
  belegter alter Basis, temporärer Generierung und Schutz fachlicher Dateien.
- Dateibaum-Reproduzierbarkeit umfasst keine beweglichen Images/apt/npm-Quellen.

[Update-Skill](.agents/skills/template-update/SKILL.md) ·
[Migration](.agents/skills/template-update/references/migration.md)

## Projektbesessene Erweiterungen

| Datei | Anpassung |
| --- | --- |
| `project/packages.txt` | Debian-Paketnamen, ein Name pro Zeile; leere Zeilen/volle Kommentarzeilen ignoriert; danach neu bauen |
| `project.mk` | Make-Ziele; `bootstrap-project` für Anwendungsabhängigkeiten; eigene Prüfziele |
| `compose.project.yml` | Zusätzliche Dienste/Volumes; in `.devcontainer/devcontainer.json` zu `dockerComposeFile` hinzufügen |
| `.devcontainer/devcontainer.json` | Projektbezogene Editorintegration |
| `.env`, `project/`, `project.mk` | Projektbesitz |
| `infra/`, Basis-Compose und Make-Include | Zentral gepflegte Infrastruktur |

Compose-Dateiliste beispielsweise `["../docker-compose.yml", "../compose.project.yml"]`;
Make und VS Code verwenden dieselbe Liste. Bei Bedarf `runServices` anpassen;
Engine-Laufzeitoptionen ausschließlich über Compose definieren.
`bootstrap` ruft `bootstrap-project` auf; keine Template-Testpakete im Projekt.

OpenSpec selbst initialisieren; Provider-Skills dabei projektspezifisch erzeugen.
Mitgeliefert: `commit`, `delegate-change`, `provision-vm`, `template-update`.
Claude-Einstieg verweist auf die kanonische Delegationsanleitung. Rollen, Budgets
und lokale Freigaben erst im Projekt einrichten.

## Interaktive Umgebung

`project/interactive-env.json` ist ein JSON-Objekt mit Variablennamen als Schlüsseln.
Jede Projektregel **ersetzt die gesamte Standardregel** desselben Namens; weitere
Namen ergänzen die Standards. Beispiel:

```json
{
  "EXTRA": {"mode": "host", "missing": "omit", "empty": "empty"},
  "COLORTERM": {"mode": "value", "value": "24bit"},
  "DISPLAY": {"mode": "disabled"}
}
```

`host` liest den Wert erst beim Aufruf. `missing` behandelt eine nicht gesetzte,
`empty` eine gesetzte leere Hostvariable; beide müssen `omit` (kein Exec-Override,
Containerwert bleibt maßgeblich) oder `empty` (explizit leer übergeben) sein.
`value` setzt den String `value` auch leer. `disabled` erzeugt keinen Override;
es entfernt keinen bereits im Container gesetzten Wert.

Standardregeln: `TERM`, `VTE_VERSION`, `DISPLAY` verwenden `host` mit jeweils
`missing=empty, empty=empty`; `TZ` verwendet `host` mit jeweils `omit`;
`COLORTERM` verwendet `value` mit `truecolor`. Eine fehlende Datei entspricht `{}`.
Namen müssen `[A-Za-z_][A-Za-z0-9_]*` erfüllen. Pro Modus sind ausschließlich die
oben genannten Felder erlaubt, doppelte Schlüssel und widersprüchliche Felder
führen vor Docker-Ausführung zum Fehler. Feste Werte müssen Strings ohne NUL sein.

Hostvariablen für Make exportieren, beispielsweise `export EXTRA='a b;$x'` und
`make shell`; zusätzliche Namen benötigen keine Änderung am Makefile oder Python.
Werte werden als einzelne Argumente übergeben, ohne Shell-Auswertung. Dieselben
Regeln gelten für direkten Python-Aufruf, `make shell` und `make tmux`.
`tmux new-session -A -s docker` erstellt eine Sitzung oder hängt an eine bestehende
an: die Regeln gelten in beiden Fällen für den Exec-Aufruf. Bereits laufende
Server, Sitzungen und Prozesse erhalten dadurch keine nachträgliche Neukonfiguration.
Neue tmux-Fenster unterliegen zudem den eigenen tmux-Umgebungsregeln.
Die interaktive Umgebung ändert keine Umgebungsfilter der isolierten Worker;
deren Filter und Richtlinien bleiben unabhängig davon wirksam.

## Codex-Defaults

Das Image liefert `/etc/codex/config.toml` als systemweite, persönlich
überschreibbare Defaults, auch für bereits vorhandene Home-Volumes:

```toml
approval_policy = "never"
sandbox_mode = "danger-full-access"

[tui]
vim_mode_default = true
alternate_screen = "never"
copy_on_select = "never"

[tui.keymap.global]
copy = []
```

Vim startet den Composer im Normalmodus; `i` aktiviert Insert, `Esc` kehrt
zurück. **YOLO** bedeutet hier vollen lokalen Codex-Zugriff ohne Codex-Sandbox
und ohne technische Befehlsfreigabeabfragen. Containergrenzen, verwaltete
Einschränkungen und die Freigaberegeln in `AGENTS.md` gelten weiterhin.

Inline-Darstellung erhält den Terminal-Scrollback und gibt die Verlaufsbedienung
an tmux ab; dafür entfällt die Codex-eigene Vollbild-Verlaufsbedienung. Automatisches
Kopieren bei Auswahl und der globale Codex-Kopier-Shortcut sind deaktiviert.
Das schaltet nicht sämtliche Codex-Maus- oder Clipboard-Funktionen ab.
Bestehende tmux-/xclip-Bindungen für PRIMARY und CLIPBOARD sowie die
Codex-Paste-Erkennung bleiben erhalten; tmux-Dotfiles werden nicht geändert.

Persönliche Werte in `~/.codex/config.toml` haben Vorrang. Vorhandene Schlüssel
gezielt ändern und keine doppelten TOML-Tabellen anlegen. Beispiel für klassische
Sandbox-Overrides und eigene Bedienung (Top-Level-Schlüssel vor `[tui]`):

```toml
approval_policy = "on-request"
sandbox_mode = "read-only"
model_verbosity = "low"
[tui]
vim_mode_default = false
alternate_screen = "always"
copy_on_select = "always"
[tui.keymap.global]
copy = ["ctrl-y"]
```

Alternativ ein persönliches Permission-Profil verwenden; im persönlichen File
hierzu die klassischen `sandbox_mode`-/`sandbox_workspace_write`-Werte entfernen:

```toml
approval_policy = "on-request"
default_permissions = "personal-read-only"
[permissions.personal-read-only]
extends = ":read-only"
```

Das Image setzt selbst kein `default_permissions`. Der Build-Smoke prüft beide
Override-Formen gegen die installierte Codex-Version, einschließlich effektiver
Berechtigungen und unveränderter persönlicher Dateien. Er nutzt isolierte Homes,
`--strict-config`, `config/read` sowie einen kurzlebigen `thread/start` ohne
Modell-Turn und weist unbekannte Schlüssel zurück. Das ersetzt keine interaktive
Clipboard-Abnahme.

Aktivierung nach passender Freigabe: Image neu bauen, Container mit bestehendem
Home neu erstellen (`make stop`, `make recreate`) und Codex neu starten. Laufende
Sitzungen übernehmen die Defaults nicht rückwirkend. Es werden keine Home-Dateien
migriert. Rollback: vorheriges Image verwenden und Container neu erstellen oder
die gewünschten persönlichen Overrides setzen.

Interaktive Abnahme in der tatsächlichen tmux-/xclip-Umgebung: Vim-Normalstart
und `i`/`Esc`, Terminal-Scrollback und Mausauswahl im tmux-Copy-Modus prüfen;
über die bestehenden Bindungen nach PRIMARY und CLIPBOARD kopieren und aus beiden
einfügen. Mehrzeiligen Text einfügen und vor dem bewussten Absenden kontrollieren,
dass er vollständig im Composer steht und keinen Turn ausgelöst hat. Erst nach
dieser Abnahme ist der Clipboard-Konflikt als behoben nachgewiesen.

## Betrieb und Persistenz

| Target | Wirkung |
| --- | --- |
| `make`, `all`, `build` | Service-Image bauen |
| `rebuild` | Build ohne Cache; Basisimage nicht automatisch neu laden |
| `up` | Bauen und Engine-Container starten |
| `stop` | Container und IDE-/tmux-Prozesse stoppen |
| `recreate` | Nach Stop neu bauen/erstellen; Volumes erhalten |
| `shell`, `tmux` | Shell bzw. Sitzung `docker` öffnen |
| `config` | Compose validieren |
| `down` | Container/Netzwerk entfernen; Home bleibt |

Workspace: Bind-Mount nach `/workspace`. Home: `<compose-projektname>_home`;
Erstbefüllung aus dem Image nur bei leerem Volume. Anmeldungen, Dotfiles und
History bleiben bei Neuerstellung erhalten; laufende Prozesse nicht.
Neue Images überschreiben kein vorhandenes Home. Dotfiles bei Bedarf mit
`vcsh pull` aktualisieren; SSH-Zugriff erforderlich. `down -v` löscht Volumedaten.

Beim Containerstart werden `~/.cache`, `~/.local` und `~/.npm` bei Bedarf angelegt
und samt Inhalt dem konfigurierten Entwicklungsbenutzer und seiner primären Gruppe
zugeordnet. Das korrigiert auch falsche Besitzer in bestehenden Home-Volumes.
Symlinks werden nicht verfolgt; andere Home-Inhalte bleiben unverändert.

Basisimage aktualisieren: Image im selben Daemon bereitstellen, `CORE_IMAGE`
prüfen, `make stop`, `make recreate`, VS Code Reopen. Neue `@latest`-npm-Pakete:
`make stop`, `make rebuild`, `make recreate`. Kein automatisches Update laufender Tools.

## Docker und Credentials

Host-Daemon über `DOCKER_SOCKET_PATH` (Default `/var/run/docker.sock`), Mount nach
`/var/run/docker-host.sock`; lokaler Proxy stellt `/var/run/docker.sock` bereit.
Host-Socket muss existieren; GID und Rechte werden nicht geändert. Bind-Quellen
werden vom Host aufgelöst; `/workspace` muss dort nicht existieren.
Prüfung: `docker version`, `docker compose version`, `docker buildx version`.

DSH-Key optional in `~/.config/dsh/key.env` auf dem Host, Modus 0600:
`DEEPSEEK_API_KEY=…`. Kein zusätzlicher Compose-`environment`-Eintrag gleichen
Namens, auch kein leerer. Fehlende Datei lässt den Key ungesetzt.
Nach Änderung `make stop`, `make recreate`, Reopen; kein Rebuild nötig.
Inspect/Compose-Ausgaben und `.local/dev-container/` können Secrets enthalten.

## Delegation und Telegram

`$delegate-change` koordiniert Klartextaufträge oder vorhandene OpenSpec-Changes
in der aktiven Sitzung. Genau ein Implementierer schreibt, führt relevante Checks
aus, stagt eigene Änderungen und verwendet `commit`. Ein frischer Reviewer prüft
mit `review-agent` den gesamten Change gegen die feste Ausgangsbasis. Alle Befunde
gehen zurück in die Korrekturschleife; Abschluss erst ohne offene Befunde und mit
erfolgreichen erforderlichen Prüfungen. Keine Zeit- oder Rundengrenzen.

Supervisor empfohlen: GPT-6.1 Sol High. Implementierer je Runde Terra/Sol
Low/Medium/High; erstes Review Astra High, weitere Astra Low/Medium/High nach Aufwand.
Native Agentenwerkzeuge, passende Modelle sowie `commit` und `review-agent` sind
Voraussetzung. `review-agent` muss in der Zielumgebung separat verfügbar sein;
der Skill meldet fehlende Voraussetzungen vor Implementierungsbeginn.

**Breaking Change:** `agent-delivery`, Ressourcenregister, persistente Runs,
Budgets, Premiumverwaltung, Prüfbelege und Runner-Konfiguration entfallen.
Private alte Daten bleiben unangetastet; keine Migration oder Wiederaufnahme.
Aktive alte Prozesse vor dem Umstieg prüfen und nur autorisiert beenden.
Allgemeine Container-Schutzmechanismen und Runtimechecks bleiben erhalten.

Telegram nutzt den eigenständigen `delegate-telegram`-Helfer: lokale explizite
Bot-/Chat-/Benutzer-/Threadbindung, dauerhafte Inbox/Outbox, freie Nachrichten.
Token ausschließlich lokal über `AGENT_DELIVERY_TELEGRAM_TOKEN`; Compose lädt
optional `.agent-delivery/telegram.env`. Vor/nach jedem Schritt und beim Warten
Inbox prüfen, mit `claim` übernehmen, nach Bearbeitung `ack` bestätigen.
Queue-Annahme bedeutet keine Bearbeitung. Stop/Pause gelten an sicheren
Werkzeuggrenzen, Plattformfreigaben bleiben erforderlich. Fehlende Queue/Daemon-
Unterstützung verhindert keine manuelle Inboxübernahme und wird sichtbar gemeldet.
Bestehende Images benötigen einen separat beauftragten Neubau für den globalen
Helfer; lokal kann das Python-Skript aus dem Skillpfad verwendet werden.

Bei jedem Aufruf Telegram prüfen und verwenden: bestehende Sitzung weiterverwenden
oder nach geordnetem Empfängerübergang `adopt --thread UUID` ausführen. Die
Projektbindung samt Nachrichten, Claims und Cursor bleibt erhalten. `bind` erzeugt
eine neue Autorisierung und trennt alte Einträge. Ohne funktionierende Bridge
mit ausdrücklichem Hinweis lokal weiterarbeiten; keine Zustellung behaupten.

Eigene Implementierungen werden gezielt committed und nach Prüfungen sowie
gegebenenfalls unabhängigem Review einmal lokal mit einem annotierten SemVer-Tag
abgeschlossen. Inkompatible Änderungen erhöhen Major, Features Minor, übrige
Änderungen Patch; ohne Basis gilt `v0.1.0`. Passende Abschlusstags wiederverwenden,
Kollisionen niemals überschreiben. Reine Planung ist ausgenommen. Push,
Veröffentlichung und Deployment benötigen gesonderte Aufträge; Details in AGENTS.md.

[Skill](.agents/skills/delegate-change/SKILL.md) ·
[Telegram: Einrichtung, Befehle und Wiederanlauf](.agents/skills/delegate-change/references/telegram.md)

## Virtuelle Maschinen

Lokaler Linux-x86_64-Docker-Host, KVM, `/dev/kvm`, `/dev/net/tun` erforderlich;
Docker Desktop/ARM64 nicht unterstützt. Geräte/NET_ADMIN nur im VM-Container.

```sh
python3 .agents/skills/provision-vm/scripts/provision-vm.py ubuntu --dry-run
# Konkrete Ressourcen, Geräte, Downloads, Netzwerk und Ports freigeben lassen.
python3 .agents/skills/provision-vm/scripts/provision-vm.py ubuntu
```

Defaults: 2 CPUs, 4G RAM, 64G Disk, Host-Loopback-Port 8006; Optionen `--cpus`,
`--ram`, `--disk`, `--name`, `--port`. `ubuntu`: Desktop, `ubuntus`: Server.
Digest-gepinntes QEMU-Image 7.50, bewusst über `QEMU_IMAGE` überschreibbar.
Erststart lädt Image/Installationsmedium; Installation interaktiv über
`http://127.0.0.1:8006/`. Laufender Container bedeutet keinen installierten Gast.

Konfiguration `.local/vms/<name>/compose.json`, Volume `<projekt>-vm-<name>_storage`.
Identische Aufrufe verwenden dieselbe VM; geänderte Konfiguration unter gleichem
Namen und parallele Starts werden abgelehnt. Status/Logs/Stop-Befehle liefert der
Helfer. `stop`/`down` erhalten Daten; `down -v` benötigt Löschfreigabe.
`make down` stoppt keine VMs in separaten Compose-Projekten.

## Rechte und Freigaben

Passwortloses sudo und Docker-Socket-Zugriff sind keine Isolation gegenüber dem
Host. Agenten benötigen vor sudo/su und privilegierten Docker-Aktionen konkrete
Freigaben gemäß `AGENTS.md`; dieselbe Unix-ID trennt Mensch und Agent nicht.
OpenCode-Muster für direkte sudo/su-Aufrufe erfassen keine indirekte Rechteerhöhung.
Automatische Bestätigung oder Agent-Overrides dürfen Projektregeln nicht umgehen.
