# Tasks

Implementierung gemäß `design.md`; Quellen und vorhandene Nutzeränderungen bleiben erhalten. Auf Nutzerauftrag vom 2026-11-17 erfolgen sämtliche Operator-/manuellen Abnahmen gebündelt nach vollständiger Implementierung und automatischen Prüfungen (Abschnitt 9). Automatisierte Image-Builds, Smokes und Fixturetests sind vorher zulässig. Keine Anforderung entfällt; noch fehlende Operatornachweise bleiben offen.

Evidenz wird im `implementation-evidence.md` dieses Changes nachgeführt.

## 1. Sichere lokale Repository-Aufteilung

- [x] 1.1 Quellenstände von `/workspace`, `/devenv/core` und `/devenv/aitools` sowie die vier Zielpfade prüfen und eine explizite Extraktionszuordnung mit Revisionen/Prüfsummen erstellen; Abschluss durch ein Manifest, das fremde Änderungen, Secrets, Laufdaten und Zielkollisionen ausnimmt.
- [x] 1.2 `/workspace/devenv-template`, `/workspace/devenv-tools`, `/workspace/devenv-personal` und `/workspace/agent-skills` mit jeweils eigenem Git-Verzeichnis initialisieren und freigegebene Quellen samt Lizenzhinweisen übernehmen; vier getrennte `git rev-parse --show-toplevel`-/Gitdir-Nachweise sowie einen Vergleich der unveränderten Quellen liefern.
- [x] 1.3 Tests, Dokumentation und Einstiegspunkte nach der Zuordnung aufteilen, Root-Adapter von der alten Quelle lösen und Zielpfade aus der lokalen Erfassung des alten Gitroots ausschließen; Prüfung auf verbleibende absolute Quellverweise, versehentliche Gitlinks und kopierte lokale Daten dokumentieren.
- [x] 1.4 Pro Ziel eine README mit Aufgabe, Build-/Prüfeinstieg und Quellenherkunft anlegen; die dokumentierten lokalen Einstiege außerhalb des alten Root-Kontexts ausführen und echte noch nicht erfüllte Voraussetzungen benennen.

## 2. Versionierte Werkzeugrezepte in devenv-tools

- [x] 2.1 Installation aus `/devenv/aitools/Dockerfile` und den Werkzeugteilen des bisherigen Template-Dockerfiles in Debian-/Alpine-kompatible Docker-Buildrezepte überführen; festgelegte Image-/Werkzeugversionen und benötigte Laufzeiten dokumentieren und beide Rezeptkonfigurationen prüfen.
- [x] 2.2 Git, Codex, Claude und OpenSpec als Standardausstattung sowie weitere vorhandene Werkzeuge als explizite Ergänzungen bereitstellen; Start-/Versions-/Hilfe-Smokes auf beiden Varianten ohne Provideraufruf ausführen und inkompatible native Komponenten als Fehler behandeln.
- [x] 2.3 Bestehende Codex-Konfiguration und relevante Tests aus `infra/agent-tools/smoke.py`/`test_codex_defaults.py` übernehmen; Defaults, persönliche Overrides und bestehende Homes mit den übernommenen Smokes nachweisen.
- [x] 2.4 Buildquellen, Grenzen der Reproduzierbarkeit, Erweiterungsbeispiele und DSH-Laufzeitvariablen in diesem Repository dokumentieren; einen lokalen, nach Tests committeten Quellenstand ohne Registry-Veröffentlichung als konsumierbare Referenz nachweisen.

## 3. Allgemeines Grundgerüst und konkrete Varianten

