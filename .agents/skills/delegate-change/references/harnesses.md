# Harnessintegration und Prüfstand

Die Installation gehört ausschließlich zum Image-Build in `infra/Dockerfile`,
unmittelbar neben OpenCode/OpenSpec. Der separate npm-Baum unter `/opt/agent-tools`
vermeidet Änderungen an Anwendungsabhängigkeiten und überlebt Home-Volume-Updates.
`npm ci` verwendet das eingecheckte Lockfile, inklusive optionaler nativer Pakete.
Keine Zugangsdaten, Build-Logins oder `sudo npm install`.

| Paket | Geprüfter Pin | Adapter |
| --- | --- | --- |
| @openai/codex | 0.164.0 | exec, JSONL, output-schema, sandbox |
| @anthropic-ai/claude-code | 2.1.309 | print, JSON, json-schema, explizite Tools |
| @deepseek-ai/dsh | 0.2.1-rc.2 | headless, JSONL, Modell über Profil-Patch |

Node 24 erfüllt die Paket-Engines; getestet wurde Linux x86_64. ARM64 ist nicht
praktisch geprüft. npm-Lifecycle-Skripte bleiben aktiviert. Claude-Autoupdates sind
per DISABLE_AUTOUPDATER deaktiviert; DSH-Pluginänderungen werden im Workerprofil
abgeschaltet. Worker bekommen keine unbudgetierten Subagent-Tools.

Kanonischer Skillpfad ist `.agents/skills/delegate-change` für Codex und DSH.
Claude verwendet den relativen Symlink `.claude/skills/delegate-change`.
DSH-Discovery und Ereignisse wurden gegen die installierten Paketquellen geprüft;
CLI-Flags aller drei Pakete gegen deren echte Hilfe. Keine einheitliche Slash-Syntax
voraussetzen; `agent-delivery` bleibt die verbindliche Schnittstelle.

Offizielle Ausgangsquellen:
[Codex Headless](https://learn.chatgpt.com/docs/non-interactive-mode),
[Claude Headless](https://code.claude.com/docs/en/headless),
[Claude Skills](https://code.claude.com/docs/en/skills),
[DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness).
Maßgeblich für Adapterdetails sind die oben gepinnten Pakete.

## Tatsächliche Prüfungen

- Docker-Image gebaut; Build-Smoke als Entwicklungsbenutzer erfolgreich für
  Versionen und Headless-Hilfe aller drei Harnesses, ohne Provider-Aufrufe.
- Python-Suite: 58 Tests, davon 57 bestanden und ein Sandbox-Test übersprungen.
  Enthalten: Konfiguration, Locks/Worktrees, Fake-Prozesse, echter Prüfprozess,
  Reparatur, finales Re-Review, Budgeterhalt und Resume nach externem Edit.
- Shellsyntax und `git diff --check` geprüft.
- Unabhängige Vorwärtsprüfung identifizierte Fehler bei Resume und finaler
  Schlichtungsevidenz; diese wurden korrigiert und Regressionstests ergänzt.

## Offene Abnahmegrenzen

Bubblewrap kann auf diesem Host weder im laufenden noch im neu gebauten
Standardcontainer User-Namespaces anlegen. Die reale Schreibschutzprüfung und
isolierte Harnessausführung bleiben daher offen; der Runner lehnt den Start ab.
Fake-Sandbox-Tests sind ausschließlich interne Testdoubles, kein Laufzeit-Fallback.
Es wurde keine Sicherheitskontrolle gelockert und kein privilegierter Container gestartet.

Keine authentifizierten Live-Modelltests, keine echten erfolgreichen Providerberichte
als Fixtures. Erfolgsberichte der E2E-Tests sind ausdrücklich synthetisch; Adapterparser
wurden zusätzlich gegen die installierten Ereignisdefinitionen geprüft.
Das ist noch keine vollständige fachliche Abnahme des Arbeitsauftrags.

npm audit meldete im Toolbaum 12 moderate Befunde, keine hohen/kritischen;
ursächliche transitive Pakete: @modelcontextprotocol/client und fflate. Kein
ungeprüftes Major-Upgrade per audit fix --force vorgenommen.

## Reproduzierbare Sandbox-Diagnose (24.10.2026)

```sh
agent-delivery doctor
python3 /opt/agent-tools/sandbox-smoke.py
```

`doctor` prüft beide tatsächlich verwendeten Mount-/Namespace-Policies, einschließlich
Netzwerkisolation für Checks. Es zeigt AppArmor-Profil, Seccomp-Modus, Kernelgrenzen
und den konkreten Bubblewrap-Fehler. Eine fehlende Sandbox führt zu Exitcode 4,
auch wenn alle Harness-Binärdateien installiert sind. Keine kostenpflichtigen Calls.

Der separate Smoke startet nach erfolgreichem Preflight echte Python-Prozesse zur
Prüfung von Reviewer-Schreibverbot, begrenzten Implementiererrechten, schreibbarer
Testkopie, Netzwerksperre und ausgeblendeten Docker-Sockets. Danach startet er die
Headless-Hilfe aller drei echten Harnesses innerhalb derselben Sandbox. Ein blockierter
Preflight wird als BLOCKED gemeldet; nachfolgende Fälle gelten dann nicht als bestanden.

Gemessen im Standardcontainer mit Docker Engine 29.1.2 als UID 1000:

- AppArmor: `docker-default (enforce)`; Seccomp-Modus `2` (Filter aktiv).
- `kernel.apparmor_restrict_unprivileged_userns=1`.
- `user.max_user_namespaces=124717`: die Mengengrenze ist nicht null.
- Bereits `unshare --user true` und `unshare --mount true` liefern EPERM.
- Beide produktiven Bubblewrap-Policies scheitern vor Ausführung des Zielprogramms.
- Realer Smoke: BLOCKED, Exit 4, ohne zusätzliche Capabilities, Geräte,
  Host-Namensräume, Host-Mounts, Netzwerk oder Credentials.

Damit ist die derzeitige Standard-Containerkonfiguration auf diesem Host nicht
mit dem Runner kompatibel. EPERM allein trennt Seccomp- und AppArmor-Ablehnungen
nicht eindeutig; dafür werden Host-Auditdaten benötigt. Das aktive AppArmor-Sysctl
allein beweist ebenfalls nicht, dass genau diese Regel den Aufruf abgelehnt hat.

Docker dokumentiert Namespace-/Mount-Beschränkungen seines
[Seccomp-Standardprofils](https://docs.docker.com/engine/security/seccomp/).
Ubuntu beschreibt die gezielte Freigabe unprivilegierter User-Namespaces über
[AppArmor-Profile](https://documentation.ubuntu.com/security/security-features/privilege-restriction/apparmor/).
Ein passender Host-/Containerprofilwechsel muss administrativ geprüft und ausdrücklich
freigegeben werden. `--privileged`, zusätzliche SYS_ADMIN-Rechte, deaktiviertes
Seccomp/AppArmor oder globale Sysctl-Lockerungen sind kein eingebauter Fallback.
Ein Dockerfile kann die vom Host auferlegten Filter nicht aufheben.

Authentifizierte Modellinferenz ist weiterhin ungeprüft und benötigt separat
freigegebene Providerkosten; erfolgreiche Headless-Hilfe belegt keine Modellnutzbarkeit.
