# Implementierungsevidenz

Stand 2026-11-17. Die Abschnitte dokumentieren den zeitlichen Verlauf;
der abschließende Status steht unter „Unabhängiges Review 3 und lokaler Abschluss“.
Quellenbasis `/workspace` 6777bbac7da3c2886b70183b2b66879ab0ff361d,
`/devenv/core` b8051ec9c78401abfe0159f720f104b66f844e5e,
`/devenv/aitools` ec19bb8f5e3316ebdf1e8bd64eed4690eff7be75.
Die fremden gestagten/ungestagten Änderungen `MM bin/aitools` bleiben unangetastet;
extrahiert wurde ausschließlich der committierte Referenzstand.

- 1.1: Vier PROVENANCE.json enthalten die explizite Quellpfad-/Commit-/SHA256-Zuordnung.
  Auswahl erfolgte aus Git-Objekten, nicht aus Homes, Secrets, Laufdaten oder Caches.
  Alle vier Zielpfade wurden vor Erstellung auf Existenz/Symlink geprüft.
- 1.2: Vier eigene `.git`-Verzeichnisse mit `git init` erstellt, keine Worktrees/Gitlinks.
  Quellinhalte wurden nur gelesen. Die Quellobjekt-Hashes im Manifest erlauben Vergleich.
- 2.3: `make -C devenv-tools check`: sechs Codex-Konfigurations-/Override-/Timeouttests
  erfolgreich; Image-Smokes prüfen zusätzlich system/user-Layer und bestehende Homes.
  Debian Trixie und Alpine: Codex 0.169.0, Claude 2.1.326, OpenSpec 2.0.0.
- 7.2: `make -C devenv-personal check`: zwei Tests erfolgreich: zwei Image-Konfigurationsstände,
  bestehendes Home/Loginmarker, anderes unverändertes Projekt, idempotente Links,
  Fremddateikonflikt und Pfadausbruch vor Teiländerung.

Noch kein Abschlusstag; unabhängiges Review und gebündelte Operatorabnahmen folgen.

## Weitere automatische Nachweise

- 2.1, 2.2, 2.4: Debian Trixie und Alpine 3.22 bauen mit gepinnten Node- und
  Docker-Image-Digests; Codex 0.169.0, Claude 2.1.326, OpenSpec 2.0.0, Git und
  sämtliche System-/Override-/bestehende-Home-Smokes sind erfolgreich.
  Lokaler konsumierbarer tools-Commit 5bf584af238d5131d1589a5c7a5757d1773f57bc,
  anschließende reine Dokumentationskorrektur b016159d1dc0d21fc7fb9e7d85f18e6db2c542c4.
- 3.1, 3.2: Generierte Debian-/Alpine-/Custom-Projekte, ungültige Auswahl und
  unveränderte vorhandene Ausgabe; kein .devcontainer vorhanden/ausgewertet.
  `tests.test_variants` und `tests.test_runtime` prüfen diese Verträge.
- 3.7: Vorhandene Engine-/AppArmor-/Seccomp-/Start-/Wiederaufnahmetests laufen
  am neuen expliziten Kompatibilitätspfad. Kein Standard-Compose-Fallback.
- 4.1, 4.3, 4.4: `tests.test_components` prüft Git-Revisionen, Dirty-Checkout,
  verbotene Dateien, Quell-/Zielsymlinks, lokale Importänderung, Namenskollision,
  inkompatible Schnittstelle, Fehlerrollback und hart beendeten Prozess mit
  anschließender Journalwiederaufnahme. `tests.test_variants` beweist geschützte
  Projektdateien sogar bei upstream gelöschter Datei. Dafür verwendet der
  Updateeinstieg explizite Copier-Excludes zusätzlich zu _skip_if_exists.
- 5.1, 5.4: Sichere optionale 0600-Initialisierung, unveränderte vorhandene Werte
  und konfliktfreie/abgewiesene explizite Migration ohne Quelllöschung/Wertausgabe.
- 6.1, 6.5, 6.6: agent-skills `make check`: 40 Tests erfolgreich; vollständige
  Ressourcen/Adapter, native Voraussetzungserfolge/-fehler und bestehende
  Telegram-/VM-Verhaltensprüfungen. template-update wird dort nicht verteilt.
  Pakete lokal versioniert: 176a699547cff7031f96c83603b820f198f5d87f.
  Normaler Containerstart erzeugt weder Empfänger noch private Bindungsdaten.
