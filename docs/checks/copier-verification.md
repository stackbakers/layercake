# Lokaler Nachweis: add-copier-template-releases

## Aktuelle Nachprüfung mit System-Python

Untersuchter `base_snapshot`:
`5975d35e175b817c6785a9f39ac8d18c3ae050a9bed08381485df53cd65c3ab3`.
Diese Nachprüfung ersetzt die nachfolgend dokumentierte Empfehlung, den
externen venv-Python über `PATH` zu verwenden. Der System-Python bleibt
`/usr/bin/python3`; nur die Entwicklungsabhängigkeiten werden über
`PYTHONPATH=/tmp/copier-check-env/lib/python3.13/site-packages` eingebunden.
Die externe Umgebung war bereits vorhanden; es wurde keine `.venv` im
Quellbaum angelegt und kein Produktcode, Test oder Sandboxverhalten geändert.

Die relevanten Produktdateien sind bereits bytegleich mit dem zugewiesenen
Kandidaten vorhanden, einschließlich `template/.env.example.jinja`.
Eine erneute Übernahme ist daher nicht erforderlich. Der Vorläuferabschluss
`separate-template-source` ist im zugewiesenen `completion.json` weiterhin
`PASSED`; seine dokumentierte Hostnachweisgrenze bleibt unverändert.

Tatsächlich ausgeführt, jeweils mit obigem `PYTHONPATH` und normalem `PATH`:

- `python3 -m unittest tests.test_copier_releases tests.test_template_boundary tests.test_template_compose -v`:
  **25 Tests erfolgreich**, davon 13 Copier-Integrationstests und zwölf
  Vorlagen-/Compose-Tests; [Protokoll](copier-system-python.log).
- `python3 -m unittest tests.test_agent_delivery.DeliveryTests.test_real_sandbox_dependencies_and_adapter_files tests.test_agent_delivery.DeliveryTests.test_timeout_kills_owned_child_group -v`:
  **zwei Tests erfolgreich**; [Protokoll](copier-runner-environment.log).
  Dies ist ausschließlich eine gezielte Nachprüfung der gemeldeten Fehler,
  kein eigener Pflichtlauf und keine unabhängige Delivery-Reparatur.
- `python3 -m pip check`: erfolgreich. Syntax, Kandidatenvergleich,
  unveränderte Steuerungs-/OpenSpec-Dateien und Symlinks werden im
  [statischen Protokoll](copier-system-static.log) festgehalten.

Der erhaltene Runner-Pflichtnachweis unter
`evidence/25603627-2911-4c8f-b327-c3a3e82490a5` ist **failed**:
482 Tests mit sieben fehlgeschlagenen Assertions. Sechs betreffen den in
Bubblewrap unsichtbaren `/tmp/copier-check-env/bin/python3`; eine betrifft
den Timeout-PID-Test. Beide betroffenen Testmethoden bestehen bei der aktuellen
gezielten Nachprüfung unverändert. Daraus folgt kein bestandenes Ergebnis für
die vollständige Suite. Die früher bekannten 22 Rekursionssperrenfehler sind
keine neu eingeführten Produktfehler und wurden nicht unabhängig repariert.

**Nachweisstatus partial:** Alle Produktanforderungen und Tasks 1.1 bis 1.5
sind lokal abgeglichen und gezielt geprüft. Der vollständige Pflichtcheck
`python3 -m unittest discover -s tests -v` wurde in diesem Worker ausdrücklich
**nicht erneut ausgeführt**. Nächster Schritt: Runner-Pflichtlauf mit
System-Python, normalem `PATH` und dem angegebenen externen `PYTHONPATH`,
anschließend unabhängiger Review. Keine Dienst-, Gate- oder Runtimeänderung
ist hierfür Teil dieses Auftrags. OpenSpec-Dateien und Checkboxen bleiben
auf ausdrücklichen Auftrag unverändert; Fixture-Commits und Tags bleiben
auf temporäre Test-Repositories beschränkt.

## Vorherige Nachprüfung des zugewiesenen Kandidaten

