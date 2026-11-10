# Design

## Context

Siehe proposal.md für die Motivation. Root-Make bindet `template/infra/devenv.mk` ein, installiert mit bootstrap bisher eine .venv und führt unittest sowie Shellsyntaxprüfungen lokal aus. `tools/template-release.py` validiert Copier 9.19.1, Release, Namen, Ziel und Herkunft und rendert zuerst temporär. Der bestehende Compose-Service heißt ebenfalls devenv-template, dient aber dem interaktiven Entwicklungsbetrieb. Einige Tests setzen Docker-CLI oder verfügbare Bubblewrap-Policies voraus und weisen fehlende Voraussetzungen bereits als Skip aus.

## Goals / Non-Goals

**Goals:** Ein Host-Einstieg für alle Templateoperationen, weiterverwendete Generatorlogik, nachvollziehbare Quellen und Hostbenutzerrechte.

**Non-Goals:** Zielrepo-Updates containerisieren, bestehende Projekt-Makefiles ändern, interaktives Entwicklungsimage ersetzen, privilegierte Runtimechecks in den Toolchaincontainer verlagern oder vollständige Image-Reproduzierbarkeit versprechen.

## Decisions

1. **Dediziertes Image und schlanker Hoststarter.** `tools/` erhält Toolchain-Dockerfile und POSIX-Shell-Starter. Das Image `devenv-template:toolchain` enthält Python, Git, Make, Shell und Copier aus requirements-dev.txt sowie die für bestehende Tests benötigten unprivilegierten Werkzeuge. Docker-CLI/Compose dienen nur lokalen Konfigurationsprüfungen, ohne Socket. Das große Entwicklungsimage würde unnötige Agententools und Hostkonfiguration voraussetzen. Der Buildkontext wird durch eine Dockerfile-spezifische Ignore-Datei auf Buildinputs begrenzt; .git und lokale Secrets gehen nicht an den Builder.

2. **Make-Schnittstelle.** Root-bootstrap baut das Image; generate, release, check, test und test-plain bereiten es über den Buildcache ebenfalls vor, sodass ein explizites bootstrap optional ist. generate/release verlangen NAME, REF und OUT; SOURCE entspricht standardmäßig dem absoluten Checkoutpfad. Fehlende Parameter werden vor dem Build geprüft. Werte werden über sauber getrennte Argumente bzw. Umgebungsvariablen weitergereicht, ohne eval oder Einbettung in Shellcode. Innerhalb des Containers werden dedizierte interne Prüfaufrufe verwendet, damit kein rekursiver Dockerstart entsteht. Root-build/up behalten ihre bisherige Bedeutung für die Entwicklungsumgebung.

3. **Hostpfade und Herkunft.** Unterstützter Einstieg ist die POSIX-Hostshell mit lokalem Docker-Daemon und bereits vorhandenem Checkout. Lokale Quelle und Checkout werden unter ihrem aufgelösten absoluten Hostpfad read-only eingebunden; so bleibt _src_path ohne nachträgliche Metadatenänderung korrekt. Der vorhandene Ausgabeparent wird read-write unter demselben absoluten Pfad eingebunden. Überlappungen, die den Quellschutz aufheben, werden vor dem Run abgewiesen; ein separater Ausgabeparent außerhalb der Quelle ist der dokumentierte Standard. Relative OUT/SOURCE-Pfade werden relativ zum aufrufenden Repository aufgelöst. Kein automatisches Anlegen fehlender Parents. Container-/Remote-Daemon-Aufrufe mit abweichenden Hostpfaden werden nicht als unterstützter Einstieg dokumentiert.

4. **Lebenszyklus und Rechte.** `docker run --rm --user UID:GID` ohne festen Containernamen, Socket, Geräte, zusätzliche Capabilities oder Privileged-Modus. HOME, temporäre Renderdaten und Bytecode liegen im temporären Container; der Checkout bleibt unverändert. Git-safe.directory wird ausschließlich für die explizit gemountete lokale Quelle gesetzt, nicht global per Wildcard. Fehler und Signale müssen am Host sichtbar sein; parallele Aufrufe verwenden getrennte Container. Öffentliche Git-URLs sind zulässig; private Quellen werden zunächst über einen bereits authentifizierten lokalen Checkout genutzt. Es werden keine Host-Credentials automatisch weitergereicht.

5. **Prüfungen und Dokumentation.** Bestehende Tests bleiben erhalten; Umgebungs-Skips werden ausgewiesen und gelten nicht als Live-Sandboxnachweis. README erklärt zuerst Host-Make und die automatische Container-Toolchain; docs/development.md dokumentiert Targetmatrix, Imagebuild/Cache, lokale Quellen, URLs, Pfadgrenzen, Dateibesitz, Netzwerkbedarf bei Downloads und Testgrenzen. Die Zielprojektanleitung behält den bestehenden Update-Skill. Beispiel-Tags bleiben ausdrücklich Platzhalter.

## Risks / Trade-offs

- [Docker-Build benötigt Netzwerk und Zeit] → Buildcache verwenden, Dependencies nur beim Imagebau installieren, Fehler sichtbar weitergeben.
- [Lokaler Quellpfad ist auf anderem Rechner nicht verfügbar] → Dauerhafte Git-URL über SOURCE empfehlen; lokale Quelle muss für spätere Updates erhalten bleiben.
- [Bindmounts oder UID/GID passen nicht] → Linux mit lokalem Daemon als geprüfte Basis; reale Dateibesitz- und Leerzeichenpfadtests.
- [Readonly-Checkout beeinflusst Tests] → Schreiborte nach /tmp lenken und bestehende Suite ausführen; keine Schutzlockerung zum Erzwingen grüner Checks.
- [Image und Compose-Service haben ähnlichen Namen] → Getrennten Image-Tag und klare Targetmatrix dokumentieren.

## Migration Plan

Image und Starter ergänzen, Root-Targets umstellen, Containerintegration und vorhandene Suite prüfen, anschließend Doku aktualisieren. Vorhandene lokale .venv bleibt unangetastet, wird vom neuen Standardablauf aber nicht genutzt. Es werden keine Releases veröffentlicht und keine Zielrepos migriert. Rollback erfolgt durch Rücknahme der Root-Toolchainänderung; erzeugte Projekte und deren Metadaten bleiben kompatibel.