- 7.1: Öffentlicher persönlicher Fixture-Build erfolgreich, keine privaten
  Dotfiles geklont. Drei lokale Tests prüfen Aktivierung und feste vorbereitete
  Git-Dateien sowie Ausschlüsse. Quellenstand 27f6a0ead9b130bc3b13449e8edb6d259acecc52.
- 8.1, 8.2, 8.3: Vorhandene Branch-/Konflikt-/Wiederaufnahme-/Autorisierungschecks
  plus zwei Templatezustände und separater Skillwechsel erfolgreich. Eigene
  Projektdateien/Skills und künstliche Secrets bleiben unverändert.

Vollständiger lokaler Template-Lauf: 137 Tests erfolgreich, 4 explizite
Docker-Host-Toolchain-Livetests standardmäßig ausgeschaltet. Diese werden separat
real ausgeführt; ihre Ausschaltung gilt nicht als Live-Erfolg.

## Vollständige automatische Container- und Buildnachweise

- 1.3/1.4: Alle vier Ziele haben unabhängige Einstiege und README. Tests laufen
  aus ihren eigenen Gitroots; alter Root wird nicht als Laufzeitquelle benötigt.
  Entfernte Editor-/Pflichtsockettests sind durch gemeinsame Runtimefixtures
  ersetzt, Security-/Updateverträge übernommen. Provenienz nennt Ersetzungen
  und an tools delegierte Quellen ausdrücklich; keine toten Produktadapter.
- 3.3–3.6, 4.2, 5.2, 9.1: Tatsächlich generierte Projekte außerhalb aller vier
  Gitroots unter `/workspace/.local/decouple-acceptance/round2-{debian,alpine,personal}`
  gebaut und vollständig geprüft. Drei Buildketten mit expliziten BuildKit-
  Servicekontexten sind erfolgreich: tools→dev bzw. tools→personal→dev.
  Native UID1000, geteilter Workspace, Unterverzeichnis mit Leerzeichen,
  unveränderte Metazeichenargumente, Pipe, echtes PTY/TTY und Exitstatus37;
  Git/Codex/Claude/OpenSpec samt Codex-Konfigurationssmokes als Projektbenutzer.
  Runtime-Sonderzeichenwerte exakt erhalten, Build-/Hilfsdienste erhalten sie nicht.
  Build und Up ersetzen keine laufende Sitzung; geändertes Image verlangt
  Stop/Recreate. Home-/Loginmarker über Stop/Start/Recreate/Down erhalten.
  Separate `custom-image-only` und `custom-built` laufen ohne Ziel-Python oder
  tmux; fehlende Shell/tmux melden verständlich die Voraussetzung.
  Berichte liegen pro Fixture unter `.local/runtime-smoke-report.json`.
- 6.2–6.4/6.7: Gewählte commit/delegate-change/provision-vm vollständig aus
  agent-skills 176a699547cff7031f96c83603b820f198f5d87f materialisiert. Der generische
  Installer stellt den paketgleichen Connector-Einstieg bereit (`--help` ohne Netz).
  Docker CLI/Compose über expliziten Socket/GID-Anschluss als UID1000 erfolgreich.
  VM-Dry-run beider Varianten erzeugt Geräte/NET_ADMIN ausschließlich für qemu;
  kein Secretmarker im VM-Service und kein automatischer Telegramempfänger.
- 7.3: Zwei tatsächliche persönliche Imagezustände geprüft: ursprünglicher
  Commit 27f6a0ead9b130bc3b13449e8edb6d259acecc52 und synthetischer Fixturecommit
  e57e19d46fba83185f0e6d440fc76037102c3f85. Quellenupdate allein verändert keine
  laufende Umgebung; erst bewusster Build/Stop/Recreate aktiviert neue Dotfiles.
  Gleiches persistentes Home/Loginmarker bleibt erhalten, anderes gleichzeitig
  laufendes Projekt unverändert. `personal-update-report.json` enthält Zuordnung.
- Echte Toolchain-Hosttests: vier von vier bestanden (readonly SSH-Testagent/
  known_hosts, echte containerisierte Generierung/Release/Fehlerfälle, SIGTERM-
  Containerbereinigung, SSH-Client als Host-UID). Der dedizierte Checker wurde
  nach Sicherung seiner vollständigen Dockerlogs entfernt; eigene Testvolumes
  wurden gemäß Test-Cleanup bereinigt, vorhandene Nutzerressourcen nicht verändert.

