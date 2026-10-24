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
- Python-Suite: 55 Tests, davon 54 bestanden und ein Sandbox-Test übersprungen.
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