Damals untersuchter `base_snapshot`:
`5ba2a8e00e401db1e13c78bed30b5bb73917e38e788ee9d612d914d18db501c0`.
Der folgende frühere Bericht beschreibt den vorherigen Arbeitsstand; seine
Erfolgsaussagen wurden für diesen Auftrag gezielt erneut geprüft.

Entgegen der Erwartung, dass ausschließlich die Prüfumgebung zu korrigieren sei,
fehlte im aktuellen Snapshot `template/.env.example.jinja`. Der erste gezielte
Lauf endete mit vier fehlgeschlagenen Namensfällen innerhalb von 13 Tests:
`COMPOSE_PROJECT_NAME` blieb jeweils auf `my-project`. Die vorhandenen Tests
erkannten den Fehler ohne Änderungen an ihren Anforderungen. Der fehlende
reguläre Generatorinput wurde bytegleich aus dem zugewiesenen Kandidaten
`work/5f61fc06-5782-4e5c-a822-5e5b4843ebad/source` übernommen. Seine bestehende
Ignore-Ausnahme war bereits vorhanden; Steuerungsdateien wurden nicht geändert.

Die Nachprüfung verwendet ausschließlich die vorhandene externe Umgebung
`/tmp/copier-check-env` mit Copier 9.19.1 und PyYAML 6.0.3. Nach der Reparatur:

- `PATH=/tmp/copier-check-env/bin:$PATH python3 -m unittest tests.test_copier_releases -v`:
  **13 Tests erfolgreich**, einschließlich aller Namen, Archivgleichheit und
  der Updatefälle aus Task 1.5.
- `PATH=/tmp/copier-check-env/bin:$PATH python3 -m unittest tests.test_template_boundary tests.test_template_compose -v`:
  **12 Tests erfolgreich** nach Übernahme des Generatorinputs.
- `pip check`, Python-Syntax, Kandidatenvergleich und Symlinkprüfung erfolgreich.
  Alle 22 vorhandenen Symlinks einschließlich ignorierter Pfade sind unverändert;
  im Quellbaum gibt es keine `.venv`. Die relevanten Produktdateien entsprechen
  dem zugewiesenen Kandidaten. OpenSpec und Steuerungsdateien sind unverändert.

Das [Nachprüfungsprotokoll](copier-recheck.log) enthält die tatsächlich
ausgeführten lokalen Prüfungen. Der vollständige `unittest`-Pflichtcheck wurde
hier ausdrücklich **nicht ausgeführt**; damals war für den Runner ein
vorangestellter Umgebungs-PATH vorgesehen. Diese Empfehlung ist durch die
aktuelle Nachprüfung mit System-Python oben ersetzt. Der zuvor gemeldete
fehlende `yaml`-Import im Systempython
ist ein vorhandener Umgebungsfehler, kein eigener aktueller Gesamttestlauf.
Die bekannten Rekursionssperrenfehler werden nicht unabhängig repariert.

**Nachweisstatus partial:** Die Produktumsetzung ist gezielt geprüft; die
übergreifende Anforderung vollständiger Nachweisbarkeit bleibt bis zum
Runner-Pflichtnachweis offen. Nächster Schritt: Runner-Pflichtcheck und
unabhängiger Review. Keine Dienste, Hostprofile oder Prüfpflichten wurden
geändert; Commits und Tags entstanden ausschließlich in temporären Test-Fixtures.

## Vorheriger lokaler Bericht

Untersuchter `base_snapshot`:
`58efc25af990638cfec356a7cd9330e0ca05ca6e65519c7f95a178c88d5b208f`.
Diese Nachweise beziehen sich auf die lokale Implementierung in diesem Auftrag;
sie sind kein vom Runner ausgeführter Pflichtnachweis und keine Releasefreigabe.
OpenSpec-Artefakte und Aufgabencheckboxen bleiben unverändert.

## Implementierung und Bereichsnachweis