- [x] 3.1 Copier um `debian`, `alpine` und `custom` sowie die Auswahl versionierter Erweiterungen ergänzen; Generierungstests für Default, alle Varianten und ungültige Eingaben einschließlich Erhalt bestehender Ausgaben hinzufügen.
- [x] 3.2 Compose als versionierte Laufzeitquelle und Make als Terminal-Einstieg einrichten; die Abhängigkeit von `.devcontainer/devcontainer.json` in `project_config.py`/Starthelfern entfernen und mit Tests bei vollständig fehlendem `.devcontainer`-Verzeichnis nachweisen.
- [x] 3.3 Gemeinsame Infrastruktur und variantenspezifische Dockerfiles/Benutzereinrichtung trennen; Debian und Alpine ohne privates Core-Image, SSH-Agent, X11 oder besondere AppArmor-Einrichtung bauen und die Nicht-root-UID/GID-Zuordnung prüfen.
- [x] 3.4 Custom-Image-Nutzung mit und ohne eigenen Build sowie expliziten Shell-/Benutzer-/Startangaben implementieren; Tests ohne angenommene Ziel-Paketverwaltung oder Ziel-Python und mit verständlicher Meldung bei fehlender Shell/tmux ausführen.
- [x] 3.5 Workspace-/Exec-Vertrag und Home-Persistenz umsetzen; Tests für Unterverzeichnisse, Leerzeichen/Metazeichen als Argumente, Exitstatus, TTY/Pipe, getrennte Anmeldestände und externe Worktree-Metadaten hinzufügen.
- [x] 3.6 Build/Up/Stop/Recreate-Verhalten auf bewussten Austausch und Volumenerhalt ausrichten; laufende Sitzung bei neuem Image, Stop/Start und Neuerstellung mit künstlichen Home-Markern prüfen und die Terminalabläufe dokumentieren.
- [x] 3.7 Bisherigen Engine-/Sandbox-Pfad als explizite Kompatibilitätsintegration erhalten; vorhandene Policy-/Start-/Wiederaufnahmetests anpassen und nachweisen, dass der allgemeine Pfad ihn nicht voraussetzt und der gewählte Modus nicht auf Docker-Defaults zurückfällt.

## 4. Versionierte Komponenten und Dateieigentum

- [x] 4.1 Werkzeug-/Erweiterungsquellen aus festen lokalen oder erreichbaren externen Revisionen in einen verwalteten Projektbereich materialisieren; Herkunftsnachweise und Filter implementieren und mit fehlender Revision, Symlink-Ausbruch, unerlaubten Dateien und Projekt außerhalb der Quellen prüfen.
- [x] 4.2 Explizite Buildabhängigkeiten zwischen Werkzeug-, optionaler persönlicher und Projektstufe herstellen; einen vollständigen lokalen Build ohne gepushte Images oder benachbarte Live-Checkouts nachweisen und Build-/Laufzeitabhängigkeiten dokumentieren.
- [x] 4.3 Projektbesessene Compose-/Dockerfile-/Projektziel-Dateien von `infra/` und importierten Dateien trennen; Copier-Updatefixtures ergänzen, die die initiale Vorbelegung und den anschließenden Schutz dieser Dateien nachweisen.
- [x] 4.4 Importierte Dateistände über Revision/Hash und Eigentum nachhalten; Änderungen/Kollisionen vor Überschreiben ablehnen und mit eigenen Projektskills, veränderten Imports und inkompatibler Schnittstellenversion testen.

## 5. Generische Secret-Anbindung

- [x] 5.1 Optionale `secrets.env`, geheimnisfreie Beispieldatei und sichere Initialisierung implementieren; Tests für fehlende Datei, Modus 0600, wiederholtes Init und unveränderte vorhandene Werte ergänzen.
- [x] 5.2 Die Datei nur über Compose-env-file an den Entwicklungsservice anbinden und dienstspezifische DSH-/Telegram-Ladepfade aus dem generischen Template entfernen; künstliche Sonderzeichenwerte, fehlende leere Overrides und keine Weitergabe an Build-/Hilfs-/VM-Dienste prüfen.
- [x] 5.3 Ausschlüsse für Git, Buildkontexte, Generierung und Releasearchive sowie ausgabearme Konfigurationsvalidierung ergänzen; Negativtests mit künstlichen Secretmarkern ausführen und die allgemeine Syntax samt bewusster Aktivierung dokumentieren.
- [x] 5.4 Einen dokumentierten Migrationsweg für bisherige Secretdateien bereitstellen; Konfliktfixtures mit doppelten Schlüsseln und Erhalt der Quelldateien prüfen, ohne reale Secrets zu lesen oder zu migrieren.

