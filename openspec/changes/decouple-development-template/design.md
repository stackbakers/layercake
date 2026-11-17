# Design

## Context

Siehe `proposal.md` für Motivation und Umfang. Das Design ist erforderlich, weil die Änderung mehrere Repositories, Laufzeitrechte, persistente Daten und bestehende Updateverträge betrifft.

Beobachteter Ausgangsstand:

- `/workspace` ist selbst ein Git-Repository und die autoritative OpenSpec-Planungswurzel. Die Implementierungsbasis 6777bbac7da3c2886b70183b2b66879ab0ff361d ist sauber; die zuvor fremde Änderung an `docker-compose.yml` und `TODO` sind darin bereits committet. `/devenv/aitools/bin/aitools` hat fremde gestagte/ungestagte Änderungen und bleibt unverändert.
- `template/` ist die auslieferbare Copier-Vorlage; Root-Adapter delegieren dorthin. `infra/project_config.py` liest Service und Compose-Dateiliste aus `.devcontainer/devcontainer.json`.
- `template/infra/Dockerfile` erwartet `devenv/core:latest`, installiert alle Agenten gemeinsam und übernimmt globale Codex-Defaults. Compose fordert SSH-/X11-/Docker-Socket-Mounts und einen privilegiert initialisierten Socket-Proxy. `make up` verwendet einen speziellen Engine-/AppArmor-/Seccomp-Start statt eines allgemeinen Compose-Starts.
- `/devenv/core` enthält Debian-Werkzeuge und den getrennten Dotfiles-Build. Letzterer lädt persönliche Repositories über SSH und kopiert deren Inhalt ins Image-Home. Ein vorhandenes Home-Volume erhält deshalb bei einem Rebuild keine aktualisierten Dotfiles.
- `/devenv/aitools` installiert Werkzeuge in einem Alpine-Image. Der bisherige Starter bindet pauschal das Host-Home ein; Projektmount, Arbeitsverzeichnis und vollständige Projekttoolchain sind nicht gemeinsam definiert.
- `delegate-change` besitzt bereits den Python-Connector, Telegram-Dokumentation und lokalen SQLite-Zustand. Das Template installiert den Helfer bisher anwendungsspezifisch und lädt `.agent-delivery/telegram.env`; zusätzlich lädt Compose einen DSH-Key aus dem Host-Home.
- `provision-vm` erzeugt die VM-Compose-Konfiguration selbst. KVM/TUN und `NET_ADMIN` gehören in den erzeugten VM-Container; der Entwicklungscontainer benötigt Python und Host-Docker-Zugriff. Die Hostunterstützung ist Linux x86_64, kein allgemeines Versprechen für Docker Desktop oder ARM.
- Der Nutzer bestätigt `review-agent` als bereitgestellten Codex-Skill. Im Repository liegt keine eigene Implementierung dieses Skills. Gleichartige Claude-/andere Providerfähigkeiten sind bislang nicht nachgewiesen.

## Goals / Non-Goals

**Goals:**

- Vier unabhängig prüfbare Git-Repositories und einen ohne private Ausstattung nutzbaren Debian-Einstieg herstellen.
- Dasselbe minimale Laufzeitgrundgerüst mit Debian, Alpine und ausdrücklich konfigurierten eigenen Linux-Images verwenden.
- Bestehende VM-/Delegationsfunktionen als fertige Erweiterung erhalten, ohne Telegramwissen in die Template-Infrastruktur einzubauen.
- Projektdateien, importierte Komponenten und Template-Boilerplate mit getrenntem Dateieigentum aktualisieren.
- Werkzeuge und Dotfiles als versionierte Buildinputs zusammenführen; Anmeldungen und Laufdaten projektweise persistieren.

**Non-Goals:**

- Kein generischer Paketmanager, universeller Skill-Marktplatz, eigener Benutzer-CLI-Standard oder neues Secret-Backend.
- Keine statischen/Nix-Werkzeugpakete, vollständige Distributionsunabhängigkeit persönlicher Dotfiles oder zusätzliche VCS.
- Kein automatischer Wechsel bestehender Projekt-Distributionen, kein automatisches Freischalten privilegierter Fähigkeiten und kein Push/Registry-Upload.
- Keine Garantie identischer Binärartefakte aus beweglichen Paketarchiven. Reproduzierbarkeit bedeutet hier festgelegte, nachvollziehbare Inputs und ein geprüftes Ergebnis; strengere Snapshot-Paketquellen sind eine spätere Erweiterung.