| Originalbereich | Umsetzung | Nachweis in `tests/test_copier_releases.py` |
| --- | --- | --- |
| Task 1.1: Copier, Installation, Konfiguration, Antworten | `requirements-dev.txt`, Root-`copier.yml`, `template/.copier-answers.yml.jinja`; Mindestversion und exakter Wrapper-Pin 9.19.1 | `test_installed_version_and_config_match_pin`, `test_copier_minimum_version_guard_precedes_output`, `test_unsupported_versions_and_invalid_inputs_leave_output_untouched` |
| Task 1.2: Namen, Erzeugung, eigene Git-Historie, Releasewahl | Copier-Validator und CLI-Validierung; `.env.example` erhält den Projektnamen; Anleitung in `docs/template-releases.md` und Projekt-README | `test_valid_names_record_origin_without_source_history_or_development_data`, `test_invalid_names_are_rejected_by_copier_before_any_project_change`, `test_cli_requires_explicit_release_and_reports_invalid_name`, `test_missing_release_and_existing_output_do_not_modify_projects` |
| Task 1.3: frischer Render, TAR, Manifest, Prüfsumme, kein Upload | `tools/template-release.py release`; Archivprüfung vor Ausgabe, normalisierte TAR-/GZip-Metadaten und Dateimodi, nebenliegendes Manifest und SHA-256-Datei | `test_fresh_renders_and_verified_archive_have_identical_trees_and_modes`, `test_archive_verification_detects_changed_content` |
| Task 1.4: Namen, Dateibaum, Archiv, Entwicklungsdaten | Echte Copier-Generierungen außerhalb des Repositorys; versionierte lokale Daten als Ausschluss-Canaries und uncommittierte Änderungen nach den Tags | Namenstests und Archivtest; Vergleich von Bytes und vollständigen Dateirechten bei verschiedenen Ausgabepfaden/umask-Werten |
| Task 1.5: zwei Releases, Anpassung, Konflikt, Löschung, Wiederholung | Temporäre Git-Fixtures mit v1.0.0 und annotiertem v1.1.0; jedes Zielprojekt initialisiert eigene Historie | `test_two_releases_clean_update_and_repeat_are_clean`, `test_two_releases_preserve_local_changes_and_local_deletion`, `test_two_releases_show_conflict_and_preserve_both_versions`, `test_archive_user_can_initialize_own_git_and_update` |

Die Szenarien „Neue Instanz“, „Ungültiger Name“, „Archivprüfung“ und „Zwei Releases“
sind damit lokal abgedeckt. Der Konflikttest prüft die eigenen und die neuen
Vorlageninhalte, sämtliche Inline-Konfliktmarker und Git-Status `UU`. Erst nach
expliziter Konfliktauflösung und eigenem Fixture-Commit wird ein unverändertes
Wiederholungsupdate geprüft. Der Löschungstest umfasst sowohl eine upstream
entfernte Datei als auch eine lokal entfernte, upstream weiterhin vorhandene Datei.
Der Archivtest vergleicht frische Renderbäume, extrahierte Inhalte, ausführbare
Dateien, Manifestangaben, beide SHA-256-Summen und die Bytes zweier Releasebundles.

Die Klartextdatei `template/.env.example` bleibt kanonisch und weiterhin direkt
kopierbar. Copier wählt bei Generierung ihr `.jinja`-Geschwister. Die einzige
Ignore-Ergänzung erlaubt die Versionierung genau dieses geheimnisfreien
Vorlageninputs. Es werden keine zusätzlichen Konfigurationswerte oder Secrets
als Antworten abgefragt. Tags und Commits entstehen nur in isolierten Tests.

## Ausgeführte Prüfungen dieses Auftrags

Der erhaltene Kandidat wurde dateiweise gelesen und ausschließlich als reguläre
Produkt-/Dokumentationsdateien übernommen. Seine `.venv` und alten Testlogs
wurden nicht übernommen. Die anfänglich saubere Arbeitskopie enthielt keine
fremden Änderungen. Die neue Testumgebung wurde mit
`python3 -m venv --copies --system-site-packages` ausschließlich außerhalb des
Quellbaums unter `/tmp/copier-releases-clean-*/venv` angelegt. Im Quellbaum
entstand keine `.venv`; insbesondere kein neuer `.venv/lib64`-Symlink.

- Installation aus `requirements-dev.txt`, `copier --version` und `pip check`
  in der externen Testumgebung: [statischer Nachweis](copier-static.log).