Bei erster Runtimeprobe erbte Compose den Namen der umgebenden Entwicklungssitzung.
Ein zusätzlicher Testcontainer erhielt dadurch deren Home-Volumemount. Die Probe
brach vor Exec-/Home-Schreibzugriffen ab (Standardentrypoint startet nur sleep).
Ausschließlich dieser nachweislich eigene neue Container wurde ohne Volumenlöschung
entfernt; die bestehende Umgebung blieb aktiv. Der Controller verwendet jetzt den
expliziten Namen aus der Projekt-.env/.devenv.json. Regression prüft vererbte
Projektnamen/Profile/Plattform, HOME und ungültige Compose-Dateiauswahl. Anschließende
vollständige Runtimeproben liefen unter den eigenen Testprojektnamen erfolgreich.

Aktuelle Sicherheitsnachpflege: tools f0daf388116f591fbe8808566498c019bda123d9,
personal c997907ca56b2f3df477d8e3269f0303c3ed3331 liefern die .dockerignore-
Allowlist als Komponente mit; aktive Rezepte und Aktivierungsverhalten sind gleich.

## Geprüfter Rundenstand vor unabhängiger Review/Operatorabschluss

| Repository | geprüfter Rundencommit |
| --- | --- |
| devenv-template | 1d8c95a661551dbf7c464a3a57c99df193eabd84 |
| devenv-tools | f0daf388116f591fbe8808566498c019bda123d9 |
| devenv-personal | c997907ca56b2f3df477d8e3269f0303c3ed3331 |
| agent-skills | 176a699547cff7031f96c83603b820f198f5d87f |

- Abschließender vollständiger Template-Lauf: 143 Tests erfolgreich, 4 explizite
  Host-Livetests dabei ausgeschaltet und separat alle 4 real erfolgreich.
  Anschließend nur die isolierte Testpfadwahl eines Worktree-Tests korrigiert
  und diesen gezielt erfolgreich wiederholt; produktives Verhalten unverändert.
- Aktuelle neue Herkunftssnapshot-Projekte `final-{debian,alpine,personal}` mit
  tools f0daf38 / personal c997907 erneut real gebaut und alle Runtimeverträge
  erfolgreich wiederholt. `.local/build-images.json` hält tatsächlich benutzte
  lokale Image-IDs fest; Komponentenlock enthält zusätzlich die drei festen
  Docker-/Node-Baseimage-Digests.
- 5.3: Drei echte Dockerkontext-Negativtests erfolgreich: Projekt, materialisierte
  tools und materialisierte personal. Frisch angelegte künstliche Credentials
  sind bei COPY . nicht im Image; Testcanaries nach Vergleich bewusst entfernt.
  Git-/Copier-/Releaseausschlüsse durch reale Fixtures abgesichert.
- 8.4: Expliziter Legacy-Gitbasisguard gegen eine Kopie mit altem Core-Image,
  Engine-Sicherheitsmodus, Homezuordnung und künstlicher alter Secretquelle
  geprüft: sämtliche Inhalte/Quellen unverändert, keine neue Distribution,
  keine erfundenen Metadaten und kein Containerstart ausgelöst.
- 9.5: Debian-/Alpine-/Custom-Releasearchive mit Archiv-/Manifest-/Checksumprüfung
  und künstlichen versionierten Local-/Secretcanaries erfolgreich geprüft.
  Gewählte Komponenten sind vollständig materialisiert; Builds nutzen keine
  benachbarten Live-Checkouts. Kein Editor, SSH-Agent oder persönlicher Zugang
  für den allgemeinen Betrieb nötig.
- 10.1: Vier CLEAN Gitroots, jeweils eigenes .git, keine Worktrees, keine Remotes,
  keine kopierten Secret-/Auth-/Zustandsdateien oder Symlinks. Originalprodukte
  unter /workspace unverändert; core weiterhin CLEAN, aitools weiterhin exakt
  im gemeldeten Status `MM bin/aitools`; Quell-HEADs unverändert. Alter Root hat
  keine Gitlinks und erfasst neue Repositories nur über lokale info/exclude nicht.

Operatorprüfungen 9.2–9.4, unabhängiger Review und Abschlusstags sind weiterhin
bewusst offen. Kein Push, keine Registryveröffentlichung, keine Migration einer
bestehenden laufenden Nutzerumgebung. Die allgemeinen Testcontainer wurden ohne
Löschen ihrer persistenten Homevolumes gestoppt/down genommen.