## Decisions

### 1. Vier unabhängige Zielrepositories unter der bestehenden Planungswurzel

Die Namen sind konkrete Planungsdefaults; sie erfordern keine externen Repository-URLs:

| Ziel | Kanonischer Inhalt | Herkunft |
| --- | --- | --- |
| `/workspace/devenv-template` | Copier, Grundgerüst, Debian-/Alpine-/Custom-Ausgestaltung, allgemeine Integration, Release-/Updatewerkzeuge, `template-update` | `/workspace/template`, `tools`, passende Root-Adapter und Tests |
| `/workspace/devenv-tools` | Docker-Buildrezepte, Versionsangaben und Smokes für allgemeine Werkzeuge, Coding-Agenten und OpenSpec | `/devenv/aitools` und Werkzeugteile aus `template/infra/Dockerfile` |
| `/workspace/devenv-personal` | Persönliche Debian-Erweiterung, Terminalwerkzeuge, Dotfiles-Build und Aktualisierungsanleitung | `/devenv/core`; persönliche DSH-/Git-Ergänzungen verwenden die Werkzeugrezepte |
| `/workspace/agent-skills` | `commit`, `delegate-change`, `provision-vm`, Provideradapter, Connectoren, Konfigurationsvorlagen, Integrationsfragmente und deren Tests | `template/.agents`, `template/.claude` ohne `template-update` |

Jedes Ziel hat ein eigenes `.git`, eigene Prüfungen, Dokumentation und unabhängige lokale Versionsabschlüsse. Keine Worktrees mit gemeinsamem Git-Verzeichnis, keine ungeprüften Gitlinks im alten Root und keine automatische Remote-Konfiguration. Die vorhandene Wurzel bleibt zunächst als Migrationsquelle und Planungsort bestehen; sie ist nicht eines der vier neuen Produktrepositories.

Extraktion erfolgt über eine explizite Dateizuordnung mit Quellencommit, soweit vorhanden, und Prüfsummen der tatsächlich übernommenen Dateien. Vorhandene Lizenzhinweise bleiben erhalten; eine nicht vorhandene Lizenz oder ein externer Veröffentlichungsort wird nicht erfunden. Quellhistorien werden nicht umgeschrieben. Neue Repositories beginnen mit nachvollziehbaren Extraktionsständen; die vollständige alte Historie bleibt in der Quelle. Vorhandene Zieldaten oder Symlinks werden nicht überschrieben. Wiederaufnahme ist nur bei eindeutig eigenem, protokolliertem Zwischenstand erlaubt.

Keine Kopie von `.env`, Tokens, Homes, lokalen Bindungen, Laufdaten, Caches oder fremden Arbeitsänderungen. Die vier Zielpfade werden im alten Checkout lokal aus der Erfassung ausgeschlossen, ohne dessen veröffentlichte Historie umzuschreiben. Der Implementierungsabschluss berichtet Commit und Tag pro Zielrepository sowie den Migrationsstand der Quelle.

Alternative: ein Monorepo wäre einfacher zu versionieren, erfüllt aber nicht das ausdrücklich gewünschte Ergebnis unabhängiger Repositories. Ein Repository je Skill würde die Releasepflege ohne aktuellen Nutzen vervielfachen.

### 2. Gemeinsames Grundgerüst, konkrete Ausgestaltungen

Ein Copier-Einstieg erzeugt `debian` (Default), `alpine` oder `custom`. Debian und Alpine sind konkrete, tatsächlich gebaute Vorlagenvarianten, keine ungetesteten Dokumentationsbeispiele. Gemeinsame Dateien werden nur einmal gepflegt; variantenspezifische Dockerfiles/Benutzereinrichtung und Paketinstallation bleiben getrennt.

Die Standardausstattung enthält Git, Codex, Claude und OpenSpec aus geprüften Werkzeugrezepten. Weitere Werkzeuge sind explizite Build-Erweiterungen. `custom` kann ein fertiges Image ohne Build oder ein eigenes Dockerfile nutzen; Shell, Benutzer/Home, Arbeitsverzeichnis und Dauerprozess sind ausdrücklich konfigurierte Eigenschaften. Nicht vorhandene Shell/tmux-Befehle werden verständlich gemeldet, nicht durch Paketinstallation beim Start repariert.