## 6. Skillpakete mit eigener Integration

- [x] 6.1 `commit`, `delegate-change` und `provision-vm` samt Ressourcen und Tests in `agent-skills` vervollständigen; `template-update` ausschließlich in `devenv-template` belassen und Ressourcen-/Adapterpfade nach der Extraktion automatisiert prüfen.
- [x] 6.2 Connector, Telegram-Konfigurationsvorlagen, Variablendokumentation, Zustands-/Sperrregeln und Integrationsfragmente vollständig dem Delegationspaket zuordnen; Tests belegen dieselbe Revision für Skill und ausführbaren Helfer sowie das Fehlen einer separaten Telegram-Implementierung im Template.
- [x] 6.3 Allgemeine Paketanschlüsse für ausgewählte Build-/Compose-Fragmente und eine wiederverwendbare Docker-Host-Anbindung im Template bereitstellen; ausgewählte und abgewählte Integrationen, unbekannte Fragmente, effektive Mounts und Benutzer-/Socketzugriff mit Fixtures prüfen.
- [x] 6.4 `provision-vm` an die generische Projektwurzel/Host-Anbindung anpassen und seine Konfiguration im Skill belassen; vorhandene VM-Tests übernehmen und Dry-runs beider Varianten prüfen, einschließlich Geräte/NET_ADMIN ausschließlich im VM-Service und unveränderter Speicherschutzregeln.
- [x] 6.5 Native Review-/Delegationsvoraussetzungen zur Laufzeit prüfen: Codex verwendet seinen bereitgestellten `review-agent`; Claude/andere Adapter nur bei belegtem äquivalentem Funktionsumfang anbieten. Erfolgs-/Fehlpfade testen und eine evidenzbasierte Unterstützungsmatrix dokumentieren, ohne einen Ersatzskill zu erfinden.
- [x] 6.6 Vorhandene Telegram-Tests für Bindung, Übernahme, Claims, Queuefehler, Zustellung und lokale Fortsetzung an den neuen Paketort anpassen; alle lokalen Tests ausführen und nachweisen, dass Containerstart keinen Empfänger oder neue Bindung automatisch erzeugt.
- [x] 6.7 Paketweise Installations-/Updateanleitungen mit Laufzeitvoraussetzungen und kompatiblen Templateversionen erstellen; ein Projekt mit optionaler VM-/Delegationsintegration ohne manuelle Rekonstruktion der Fragmente generieren und dessen effektive Konfiguration prüfen.

## 7. Persönliche Erweiterung ohne Pflichtabhängigkeit

- [x] 7.1 Die Core-/Dotfiles-Rezepte nach `devenv-personal` überführen, generische Werkzeugteile wiederverwenden und private Quellen nur als dokumentierte Eingaben behandeln; einen öffentlichen Fixture-Build ohne persönliche Zugänge ausführen.
- [x] 7.2 Verwaltete Dotfiles außerhalb des persistenten Homes und einen idempotenten Aktivierungsschritt implementieren; vorhandenes Home, neue Konfiguration, fremde Konfliktdateien und getrennte Laufdaten mit Fixtures prüfen.
- [x] 7.3 Zentrale Quellenaktualisierung über konkrete Revisionen und deren bewusste Übernahme bei Projekt-Build/Recreate dokumentieren; zwei persönliche Stände gegen dasselbe persistente Test-Home prüfen und ausbleibende Änderung anderer laufender Projekte nachweisen.

## 8. Template- und Erweiterungsupdates

