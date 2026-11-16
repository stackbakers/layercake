---
name: provision-vm
description: Provisioniere persistente Linux-VMs als QEMU-Container auf dem lokalen Docker-Host, etwa mit $provision-vm ubuntu. Verwende diesen Skill für VM-Erstellung und deren Status, Logs oder Stoppen in diesem Projekt.
---

# VM provisionieren

Der Docker-Daemon muss lokal auf Linux x86_64 laufen und `/dev/kvm` sowie
`/dev/net/tun` bereitstellen. Der Entwicklungscontainer benötigt diese Geräte
nicht. Grundlage ist [qemus/qemu](https://github.com/qemus/qemu).

1. Nutze `scripts/provision-vm.py` relativ zu diesem Skill. Erzeuge zuerst mit
   `--dry-run` eine Vorschau. Ohne weitere Angaben bedeutet `ubuntu` Ubuntu
   Desktop zur interaktiven Installation; `ubuntus` bedeutet Ubuntu Server.
2. Nenne dem Nutzer die konkrete Konfiguration und den Startbefehl, einschließlich
   Image/Download, CPUs, RAM, Disk, Host-Geräten, `NET_ADMIN` und lokalem Port.
   Hole vor dem Start die Freigabe gemäß geltender `AGENTS.md` im Projektroot ein, sofern keine
   ausdrückliche passende Freigabe vorliegt. Ein bloßes `$provision-vm ubuntu`
   ersetzt diese konkrete Freigabe nicht. Bei Ablehnung oder fehlender
   Freigabemöglichkeit nicht starten und keine Umgehung versuchen.
3. Führe nach Freigabe denselben Aufruf ohne `--dry-run` aus. Das Skript prüft den
   Docker-Daemon und erhält bestehende VM-Daten. Es installiert das Gast-OS nicht.
4. Prüfe mit den ausgegebenen Compose-Befehlen Status und Logs. Melde einen
   laufenden Container nicht als fertig installierte VM. Prüfe die Erreichbarkeit
   der Konsole vom Host oder bitte den Nutzer, die angegebene URL dort zu öffnen.
   Image- und ISO-Downloads können länger dauern; bei Fehlern Logs prüfen und
   keine Volumes löschen oder automatischen Emulations-Fallback aktivieren.

Beispiel:

```sh
python3 .agents/skills/provision-vm/scripts/provision-vm.py ubuntu --dry-run
python3 .agents/skills/provision-vm/scripts/provision-vm.py ubuntu
```

Optionen: `--name`, `--cpus`, `--ram`, `--disk`, `--port`, `--dry-run`.
Default: 2 CPUs, 4G RAM, 64G virtuelle Disk, Port 8006. Für mehrere VMs einen
eigenen Namen und freien Port wählen. Die Konsole ist nur über Host-Loopback
erreichbar. `QEMU_IMAGE` überschreibt das festgehaltene Image; Änderungen daran
gehören in die Vorschau und Freigabe.

Konfiguration: `.local/vms/<name>/compose.json`; Speicher: separates benanntes
Docker-Volume. Stoppen mit dem ausgegebenen `stop`-Befehl. `down` entfernt die
Container, erhält aber den Speicher. Niemals `down -v` ohne ausdrückliche
Löschfreigabe verwenden. Geänderte Konfiguration bei gleichem Namen wird
abgelehnt; keine bestehenden Ressourcen automatisch ersetzen.