Image-agnostisch bezeichnet die gemeinsamen Steuerungsmechanismen für Linux-Container, nicht beliebige Windows-Container oder jede CPU-Architektur. Erste vollständige Live-Abnahme: lokaler Linux-x86_64-Docker-Host. Der normale Containerstart benötigt keine KVM-Geräte, X11, SSH-Agenten, private Images oder speziellen Host-AppArmor-Profile.

### 3. Compose ist die Laufzeitquelle; Make ist der Terminal-Einstieg

Generierte Projekte besitzen `compose.yaml`, optional `Dockerfile`/`project/` und `project.mk`. `infra/` enthält austauschbare Template-Infrastruktur. Ein kleiner stabiler Make-Einstieg bindet allgemeine Ziele und Projektziele ein. Die Compose-Dateiliste wird über den standardisierten Compose-Aufruf beziehungsweise `COMPOSE_FILE` festgelegt; VS-Code-Dateien dürfen nicht zur Auflösung benötigt werden.

`make init`, `build`, `up`, `shell`, `tmux`, `stop`, `recreate`, `down` und `config` erhalten dokumentierte Bedeutungen. Der Standardpfad ist Docker Compose; anspruchsvollere Prüf-/Kompatibilitätslogik bleibt in vorhandenen, gezielt angepassten Helfern. Die Hostvoraussetzungen werden explizit dokumentiert; vorhandene Python-Helfer sind erlaubt, ohne Python im Custom-Zielimage vorauszusetzen. Generierung/Release behalten die bestehende containerisierte Toolchain.

Workspace-Default ist Projektroot nach `/workspace`. Befehle laufen dort beziehungsweise in explizit zugeordneten Unterverzeichnissen. Argumente bleiben Argumente, keine Auswertung zusammengesetzter Shellstrings. Exec-Status und Standardstreams bleiben erhalten; TTY wird für interaktive Aufrufe verwendet, für Pipelines deaktiviert. Externe Worktree-Metadaten müssen ausdrücklich mit eingebunden oder vor Ausführung als fehlend gemeldet werden.

Standardvarianten richten einen Nicht-root-Benutzer mit passenden UID/GID ein. Custom-Images definieren ihren Benutzervertrag selbst; die Infrastruktur nimmt weder `sudo`, `apt`, `apk` noch `/home/vscode` im Zielimage an.

`up` prüft/baut veränderte Inputs. Ein bereits laufender Container wird bei nötigem Austausch nicht unbemerkt ersetzt; der Nutzer erhält den dokumentierten Stop-/Recreate-Schritt. `recreate` erhält Home und Workspace. Ein bloßes `docker start` ist kein Updateweg. Es gibt keinen globalen Automatismus, der alle Projekte oder laufende tmux-/Agentensitzungen austauscht.

### 4. Versionierte Buildquellen statt fremder Live-Checkouts

`devenv-tools` stellt distributionspassende Docker-Buildrezepte bereit; AI-Werkzeuge sind normale Werkzeuge mit ihren Laufzeiten. Keine Übernahme eines Alpine-`/usr/local` in Debian. Gemeinsame Installationsdaten werden dort gepflegt, nur distributionsabhängige Schritte unterscheiden sich.

Die Projektkonfiguration referenziert Quellen/Versionen. Ein erzeugter Lock-/Herkunftsnachweis hält aufgelöste Commits, ausgewählte Pfade, Prüfsummen und verwendete Image-Digests fest. Release-/Generierungswerkzeuge materialisieren freigegebene Quelldateien ohne fremde `.git`-Verzeichnisse unter einem verwalteten `.vendor/`-Bereich. Ein Zielprojekt lässt sich dadurch ohne benachbarte `/workspace`- oder `/devenv`-Checkouts bauen. Erforderliche Downloads von Images/Paketen sind dokumentiert; Offlinebetrieb wird nicht generell versprochen.

