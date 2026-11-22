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

`make check` prüft Generator, Auflösung und Updatepfade. `make acceptance`
führt die Live-Abnahme auf einem Linux-Runner mit Docker Engine,
Compose, Buildx, Git, Make, Python 3.11+ mit PyYAML, OpenSSH-Client und
-Agent, Xvfb, xauth sowie xdpyinfo aus. Das Elternverzeichnis des Checkouts
oder `ACCEPTANCE_TMPDIR` muss für den Runner und den Docker-Daemon unter
demselben Pfad erreichbar sein. Für Docker außerhalb des Runner-Netzes
setzt `ACCEPTANCE_DOCKER_HOST` die Adresse der veröffentlichten Testports.