- [x] 8.1 `template-update` und dessen Prüfer auf neue Dateieigentums-/Herkunftsregeln abstimmen; bestehende Branch-, Konflikt-, Wiederaufnahme- und Autorisierungsprüfungen erhalten und im Template-Repository ausführen.
- [x] 8.2 Getrennte ausdrücklich ausgelöste Komponentenupdates implementieren; Tests für neue Skillrevision, inkompatible Integration, lokale Importänderung und unveränderten `template-update`-Skill ergänzen.
- [x] 8.3 Zwei Templatezustände und einen unabhängigen Skillwechsel als Updatefixture aufbauen; eigene Projektdateien, eigene Skills, künstliche Secrets, Herkunftsnachweise und Unterbrechungswiederaufnahme verifizieren.
- [x] 8.4 Altprojektmigration einschließlich Sicherheitsmodus, Basisimage, Home-Zuordnung und Secretquellen dokumentieren; mit einer Kopie einer belegten Altbasis prüfen, dass kein automatischer Distributionswechsel, Containerneustart oder Datenverlust entsteht.

## 9. Übergreifende Abnahme der getrennten Repositories

- [x] 9.1 Aus den lokalen Quellen außerhalb aller vier Repositories Debian-, Alpine- und Custom-Projekte erzeugen; Build/Start/Workspace/Exec/Stop/Recreate der Standardvarianten und den eigenen Imagevertrag live prüfen und die verwendeten Revisionen protokollieren.
- [ ] 9.2 Die VM-Integration nach konkreter Freigabe auf geeignetem Host durch realen Start, Status, Konsolenzugriff und Stop mit erhaltenem Speicher prüfen; fehlende Hostfähigkeit oder Freigabe ausdrücklich als offene Live-Abnahme dokumentieren, nicht als bestanden markieren.
- [ ] 9.3 Delegation im tatsächlichen unterstützten Agentenclient sowie Telegram mit autorisiertem Testchat prüfen; native Review-Auflösung und echte Nachricht/Antwort nachweisen, vorhandene Empfänger/Bindungen nicht stören und fehlende externe Voraussetzungen als offen behandeln.
- [ ] 9.4 Den ausdrücklich ausgewählten bisherigen Sandbox-Modus auf geeignetem autorisiertem Host gegen die vorhandenen Laufzeitsmokes prüfen; grundlegende Debian-/Alpine-Erfolge nicht als Ersatz dieses Nachweises verwenden.
- [x] 9.5 Release-/Erzeugungsartefakte aller Varianten auf Quellenunabhängigkeit, Eigentumsgrenzen und Ausschlüsse prüfen; die dokumentierten Standard- und Erweiterungswege anhand der erzeugten Projekte nachvollziehen.

## 10. Lokaler Abschluss

- [x] 10.1 Finale Diffs und Status aller Zielrepositories sowie der Quellen auf unbeabsichtigte Änderungen prüfen; den Erhalt fremder Quelländerungen und das Fehlen von Secrets, Laufdaten und rekursiv gestagten Repositories belegen.
- [ ] 10.2 Nach allen erforderlichen Prüfungen eigene Änderungen pro Ziel gezielt stagen und mit dem `commit`-Skill abschließen; Commit-IDs und bei Delegation das abgeschlossene unabhängige Review des unveränderten Stands berichten.
- [ ] 10.3 Pro Ziel genau einen passenden annotierten Abschlusstag gemäß vorhandener stabiler Basis setzen beziehungsweise einen passenden vorhandenen Tag wiederverwenden; vorab Kollision und anschließend Tagtyp/Zielcommit prüfen und in einem gemeinsamen Abschlussnachweis mit kompatiblen Revisionen festhalten.
- [ ] 10.4 Ergebnis und verbleibende Einschränkungen der lokalen Repository-Aufteilung berichten; nachweisen, dass weder Push noch Registry-Veröffentlichung noch eine ungefragte Migration laufender Nutzerumgebungen erfolgt ist.

## Workflow follow-up

- Nach vollständiger Implementierung die OpenSpec-Verifikation und bei ausdrücklichem Auftrag das Archivieren durchführen; die Planungsquelle bleibt bis dahin dieser Change.
- GitHub-Repositories, endgültige Lizenzwahl soweit ungeklärt und Imageveröffentlichung separat beauftragen; lokale Quelladressen erst dann bewusst durch dauerhafte Veröffentlichungsadressen ersetzen.