Lokale Quellen dienen der Entwicklung und werden ebenfalls auf einen konkreten Stand aufgelöst. Vor Veröffentlichung sind Quellenadressen bewusst auf dauerhafte erreichbare Orte umzustellen; keine fiktiven GitHub-URLs. Keine Registry-Veröffentlichung ist für die lokale Abnahme erforderlich. Die Buildfolge verwendet explizite Abhängigkeiten zwischen Werkzeug-, optionaler persönlicher und Projektstufe; reine Compose-Laufzeit-`depends_on` ersetzen diesen Buildvertrag nicht.

Bestehende Codex-Defaults und deren Override-Smokes ziehen zu den Werkzeugrezepten und behalten ihre Bedeutung bei Auswahl dieser Ausstattung. Das reine Custom-Grundgerüst installiert oder konfiguriert Codex nicht automatisch. Native Paket-/Binärverfügbarkeit auf Alpine wird vor einem Supportversprechen für die jeweilige Version geprüft; inkompatible Pakete führen zum fehlgeschlagenen Variantencheck, nicht zum stillen Weglassen eines Standardwerkzeugs.

### 5. Persönliche Ausstattung bleibt optional und getrennt

`devenv-personal` übernimmt die gelieferten Core-/Dotfiles-Buildrezepte, ohne die externen Dotfiles-Repositories ungefragt zu klonen oder deren Inhalte zu veröffentlichen. Diese Quellen und deren Zugangsbedarf werden dokumentiert. Ein Build ohne private Ausstattung bleibt für die öffentliche Debian-/Alpine-Vorlage vollständig möglich.

Werkzeuge und Konfiguration werden als gemeinsamer Stand gebaut. Dotfiles liegen im Image unter `/opt/personal-dotfiles`, nicht ausschließlich im von einem Volume verdeckten Home. Ein idempotenter, Eigentum prüfender Aktivierungsschritt erzeugt gezielte Includes/Links und meldet Konflikte mit vorhandenen Dateien. Schreibbarer Zustand bleibt im Projekt-Home; kein pauschaler Mount des Host-Homes.

Ein zentraler Updatevorgang aktualisiert die persönliche Buildquelle; Projekte übernehmen sie beim nächsten ausdrücklich ausgeführten Build/Recreate. Bewegliche Git-Branches in gecachten `RUN git clone`-Schritten gelten nicht als Updateerkennung: Commitreferenzen und kopierte Inhalte sind Buildinputs. Nix/statische Builds und eine Alpine-Portierung sämtlicher persönlicher Dotfiles sind nicht erforderlich.

### 6. Der Skill besitzt auch Connector, Konfiguration und Integration

Ein Paket in `agent-skills` enthält `SKILL.md`, Skripte, Referenzen, Provideradapter sowie bei Bedarf `integration/` mit Compose-Fragmenten, Build-Ergänzungen, Beispielen und Prüfungen. Telegram-Verhaltenscode, Variablennamen, Bindungsanleitung und Transportzustand gehören vollständig zu `delegate-change`. VM-Konfiguration und Hostprüfungen gehören zu `provision-vm`.

Das Template liefert nur allgemeine Anschlüsse: ausgewählte, revisionierte Pakete materialisieren; deren freigegebene Build-/Compose-Fragmente zusammenführen; gemeinsame Fähigkeiten wie Docker-Host-Zugriff bereitstellen. Skill-Auswahl ist eine bewusste Konfigurationsänderung, keine bloße Dateientdeckung, die automatisch Mounts oder Rechte erweitert. Die effektive Konfiguration ist prüfbar. Unbekannte/inkompatible Fragmente werden abgewiesen statt teilweise ausgeführt.

Beispiel `provision-vm`: Paket fordert die gemeinsame Docker-Host-Anbindung und Python an; Debian-/Alpine-Rezepte stellen diese bereit. Der Skill erzeugt weiterhin VM-spezifische Geräte-, Netzwerk-, Speicher- und Portkonfiguration. Die allgemeine Entwicklungsumgebung erhält dadurch nicht `/dev/kvm`, `/dev/net/tun` oder `NET_ADMIN`. Hostfähigkeit und konkrete VM-Freigabe bleiben separate Voraussetzungen.

