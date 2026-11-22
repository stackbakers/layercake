---
name: provision-vm
description: Richte eine gewünschte VM im QEMU-Container ein. Kläre Betriebssystem und Einsatz im Dialog, prüfe den Gastzugang und räume automatisch erzeugte Test-VMs nach ihrem Test auf.
---

# VM provisionieren

### Gast auswählen

Übernimm alle Angaben aus Auftrag und Gespräch. Bei `$provision-vm` ohne Kontext
frage zuerst „Welches Betriebssystem soll die VM haben?“. Bei „Ubuntu“ kläre
eine offene Versionswahl mit einem konkreten Vorschlag, etwa „Soll ich die
aktuelle LTS-Version nehmen?“. Frage nach Server oder Desktop, wenn beides
plausibel ist und den gewünschten Zugang verändert. Ist zum Beispiel eine
grafische Anwendung zu testen, ergibt sich der Desktop bereits aus dem Zweck.
Liegen mehrere Angaben bereits vor, frage nur nach der verbleibenden
Entscheidung. Bei einem vollständigen Auftrag gehe direkt zur Vorschau.

Leite CPU, RAM, Disk und Port aus Einsatz und verfügbaren Ressourcen ab.
Die Standardwerte sind 2 vCPUs, 4 GiB RAM, eine wachsende
64-GiB-Disk und Port 8006 auf Host-Loopback. Wähle für eine zusätzliche VM einen eigenen Namen und freien Port. Nenne
relevante Annahmen kurz.
Eine vom Operator bestellte VM bleibt erhalten, auch wenn er darin Software
testen will. Eine VM, die du als Fixture für einen automatisierten Test
anlegst, gehört nur diesem Testlauf.

### Medium und Start

Nutze den mitgelieferten Starter `scripts/provision-vm.py` in der normalen
Entwicklungsumgebung. Er startet einen QEMU-Geschwistercontainer auf dem
lokalen Linux-x86_64-Docker-Host mit KVM und TUN.

Wähle ein Bootkürzel des verwendeten QEMU-Images, wenn dessen tatsächlicher
Inhalt zu Version und Edition passt. Für einen genauer bezeichneten Gast
ermittle ein passendes offizielles Bootmedium und übergib es mit
`--boot-url URL`. Ein bootfertiges Disk-Image kann eine Installation ersparen.
QEMU unterstützt unter anderem QCOW2, Raw und Installations-ISOs. `--iso URL`
funktioniert weiterhin. Beachte die Hinweise des Herausgebers zur ersten
Anmeldung und Initialisierung. [Bootquellen von qemux/qemu](https://github.com/qemus/qemu/blob/v7.50/readme.md#how-can-i-use-my-own-image)

Erzeuge mit `--dry-run` eine Vorschau. Nenne den konkreten Startbefehl,
QEMU-Image, Download, Ressourcen, Geräte, Netzwerkrechte und Ports. Für den
tatsächlichen Start gelten die Projektfreigaben. Eine bereits erteilte passende
Freigabe gilt weiter.

### Gast bereitstellen

Führe nach Freigabe den gewählten Aufruf aus. Warte auf den Bootvorgang,
initialisiere den Gast passend zum Medium und prüfe den gewünschten Zugang.
Verwende bei einem Installer die für das Gast-OS vorgesehene unbeaufsichtigte
Einrichtung oder bediene die grafische Konsole. Für Agenten ist auch der
QEMU-Monitor im Container nutzbar (beim mitgelieferten Image unter
`/run/shm/monitor.sock`), etwa für Bildschirmabzüge und Tastatureingaben.
Prüfe bei einem Server die Anmeldung und die Betriebssystemkennung, bei einem
Desktop die grafische Anmeldung oder Sitzung. Berichte den tatsächlich
geprüften Zugang. Wenn nur der Installer läuft, ist die Gastinstallation offen.

### Lebensdauer

- **Operator-VM:** Nutze einen stabilen Namen. Die Konfiguration liegt unter
  `.local/vms/<name>/compose.json`. Ein identischer Aufruf kann die VM erneut
  starten. `stop` und `down` erhalten die Disk. Änderungen an bestehenden
  Datenträgern und deren Löschung brauchen einen passenden Auftrag.
- **Automatisierter Test:** Übergib zuletzt `--test-command PROGRAMM ARGUMENTE…`.
  Das Programm läuft in der aufrufenden Umgebung. Es erhält
  `PROVISION_VM_CONTAINER`, `PROVISION_VM_CONSOLE` (Host-Loopback) und
  `PROVISION_VM_COMPOSE_FILE`. Sein Setup wartet auf das für den Test nötige
  Gastsignal. Der Starter vergibt ein eigenes Compose-Projekt und standardmäßig
  einen dynamischen lokalen Port. Er entfernt dessen Container, Netzwerk,
  Disk und lokale Konfiguration bei Erfolg, Testfehler und regulärem Abbruch.
  Ist Docker beim Aufräumen unerreichbar, nutze die erhaltene Konfiguration
  und den zu Beginn ausgegebenen Bereinigungsbefehl für genau diesen Lauf.
