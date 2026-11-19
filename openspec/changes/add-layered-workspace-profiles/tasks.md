# Tasks

## 1. Profile und Generierung

- [ ] 1.1 Manifest und Lock für Elternprofil, geordnete Layer, Herkunft und Beiträge implementieren. Quelle und Manifestpfad als Identität und zusätzlich den Commit im Lock prüfen, einschließlich zweier Profile desselben Commits. Reihenfolge, Zyklen, Mehrfacheltern, doppelte Quellen und explizite Konfliktauflösung mit lokalen Git-Fixtures prüfen.
- [ ] 1.2 Copier und make generate um PROFILE ergänzen. Basis, Kind und Enkel außerhalb der Quellrepositories erzeugen und als eigene Git-Projekte erneut ableiten. Über den echten Make-Starter mit lokalem Template, separatem Profilcheckout und SSH-Elternquelle testen.
- [ ] 1.3 Aktives Profil samt Abstammung vom Teamprofil prüfen und Auswahl aus .local/workspace-path oder .local/workspace/ anbinden. Relative Beiträge, externe Pfade mit Leerzeichen, ungültigen Verweis und Betrieb ohne persönliche Konfiguration testen.

## 2. Workspace und Updates

- [ ] 2.1 Compose-Buildkette, Dienstfragmente, Mounts und Dotfile-Aktivierung integrieren. Checkoutbezogenen Compose-Projektnamen und Dienstabgleich beim Up implementieren. Quellenbezogene Pfadauflösung, Konflikte, Berechtigungen und bestehendes Home prüfen.
- [ ] 2.2 Make-, Shell-, Multiplexer- und Editor-Einstiege auf den effektiven Stack umstellen. Bash/tmux und Zsh/Screen einschließlich Wiederanbindung prüfen, terminalspezifische Vorgaben aus der Basis lösen.
- [ ] 2.3 Make und template-update mit gemeinsamer Updateauflösung verbinden. Profilbesitz der Locks, direkte Elternupdates, zeitversetzte Übernahme im Kind, gezieltes LAYER-Update, konkurrierende Updates, Quellenfehler und Wiederaufnahme des gemeinsamen Updatebranches testen.
- [ ] 2.4 Gemeinsamen CI-Build und Release von allen privaten Eingaben und lokalen Images unabhängig machen. Sicherstellen, dass Rebuild keine Layer-Revisionen verschiebt.

## 3. Automatische Abnahme und Anleitung

- [ ] 3.1 make acceptance für einen Linux-Docker-Runner einrichten. Mit temporären Quellen und zwei normalen Klonen desselben Projekts auf demselben Daemon ohne vorgegebene Namensüberschreibungen Organisation, Teamdienst, Mount, Toolchain und zwei Entwickler-Checkouts real bauen und starten.
- [ ] 3.2 Von Anna zwei Kinder Laptop und Debug sowie Kunde-A als Kind von Debug ableiten. Im selben App-Checkout zwischen Laptop und Kunde-A wechseln, effektive Mounts und Werkzeuge beider Zweige, App-Branch und sauberen Arbeitsbaum prüfen. Nach Debug-Update getrennte Übernahme in Kunde-A nachweisen. Annas externen privaten Lock gezielt aktualisieren und committen, in einem zweiten Checkout übernehmen und dieselbe Layer-Auswahl nachweisen. Getrennte Homes mit Markern prüfen. Beim Wechsel auf einen Zweig ohne Debug-Dienst Portfreigabe, bei Rückkehr dessen benannte Volumedaten und über beide Wechsel Bens Container-ID und Startzeit prüfen. Gemeinsamen Git-Stand kontrollieren. CI-Build und Release ohne Zugriff auf die private Quelle erzeugen und auf private Marker prüfen. Beides zusätzlich aus Annas Checkout mit gesetztem Verweis und unerreichbarer privater Quelle ausführen, mit frischen Ausgaben und Nachweis des Teammarkers.
- [ ] 3.3 Shell, Multiplexer-Reattach, SSH-Testschlüssel, Xvfb mit Xauthority, Headless-Start, Entfernung einer abgewählten unveränderten Dotfile, Erhalt und Konfliktmeldung einer abgewählten bearbeiteten Datei sowie Home-Erhalt nach Rebuild prüfen. Beide Skills samt VM-Dry-Run prüfen. Fehlende Pflichtvoraussetzungen im Abnahmeziel als Fehler melden.
- [ ] 3.4 Generierung, Profilableitung, private Git-Konfiguration, gemeinsame und gezielte private Updates anhand eines öffentlichen Beispiels dokumentieren. Bestehende relevante Tests und vollständige Abnahme ausführen.