Beispiel `delegate-change`: Paket liefert den Connector, lokale Konfiguration, Zustands-/Sperrpfade und Diagnose. Ein generischer Installationsschritt kann einen versionierten Einstieg in das Paket anbieten; es gibt keinen separat veraltenden Telegram-Helfer im Template-Dockerfile. Bestehende Bindungsübernahme, Inbox/Outbox, Claims und lokale Fortsetzung ohne funktionsfähige Bridge bleiben gemäß den vorhandenen Specs erhalten. Kein Empfänger wird automatisch beim allgemeinen Containerstart mit einer erfundenen Bindung gestartet.

Der mit Codex bereitgestellte `review-agent` ist eine Plattformvoraussetzung, kein zu extrahierender Quellbestand. Vor Delegation werden native Werkzeuge, Modelle und tatsächlich auflösbare Skills geprüft. Claude-/andere Adapter werden nur mit einem nachgewiesenen äquivalenten Ablauf angeboten; bei fehlender Funktion bleibt normales CLI-Arbeiten möglich, Delegation meldet die konkrete fehlende Voraussetzung. Die existierenden Codex-Delegationsregeln werden nicht still generalisiert.

Skills werden unter den vom ausgewählten Agenten unterstützten Projektpfaden bereitgestellt. Der bisherige Claude-Adapter zeigt die Notwendigkeit providerbezogener Einstiegspunkte; seine Pfade müssen nach der Extraktion geprüft werden. Eigenständige Projekte enthalten keine Links in das Quellrepository. Importierte Skilldateien sind über ihren Herkunftsnachweis verwaltet; eigene Projektskills dürfen nicht durch Namenskollisionen überschrieben werden.

Alternative: Connectorcode im Template zu pflegen würde Skillreleases und Templateupdates wieder fachlich koppeln. Eine universelle Abhängigkeitsengine ist für die zunächst ausdrücklich unterstützten Pakete nicht nötig.

### 7. Allgemeine secrets.env ohne dienstspezifisches Templatewissen

Das Template stellt eine geheimnisfreie `secrets.env.example` und eine optionale Compose-`env_file`-Anbindung von `secrets.env` ausschließlich für den Entwicklungsservice bereit. `make init` legt bei Bedarf eine leere lokale Datei mit Modus 0600 an, ohne eine vorhandene Datei zu ändern. Fehlende Datei ist zulässig; reine Entwicklung ohne Providercredentials funktioniert.

`.env` bleibt die lokale Compose-/Buildparameterdatei, `secrets.env` enthält ausschließlich Laufzeitwerte. Keine Verwendung als Docker-Buildargument, kein Shell-`source`, keine automatische Weitergabe an Wartungs-, Build- oder VM-Container. Compose-env-file-Syntax und Quoting werden dokumentiert; Tests verwenden ausschließlich künstliche Werte einschließlich Leerzeichen, Dollarzeichen und Quotes. Template-Defaults dürfen einen Wert nicht durch einen leeren gleichnamigen `environment`-Eintrag verdecken.

DSH erklärt seine benötigten Variablen in der Werkzeugdokumentation; `delegate-change` erklärt seine Telegram-Variablen im Skillpaket. Die generische Beispieldatei braucht kein Telegram-/DSH-Schema. Schlüsseländerungen benötigen eine bewusste Container-Neuerstellung, aber keinen Imagebau. `make config` prüft ohne Secretwerte auszugeben; vollständige Compose-/Inspect-Ausgaben werden nicht in Berichte übernommen.

`secrets.env` wird durch Gitignore, Docker-Buildkontext-Ausschlüsse, Copier-Auslieferung und Releasearchivfilter ausgeschlossen. Nur die geheimnisfreie Beispieldatei ist versioniert. Ein Secret im Prozessenvironment bleibt über berechtigte Docker-Inspektion sichtbar; diese Lösung ist eine lokale dotenv-Anbindung und kein Secret-Vault.

### 8. Dateieigentum und getrennte Updateverträge

Im erzeugten Projekt gilt:

| Bereich | Eigentümer und Updateweg |
| --- | --- |
| `infra/`, stabiler Make-Einstieg, `template-update` | Template; kontrolliertes Copier-Update |
| `compose.yaml`, Projekt-Dockerfile, `project/`, `project.mk` | Projekt; initiale Vorbelegung, später keine automatische Überschreibung |
| `.vendor/`, importierte Skilldateien und Adapter | jeweilige Quelle; ausdrücklich ausgelöstes Update mit Revision/Hashvergleich |
| `compose.override.yaml`, `.env`, `secrets.env`, Homes/Laufdaten | lokal; weder Releaseinhalt noch Updateziel |