## Unabhängiges Review 1 und gemeinsame Reparaturrunde

Das unabhängige Review identifizierte acht Befunde. Sie wurden gemeinsam
korrigiert; die abschließende Bestätigung erfolgt durch ein frisches Review.

1. Öffentlicher Sandboxstart legt seinen privaten Checkpointbereich an und hält
   den Lifecycle-Lock während der vollständigen Engine-Erstellung/Prüfung.
   Regression und reale Parallel-Lock-/frische Startprüfung erfolgreich.
2. Vorbestehende `.components.lock.json.tmp` (Datei oder Symlink) wird vor dem
   Schreiben als Kollision gemeldet und byte-/modusgleich erhalten.
3. Imports/Lock werden aus journalgebundener privater Stagingfläche atomar
   ersetzt. SIGKILL während nur teilweise geschriebenem Staginginhalt lässt
   den importierten Zielstand vollständig erhalten; Journal-Recovery und erneutes
   Update erfolgreich. Auch vollständiger Write vor Replace und Fehlerrollback
   geprüft. Keine fremden temporären Dateien werden gelöscht.
4. Eigentumssnapshot prüft reguläre Dateien, Symlinkblobs und Gitlinks nach
   Git-Dateityp. Unveränderte externe/dangling Symlinkziele werden nicht gelesen;
   unveränderte Module akzeptiert und geänderte Links/Modulcommits abgewiesen.
5. Container erhält den tatsächlich lokal gewählten Compose-Projektnamen.
   Reale Umbenennung in .env ergibt konsistente Container-/Skill-Namespacewerte.
6. Öffentliche shell/tmux-Aufrufe verwenden die bestehenden konfigurierbaren
   Terminalregeln; TERM/TZ/COLORTERM und Projekt-Overrides gezielt und real geprüft.
7. Containerisierter Einstieg prüft auch sämtliche COMPONENTS-Transportquellen,
   bevor er bei Bedarf Agent und gepinnte known_hosts readonly weitergibt.
   Reale lokale Templatequelle plus SSH-Skillquelle erfolgreich: dedizierter
   neuer Testagent/-schlüssel, eigener SSH-Gitserver ohne Hostport, exakter
   Importcommit 176a699547cff7031f96c83603b820f198f5d87f und Dateihashes bestätigt.
   Keine bestehende SSH-Identität verwendet; eigener Agent/Server entfernt.
8. Persönliche Quellvorbereitung erhält Git-Modus100755; vorbereiteter Helper
   wird im Regressiontest direkt erfolgreich ausgeführt.

Reparaturcommits: template ecb7d05c8cca6e6861791bbd4b484e3dbfba1c40;
personal 4f5fdd54d039e0140630d1a8266f845a72f38fba. Tools f0daf38 und Skills176a699
unverändert. 150 Tests erfolgreich (4 Hosttests separat zuvor real grün),
45 gezielte Regressionen sowie nach Erweiterung der SCP-Transporterkennung
23 Runnerchecks erfolgreich; personal3 Tests erfolgreich. Tatsächliche öffentliche
Shell/tmux-/Namespaceprobe und vollständiger Sandbox-Smoke erfolgreich.

### Gebündelte Operatorabnahmen

- 9.2 bestanden: eigener VM-Container decouple2-debian-vm-partition-acceptance,
  gepinntes qemux/qemu7.50-Image, 2 CPUs/1G RAM/8G sparse Disk, KVM/TUN und
  ausschließlich NET_ADMIN, Hostport127.0.0.1:18066. Alpine3.24.4 bis Gastkernel/
  serieller Konsole gebootet. Tatsächlicher Host-Loopbackzugriff: HTTP200,
  WebSocket101, RFB003.008 bis ServerInit1280×800. Anschließend gestoppt; eigenes
  persistentes Volume decouple2-debian-vm-partition-acceptance_storage samt
  künstlichem Marker anschließend read-only nachgewiesen. Kein Gast-OS installiert.
- 9.4 bestanden nach Reparatur: frischer isolierter Sandboxstart, aktives
  AppArmorprofil devenv-agent-delivery-v1 (enforce), realer Filesystem-Sandboxsmoke,
  zweiter Lifecycle bei gehaltenem Lock abgewiesen, Stop/Start erfolgreich,
  zuletzt Stop/Down ohne Volumenlöschung. Keine Hostprofiländerung und kein Fallback.
