## Context

Der normale Starter bereitet `.local/compose.json` vor und delegiert
Containererstellung, Abhängigkeiten, Netzwerke, Mounts und Lebenszyklus an
Docker Compose. VS Code ruft denselben Starter über `make editor` auf.
Compose unterstützt AppArmor und Seccomp über `security_opt`. Einzelne
Einträge von `HostConfig.MaskedPaths` und `HostConfig.ReadonlyPaths` sind
in Compose 5.7.1 ausschließlich über die Docker-Engine-API konfigurierbar.

## Decisions

- Die Richtlinien stammen aus der geprüften historischen Vorlage
  `template/infra/security` in Revision
  `94978827985510354490f20baa215b5a707481e8`. Lizenz und
  Upstream-Revision der Moby-Profile liegen neben den Richtlinien.
- Der normale Startup prüft beim automatischen Modus auf das genannte
  Enforce-Profil oder eine identische lokal installierte Profildatei.
  Bei fehlender Sicht auf den Host kann der Nutzer die Sandbox pro Checkout
  in `.local/sandbox` wählen. Die Docker-Voraussetzungen werden bei der
  Auswahl geprüft.
- Ein temporärer Unix-Socket für den Compose-Start reicht Engine-Anfragen
  weiter. Er ergänzt die unveränderte Compose-Create-Anfrage des
  ausgewählten `dev`-Dienstes um die gefilterten Pfadlisten.
  Der Docker-CLI-Parameter für den Socket erhält die Aufrufumgebung für
  Compose-Interpolation, einschließlich `DOCKER_HOST`, `DOCKER_CONTEXT`
  und der TLS-Variablen.
  Ein ungestarteter, temporärer Container liefert die tatsächlichen
  Daemon-Vorgaben, einschließlich dynamischer `/sys`-Masken.
  Compose bleibt Eigentümer des Entwicklungscontainers und seiner Ressourcen.
- AppArmor- und Seccomp-Auswahl erscheinen in der Compose-Konfiguration.
  Ein Richtlinien-Fingerprint nimmt an der Compose-Konfigurationsidentität
  teil. Der Starter prüft im gestarteten Container den AppArmor-Modus und
  eine tatsächliche Bubblewrap-Ausführung als Benutzer `dev`. Die
  Dev-Container-Hooks prüfen beim Start und Anhängen den Container, den
  VS Code tatsächlich verwendet.
- Die Liveabnahme installiert Codex ausschließlich im Testimage. Sie
  prüft einen erlaubten Befehl und einen verweigerten Schreibzugriff.

## Risks / Trade-offs

Die Ausnahmen ändern den Zugriff auf Teile von Procfs im äußeren
Dev-Container. Das AppArmor-Profil schützt dort weiterhin unter anderem
`/proc/kcore` und `/proc/sysrq-trigger`. Zusätzliche Rechte für PID-Namespaces
oder `SYS_ADMIN` sind mit diesem Modus unverträglich. Der Workspace behält
seine bisherigen Mounts und Geräte. Innerhalb eines aufrufenden Containers
ist der Hostprofilstatus gegebenenfalls erst beim Docker-Start prüfbar.