- `python3 -m unittest discover -s tests -p test_copier_releases.py -v`:
  **13 Tests erfolgreich**, [aktuelles Protokoll](copier-targeted.log).
  Die Tests vergleichen auch Inhaltsbytes und Dateimodi bei umask 077.
- `python3 -m unittest tests.test_template_boundary tests.test_template_compose -v`:
  **12 Tests erfolgreich**, [aktuelles Protokoll](copier-boundary.log).
  Enthalten sind echte Compose-Konfigurationsprüfungen ohne Containerstart
  sowie bestehende Prüfungen der direkt kopierbaren Vorlagenquellen.
- Python-Syntax, lokale Dokumentationslinks, `git diff --check`, unveränderte
  OpenSpec-/Skill-/Delivery-Steuerung und alle Symlinks einschließlich ignorierter
  Pfade: [statischer Nachweis](copier-static.log).

Die Integrationstests führen Copier-Updates in einem eigenen Kindprozess mit
umask 022 aus. Dadurch verändert eine private umask aus anderen CLI-Tests die
Fixture-Dateirechte nicht; Inhalts- und Dateirechtevergleiche bleiben strikt.
Die Produktionsimplementierung des Delivery-Skills und seine umask bleiben
unverändert. Commits und Tags entstehen ausschließlich in temporären Fixtures.

## Nicht ausgeführte Prüfungen und bekannte Ausgangslage

Der zugewiesene Pflichtcheck `python3 -m unittest discover -s tests -v`
wurde hier **nicht ausgeführt**. Gemäß Supervisorauftrag führt ihn der Runner
nach vollständiger Implementierung in seiner Supervisorumgebung aus. Ein eigener
Release-Gate wurde nicht gestartet; Gate-Auswahl und Prüfpflichten bleiben
unverändert. Die erfolgreichen lokalen Tests ersetzen diesen Pflichtnachweis
nicht und sind für sich allein kein Beweis vollständiger Umsetzung.

Die 22 identischen Workerfehler durch die aktive Rekursionssperre sind gemäß
Supervisorauftrag bekannte Ausgangsfehler. Sie werden hier weder als neu
verursacht noch als aktuelles eigenes Testergebnis oder neuer Blocker gemeldet.
Es wurden keine unabhängigen Delivery-Reparaturen oder Umgehungen vorgenommen.

Der Vorläufer `separate-template-source` ist laut dem zugewiesenen
`completion.json` des Runs `bb0a022e9c1d4bcdbe355f237a16e22e` **PASSED** für
obigen Snapshot. Seine ausdrücklich dokumentierte Hostnachweisgrenze ist keine
zusätzliche Voraussetzung für die Umsetzung dieses Changes.

## Stand und nächster Schritt

Die Produktanforderungen und Tasks 1.1 bis 1.5 sind anhand der Implementierung,
der Dokumentation und der gezielten Nachweise abgeglichen. Autoritative
OpenSpec-Dateien einschließlich Aufgabencheckboxen bleiben auf ausdrücklichen
Auftrag unverändert; sie werden nicht als Implementierungsnachweis umgeschrieben.

**Nachweisstatus partial:** Der Runner-Pflichtnachweis steht noch aus. Nächster
Schritt ist dessen Ausführung in der Supervisorumgebung mit installierten
Entwicklungsabhängigkeiten einschließlich Copier 9.19.1 sowie der unabhängige
Review des finalen Kandidaten. Es bestehen keine neuen Implementierungsblocker.

Kein Imagebau, Containerstart, Live-Sandboxnachweis, Hostprofilinstallation oder
privilegierter Docker-Aufruf wurde ausgeführt. Dienste blieben unverändert.
Es gibt keine Veröffentlichung oder Migration realer Nutzerprojekte. Für eine
spätere konsumierbare Releasefreigabe gelten weiterhin die dokumentierten
separaten Changes und der eigenständige Hostnachweis; dieser Auftrag erklärt
keine Releasefreigabe. Dateibaum-Reproduzierbarkeit garantiert keine
reproduzierbaren Images bei `latest`-Tags und beweglichen Paketquellen.
