## 1. Implementierung
- [x] 1.1 Standard-Socket, KVM und zusätzliche Gruppen im Dev-Service abbilden.
- [x] 1.2 Generischen Dialog, QEMU-Bootquellen, Gastprüfung und getrennte Lebensdauer für Test- und Operator-VMs umsetzen.
- [x] 1.3 X11-Toolchain-Runner und eigenständige VM-Liveabnahme bereitstellen.
- [x] 1.4 OpenSpec aus generierten Images und Make-/Compose-Vorgaben entfernen und die Updatewege dokumentieren.

## 2. Verifikation
- [x] 2.1 Vorschauen für QEMU-Kürzel, ISO und bootfertige Disk-Images sowie Bereinigung bei Testerfolg, Fehler, Unterbrechung und teilweise fehlgeschlagenem Start prüfen.
- [x] 2.2 Lokale Prüfung abschließen. 115 Tests der Suite bestanden, vier Docker-Livetests übersprungen. Die 18 historischen VM-Tests bestanden gegen den überarbeiteten Starter. Skill-Validierung, strikte OpenSpec-Validierung und Compose-Konfigurationsprüfung erfolgreich.
- [x] 2.3 Vollständigen Workspace-Livetest ohne Host-Xvfb ausführen. Der Nutzer meldete einen erfolgreichen Lauf von `make acceptance`.
- [x] 2.4 QEMU-Test-Fixture auf realem KVM-Host starten, Konsole prüfen und vollständigen Abbau nachweisen. Der Nutzer meldete einen fehlerfreien Lauf von `make acceptance-vm`.
