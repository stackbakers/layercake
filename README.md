# devenv-template

Entwicklungs-Workspaces mit Git, Docker Compose und einem persistenten Home
je App-Checkout. Profile vererben Buildstufen, Dienste und Mounts.
Debian ist die Vorgabe. Alpine steht als zweite Basis zur Wahl.

```sh
make generate NAME=organisation REF=vX.Y.Z OUT="$HOME/projects/organisation"
make generate NAME=team-app REF=vX.Y.Z OUT="$HOME/projects/team-app" \
  PROFILE="$HOME/projects/organisation"
```

Der Starter verwendet Docker und Make. Die Ausgabe liegt in einem neuen oder
leeren Verzeichnis außerhalb der Quell-Checkouts. Er erzeugt ein eigenes
Git-Repository mit Manifest, Lock und Copier-Metadaten im Initialcommit.
Jedes so erzeugte Projekt kann erneut als Elternprofil dienen.

- Ohne `REF` verwendet `make generate` das numerisch höchste stabile Release-Tag der Quelle.
  `REF` wählt ein stabiles Template-Tag. `SOURCE` wählt einen vorliegenden
  Template-Checkout oder eine Git-URL. `VARIANT=alpine` wählt Alpine.
- `PROFILE` nimmt eine Git-Quelle und optional einen Manifestpfad, zum Beispiel
  `PROFILE="$HOME/profiles/anna#debug/workspace.yaml"`. Der Generator sperrt
  die aktuelle Standardbranch-Revision des Elternprofils.
- `PROFILE_ROOTS` stellt weitere lokale Quellwurzeln schreibgeschützt bereit.
  Mehrere Wurzeln werden durch Zeilenumbrüche getrennt. `PROFILE_SSH=1`
  gibt den Agenten auch für SSH-Eltern innerhalb eines lokalen Profils
  weiter. Der Starter benötigt dafür einen laufenden SSH-Agenten sowie
  geprüfte Hostschlüssel in `$HOME/.ssh/known_hosts`.

Direktes Copier-Rendering mit installiertem Copier 9.19.1 ist ebenfalls
möglich. Initialisiere Git im Projekt und führe das Update vor dem ersten
Commit aus. Bei Ableitung ergänze `-d profile_source=GIT-QUELLE` und bei
abweichendem Manifest `-d profile_manifest=pfad/workspace.yaml`.

```sh
copier copy --defaults --vcs-ref vX.Y.Z -d project_name=team-app GIT-QUELLE team-app
git -C team-app init -b main
make -C team-app update
```

Der [Projekt-Quickstart](template/README.md) erläutert Profilwahl, Einstieg,
Updates und gemeinsames Release. [Beispiele](examples/README.md) zeigen
wiederverwendbare Layer. Im Template-Repository erzeugt `make release`
weiterhin ein Vorlagenbundle aus `SOURCE` und `REF`.

`make check` prüft Generator, Auflösung und Updatepfade in der Toolchain.
`make acceptance` startet die Live-Abnahme im Toolchain-Container. Xvfb,
xauth und xdpyinfo sind dort installiert. Ein eigenes Testvolume stellt
Checkout, SSH-Agent und X11-Socket unter Pfaden bereit, die auch der lokale
Docker-Daemon für die Testcontainer auflösen kann. Der Runner nutzt den
Docker-Socket und das Hostnetz für die Prüfung veröffentlichter Ports.
Auf dem Linux-Host genügen für diesen Einstieg Docker mit Compose und Buildx,
Git, Make und Python 3.11+. `ACCEPTANCE_DOCKER_HOST` überschreibt die
Zieladresse für veröffentlichte Testports.

`make acceptance-vm` prüft in einem generierten Workspace den Start eines
QEMU-Testcontainers, dessen Konsole und die Bereinigung nach dem Test.
Als kleine Boot-Fixture dient das Alpine-Kürzel des QEMU-Images. Der Test
verwendet zwei vCPUs, 4 GiB RAM, eine wachsende 64-GiB-Disk, KVM, TUN,
`NET_ADMIN` und einen dynamischen lokalen Konsolenport.

`make acceptance-sandbox` prüft Bubblewrap und die Codex-Sandbox im
generierten Workspace über die normalen Einstiegspunkte. Der
Linux-`amd64`-Docker-Host benötigt das geladene
[AppArmor-Profil](template/README.md#bubblewrap-und-codex-sandbox).
Die Abnahme nutzt denselben lokalen Docker-Runner wie `make acceptance`.
Sie installiert `@openai/codex@0.171.0` im Testimage und führt lokale
Sandbox-Kommandos ohne Modellaufruf aus.
