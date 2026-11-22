## Context

`template.orig` führt `make check` im Toolchain-Image aus. Die VM-Unittests simulieren Docker. Im neueren Basis-Template prüft `tools/workspace-acceptance.py` zusätzlich echte Profil-Checkouts, Container, SSH und einen X11-Display. Eine erfolgreiche Unit-Suite belegt keinen installierten Gast.

## Decisions

- Die normale Compose-Vorbereitung übernimmt UNIX-Socket, KVM und Gruppen-IDs vom Host. Die Dateien und Geräte existieren erst zur Laufzeit. Die Projektfreigabe für den tatsächlichen privilegierten VM-Start gilt weiter.
- Der Skill übernimmt bekannte Wünsche und fragt zuerst nach dem fehlenden Betriebssystem. Eine offene Versions- oder Editionswahl erhält einen Vorschlag passend zum Einsatzzweck. Hardwarewerte bleiben bei geeigneten Defaults. Konkrete Distributionen im Auftrag sind Beispiele für denselben Dialog.
- Der bestehende QEMU-Container übernimmt den Bootvorgang. Der Agent prüft, ob das Backend-Kürzel zum Auftrag passt, oder wählt ein geeignetes Bootmedium. Der Starter kann dafür eine HTTPS-URL an QEMU weitergeben, auch für ein bootfertiges Disk-Image. Der Agent richtet den Zugang entsprechend dem gewählten Gast ein und prüft die verlangte Betriebsart im Gast.
- Operator-VMs nutzen wie bisher einen stabilen Namen und ein persistentes Volume. Der Testmodus erzeugt pro Aufruf ein zufälliges eigenes Compose-Projekt und übergibt dessen Verbindungsdaten an den Testprozess. Der Test kann darin auf gastspezifische Bereitschaft warten. Nach dessen Ende oder einem fehlgeschlagenen Start wird genau dieses Projekt einschließlich Volume abgebaut. Bei gescheitertem Abbau bleibt seine Compose-Datei für den erneuten Versuch erhalten.
- Der Abnahme-Container führt Xvfb und dessen Clients in einem eigenen Testverzeichnis aus. Ein benanntes Docker-Volume macht die Pfade auch dem Host-Daemon zugänglich. Die VM-Liveprüfung nutzt dieselben Benutzereinstiege und meldet Ausfälle als Fehler.
- Das bereits getaggte v7.0.1 wählt beim Generieren ohne REF das höchste stabile Release, reicht TERM/COLORTERM durch, vergleicht laufende Dienste vor einem Sitzungsstart und installiert Bubblewrap. Diese Basisdateien erreichen bestehende Kind-Checkouts mit Copier. Ein Profilupdate bewegt nur den Lock. Ob die Bubblewrap-Sandbox Namespaces anlegen darf, hängt zusätzlich vom äußeren Container und Host ab.

## Risks / Trade-offs

Der Standard-Socket erweitert die Hostrechte aller Prozesse im Dev-Container. Dauer und Ressourcenbedarf hängen vom gewählten Medium ab. Ein harter Prozessabbruch oder ein ausgefallener Daemon kann die Bereinigung unterbrechen. Die für diesen Lauf gespeicherte Konfiguration erlaubt die gezielte Wiederaufnahme der Bereinigung. Die grafische Konsole bindet an Host-Loopback. Für die Freigabe auf realer Hardware sind Docker- und KVM-Läufe erforderlich.