Copier-Erzeugung und -Update müssen diesen Vertrag ausdrücklich abbilden; Verzeichnisnamen allein schützen nichts. Neue Template-Schnittstellen verwenden Migrationen und kompatible Defaults statt Änderungen in projektbesessenen Dateien zu erzwingen. Veränderte importierte Dateien oder Eigentumskollisionen führen zum Abbruch ohne Überschreiben. Skillpakete lassen sich separat aktualisieren; inkompatible Schnittstellenversionen werden vor Änderungen abgewiesen.

`template-update` bleibt in `devenv-template`, wird mit dessen Version ausgeliefert und nicht über das allgemeine Skillrepository aktualisiert. Sein bestehender sauberer Git-/Branch-/Prüf-/Wiederaufnahmevertrag bleibt erhalten. Die Architekturänderung ist inkompatibel; alte Projekte wechseln nur über eine dokumentierte explizite Migration, niemals durch bloße Änderung von Copier-Metadaten oder automatischen Distributionswechsel.

### 9. Spezielle Sandbox als ausdrücklicher Kompatibilitätsmodus

Der bisherige Engine-/AppArmor-/Seccomp-Pfad bleibt im Template als Linux-spezifischer Modus verfügbar, mit seinen Profilen, Prüfschritten und separater Hosteinrichtung. Er ist keine Voraussetzung für das allgemeine Grundgerüst und wird nicht fälschlich als Abhängigkeit der heutigen nativen Delegation behandelt. Wird dieser Modus gewählt, gelten weiterhin Fail-closed-Prüfung und bewusster Austausch; kein automatischer Fallback auf Docker-Defaults.

## Risks / Trade-offs

- **Mehrere lokale Repositories unter einem bestehenden Git-Root** → eigene Gitroots nachweisen, Zielpfade schützen, Root nicht rekursiv stagen, Quellen erhalten und Herkunft protokollieren.
- **Versionsdrift zwischen Skill, Werkzeug und Template** → aufgelöste Revisionen, Integrationschecks und bewusste Erweiterungsupdates; keine unkontrollierte Aktualisierung bei jedem Start.
- **Alpine-/musl-Inkompatibilität eines Standardwerkzeugs** → konkrete Versionen nativ bauen/prüfen; keine Debian-Binaries kopieren, keine Erfolgsmeldung bei fehlendem Tool. Der Variantenabschluss bleibt bei einem offenen Befund blockiert.
- **Umzug verdeckt bisherigen Sicherheitsmodus** → explizite Migrationsauswahl; bestehenden Engine-Modus weder still entfernen noch als allgemeinen Containerstandard erzwingen.
- **Persistentes Home verdeckt neue Konfiguration oder enthält Host-spezifische Dateien** → Imagekonfiguration außerhalb des Homes, Konfliktprüfung und keine automatische Home-Migration.
- **Skillpakete ändern Laufzeitrechte** → Auswahl und effektive Konfiguration sichtbar; konkrete privilegierte Hostaktionen nur nach passender Freigabe.
- **Native Review-/Queue-Funktionen fehlen in einer Agentenumgebung** → echte Funktionsprüfung und explizite Unterstützungsmatrix; ein installierter CLI-Name ist kein Funktionsnachweis.
- **Secretwerte gelangen in Archive, Builds oder Diagnoseausgaben** → Ausschlüsse auf jeder Grenze und Negativtests mit künstlichen Markern.
- **Private Dotfilequellen oder ungeklärte Lizenz** → Quellen ohne Zugriffszwang dokumentieren, private Inhalte nicht extrahieren; Veröffentlichung separat klären.

## Migration Plan

