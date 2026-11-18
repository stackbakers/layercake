# devenv-template

Eigenständiges Entwicklungs-Template für Docker Compose auf Linux.
Debian ist die Vorgabe, Alpine eine zweite Basis. Die zentralen
Projektdateien sind Compose und Dockerfile. Der Terminal-Einstieg
verwendet tmux, der VS-Code-Adapter denselben Container.

Mit Docker und Make kannst du ein veröffentlichtes Tag direkt erzeugen:

```sh
make generate NAME=mein-projekt REF=vX.Y.Z OUT=/vorhandener/ordner/mein-projekt
make generate NAME=mein-alpine REF=vX.Y.Z VARIANT=alpine OUT=/vorhandener/ordner/mein-alpine
```

`SOURCE` kann auf einen Git-Checkout oder eine Git-URL mit stabilen
Tags zeigen. `make release` erzeugt mit den gleichen Parametern
ein Archiv mit Prüfsummen. Alternativ mit lokal installiertem
Copier 9.19.1:

```sh
copier copy --defaults --vcs-ref vX.Y.Z -d project_name=mein-projekt GIT-QUELLE mein-projekt
```

Im erzeugten Verzeichnis startet `make` die Umgebung. Der
[Projekt-Quickstart](template/README.md) beschreibt Start, SSH,
Zwischenablage, OpenSpec und Updates. Unter [Beispiele](examples/README.md)
stehen frei auswählbare Agenten, OS-Pakete, Runtime-Tools und Dotfiles.

`make check` prüft die Vorlage und den Updatepfad. Mit einer lokalen
Python-Umgebung kannst du die Tests auch über
`python -m unittest discover -s tests -t . -v` ausführen.