- 9.3 bleibt offen: native Delegation/Review wurde tatsächlich genutzt und
  Telegram-Statusmeldungen wurden zugestellt; eine echte autorisierte Testantwort
  über den Rückweg fehlt bislang. Keine erfundene Nachricht oder neue Bindung.

Produktrepositories nach Reparatur CLEAN, WRITEFREEZE für Review2. Keine Tags,
kein Push, keine Registryveröffentlichung. Bestehende Nutzerumgebungen unverändert.
Eigene gestoppte VM/Storage und getrennte Test-Homevolumes bleiben zur Prüfung
bewusst erhalten; alle eigenen SSH-/Konsolen-Prüfcontainer sind entfernt.

## Unabhängiges Review 2 und zweite gemeinsame Reparaturrunde

Das frische unabhängige Review des gesamten Changes bestätigte die acht
ursprünglichen Korrekturen und identifizierte zwei weitere Recovery-Befunde.
Die eng begrenzte gemeinsame Reparatur betrifft ausschließlich die
Komponententransaktion und ihre Regressiontests:

1. Das Journal wird vollständig in exklusiv selbst angelegter privater
   Stagingfläche geschrieben und synchronisiert. Ein exklusiver Hardlink
   publiziert erst das vollständige Journal, bevor Imports/Lock mutieren;
   fremde Zielpfade werden nicht ersetzt. Ein echter SIGKILL nach geschriebenem
   JSON-Präfix lässt Imports/Lock byte- und modusgleich erhalten. `recover` und
   nachfolgendes Update funktionieren. Nicht referenzierte private Stagingreste
   bleiben erhalten; fremde temporäre Daten werden nicht bereinigt.
2. Das Journal erfasst alte und vorgesehene Hash-/Moduspaare einschließlich
   vollständiger Berechtigungsbits sowie die Lockmodi. Recovery validiert alle
   aktuellen Paare vor der ersten Wiederherstellung. Echte SIGKILL-Fälle vor
   beziehungsweise nach dem ersten Importaustausch plus fremdem chmod0644→0600
   werden sowohl durch `recover` als auch den automatischen Recoveryeinstieg
   von `install` abgewiesen: keine Teilwiederherstellung, kein Journalverlust,
   fremder Modus erhalten. Nach bewusster Konfliktauflösung gelingt Recovery;
   der legitime Updatewechsel0644→0755 wird anschließend akzeptiert.

13 gezielte Komponententests erfolgreich, einschließlich der bisherigen
Partial-write-/Rollback-/Symlink-/Fremd-tmp-/Eigentumsprüfungen und einer neuen
Fremd-Stagingkollision. Shellsyntaxprüfung der vier bestehenden Einstiegsskripte
und `git diff --check` erfolgreich. Keine neue Livecontainer-/VM-/Sandboxprüfung:
Runtimeverhalten ist in dieser Runde unverändert; frühere Livenachweise bleiben
getrennt dokumentiert. System-python3 konnte mangels yaml nicht laden; alle
anschließenden Tests verwenden die vorhandene `/tmp/decouple-venv`.

9.3 bleibt mangels echter autorisierter Telegram-Testantwort offen; 10.2–10.4
bleiben bis unverändertem unabhängigem Review und gemeinsamem Abschluss offen.
Keine Tags, kein Push, keine Registryveröffentlichung und keine Migration.

Finaler einmaliger vollständiger Templatelauf nach letztem Produktcode:
`/tmp/decouple-venv/bin/python -m unittest discover -s tests -t . -v`,
153 Tests in90.043s, OK(skipped=4):149 bestanden,4 explizite Host-Livetests
übersprungen. Separater gezielter Lauf:13 Komponentenregressionen bestanden.
Produktcommit template `a90c5a98efcc49bb7540b446c995aef201c42731`.
Tools `f0daf388116f591fbe8808566498c019bda123d9`, personal
`4f5fdd54d039e0140630d1a8266f845a72f38fba` und skills
`176a699547cff7031f96c83603b820f198f5d87f` bleiben unverändert und CLEAN;
Template nach Commit ebenfalls CLEAN. Originalquellen weiterhin auf den oben
angegebenen HEADs, core CLEAN und aitools exakt `MM bin/aitools` erhalten.
WRITEFREEZE für frisches unabhängiges Review des unveränderten Produktstands.


## Unabhängiges Review 3 und lokaler Abschluss