1. Quellenzustand und Zielkollisionen prüfen; explizite Extraktionszuordnung mit Prüfsummen erstellen. Die bereits committierten `docker-compose.yml`-/`TODO`-Inhalte und fremde `/devenv/aitools/bin/aitools`-Änderungen bleiben unangetastet. Keine vorhandene laufende Umgebung ersetzen.
2. Vier neue lokale Gitroots aus freigegebenen Quellen initialisieren. Relevante Tests und Dokumentation ihren Eigentümern zuordnen; Root-Adapter durch lokale, eigenständig lauffähige Einstiege ersetzen. Herkunft und Lizenzen erhalten.
3. Werkzeugrezepte und Skillpakete lokal prüfen und versionieren; das Template auf diese konkreten lokalen Revisionen beziehen. Die laufende Planung bleibt bis Abschluss unter `/workspace/openspec/changes/decouple-development-template`; keine zweite divergierende Aufgabenliste anlegen.
4. Grundgerüst und Debian-/Alpine-Ausgestaltungen erzeugen, außerhalb aller Quellrepositories bauen und prüfen. Eigene Imageauswahl sowie Start ohne VS Code, private Quellen, SSH-Agent, X11 und Secrets nachweisen.
5. Generische Secretanbindung und Skillintegrationen prüfen. Alte Secretdateien werden nur nach bewusster Auswahl in die neue Datei übernommen; bei doppelten Schlüsseln keine stille Vorrangentscheidung. Alte Dateien/Bindungen bleiben erhalten; keine automatische Neuautorisierung oder Zustandsübernahme auf einen anderen Projektpfad.
6. Persönliche Erweiterung mit künstlichen öffentlichen Test-Dotfiles prüfen. Reale private Dotfiles benötigen eigenen Zugriff; das öffentliche Template ist davon unabhängig.
7. Updatefixtures über zwei Template-/Erweiterungsstände prüfen. Bestehende Projekte bleiben bis zu einer ausdrücklichen Migration auf ihrem alten Stand. Rückkehr erfolgt durch vorherige Checkout-/Imageversion und erhaltene Volumes, nicht durch Löschen neuer oder alter Daten.
8. Vor Abschluss jedes Repository unabhängig prüfen und eigene Änderungen committen/taggen. Einen übergreifenden Abschlussnachweis mit Quellzuordnung, Zielcommits/-tags, kompatiblen Revisionen und tatsächlich durchgeführten/fehlenden Abnahmen erstellen. Push und Veröffentlichung bleiben ausgeschlossen.

## Verification Strategy

| Ebene | Nachweis |
| --- | --- |
| Repositorygrenzen | Vier unabhängige Gitroots; keine Secret-/Zustandskopien; keine absoluten Laufzeitlinks zu `/devenv` oder zum alten Checkout; Quellen unverändert |
| Erzeugung | Debian, Alpine, Custom; gleiche Inputs erzeugen gleichen Dateibaum; ungültige Auswahl scheitert vor Ausgabeänderungen |
| Basislaufzeit | Beide Varianten bauen/starten, Nicht-root-Datei im Workspace, Unterverzeichnis, Argumente/Exitcode, interaktiv und Pipe, Stop/Start/Recreate mit erhaltenem Home |
| Werkzeugpakete | Festgelegte Versionen, Hilfe/Start ohne Provideraufruf, Agenten im tatsächlichen Projektworkspace; vorhandene Codex-Default-Smokes übernehmen |
| Secrets | Fehlende Datei, sichere Initialisierung, vorhandene Datei erhalten, künstliche Sonderzeichenwerte, keine Build-/Archiv-/Diagnoselecks, bewusste Neukonfiguration |
| Skillpakete | Vollständige Ressourcen und Adapterpfade, Eigentumskollision, Versionsprüfung; `template-update` nur im Template |
| VM | Dry-run/Fixtures beider Varianten; reale Host-/Geräte-/Konsole-Abnahme ausschließlich auf geeignetem autorisiertem Host, keine Volume-Löschung |
| Delegation/Telegram | Native Skill-/Review-Auflösung im Zielclient; lokale Queue-/Bindungs-/Claim-Tests; echte Zustellung nur mit autorisiertem Testchat, keine bestehenden Empfänger stören |
| Updates | Zwei Template-/Skillstände; Projektanpassungen, Secrets und eigene Skills erhalten; fehlerhafte/unterbrochene Updates wiederaufnehmbar |
| Kompatibilität | Ausgewählter Engine-/Sandbox-Modus behält vorhandene Sicherheitschecks; Standardbetrieb benötigt ihn nicht |

Lokale Tests ersetzen keine Live-Abnahme. Fehlende notwendige Abnahmen werden als Blocker des jeweiligen Integrationsabschlusses ausgewiesen; keine vorbehaltlose Veröffentlichungsempfehlung aufgrund von Fixturetests.