Das dritte frische unabhängige Review mit GPT-6 Astra Medium prüfte den gesamten
Change am unveränderten finalen Produktstand und meldete „No findings“. Alle zehn
Befunde der beiden vorherigen Reviewrunden sind behoben. Die 13 gezielten
Komponentenregressionen und der vollständige finale Templatelauf (153 ausgeführt,
149 bestanden, vier explizite Host-Skips) sind oben dokumentiert; die vier
Hostprüfungen bestanden separat live. Die 89 ursprünglichen Quellhashes wurden
bestätigt. Unveränderte Produktprüfungen wurden für diesen Dokumentationsabschluss
nicht erneut ausgeführt.

- 9.3 bestanden: Die native Delegations-/Reviewauflösung wurde im tatsächlichen
  unterstützten Codex-Client genutzt. Nach den zugestellten Telegrammeldungen
  traf die echte Benutzerantwort „Test angekommen“ über die bestehende
  autorisierte Bindung ein. Die native Queue reaktivierte die aktive
  Supervisorunterhaltung. Der Supervisor las die Nachricht per Claim und
  bestätigte sie per Ack; der Zustand ist `handled`. Weder eine neue Bindung
  noch ein konkurrierender Empfänger war erforderlich. Private Chat-, Benutzer-,
  Bindungs-, Thread-, Claim- und Nachrichtenkennungen werden nicht dokumentiert.
- 10.2 bestanden: Die vier Zielrepositories wurden mit dem `commit`-Skill lokal
  abgeschlossen. Das unabhängige dritte Review gilt exakt den unveränderten
  unten aufgeführten Commits; alle vier Arbeitsbäume und Indizes sind CLEAN.
- 10.3 bestanden: Ohne vorherigen stabilen Basistag wurde je Ziel genau ein
  annotierter lokaler Tag `v0.1.0` angelegt. Unmittelbar vor dem Anlegen wurde
  jeweils die Namenskollision geprüft. Anschließend und beim Dokumentationsabschluss
  wurden Tagtyp `tag` sowie identischer Zielcommit und HEAD bestätigt. Es wurden
  keine Tags überschrieben, verschoben oder gelöscht.

| Repository | Abschlusscommit / Tagziel | annotierter Tag |
| --- | --- | --- |
| devenv-template | a90c5a98efcc49bb7540b446c995aef201c42731 | v0.1.0 |
| devenv-tools | f0daf388116f591fbe8808566498c019bda123d9 | v0.1.0 |
| devenv-personal | 4f5fdd54d039e0140630d1a8266f845a72f38fba | v0.1.0 |
| agent-skills | 176a699547cff7031f96c83603b820f198f5d87f | v0.1.0 |

Diese vier Revisionen bilden den gemeinsam abgenommenen kompatiblen lokalen
Quellenstand; generierte Projekte halten ihre konkret materialisierten Revisionen
im Komponentenlock fest. Frühere Fixturestände in dieser Evidenz bleiben als
historische Nachweise ausgewiesen, nicht als Ersatz für diese Abschlusszuordnung.

- 10.4 bestanden: Vier getrennte lokal nutzbare Repositories sind implementiert,
  geprüft, unabhängig reviewed und lokal versioniert. Die alten Quellen bleiben
  erhalten, einschließlich der fremden Änderung `MM bin/aitools`. Es gab keinen
  Push, keine Registryveröffentlichung und keine ungefragte Migration oder
  Umstellung laufender Nutzerumgebungen. Externe Repositoryadressen, endgültige
  Lizenzwahl soweit ungeklärt und Veröffentlichungen bleiben separate Aufträge.
  Der allgemeine Betrieb ist auf Linux x86_64 live geprüft; private persönliche
  Quellen wurden nicht geklont. Die VM wurde bis zur Konsole gebootet, ohne ein
  Gastbetriebssystem zu installieren; daraus wird keine installierte VM behauptet.

Die eigene Test-VM ist gestoppt; ihr persistenter Speicher bleibt erhalten.
Zwölf getrennte Test-Homevolumes sowie lokale Fixtures und Images bleiben zur
Nachprüfung bewusst erhalten. Es erfolgt keine ungefragte Ressourcenlöschung.
Dieser Root-Abschluss ändert ausschließlich Aufgaben-/Evidenzdokumentation;
Produktstände und Tags bleiben unverändert. Die Planungswurzel erhält dafür
keinen weiteren Tag. Der Change wird weder archiviert noch veröffentlicht.
