# Harnessintegration

Installation: Image-Build in `infra/Dockerfile`; kein Login beim Build.
CLIs aus `PATH`; Versionen und benötigte Headless-Flags prüft `agent-delivery doctor`.
Fehlende oder inkompatible CLIs werden abgelehnt. Keine feste Adaptersperre für
Toolversionen; bewegliche npm-Tags benötigen erneute Kompatibilitätsprüfung.

| Paket | Headless-Schnittstelle |
| --- | --- |
| `@openai/codex@latest` | exec, JSONL, output-schema, sandbox |
| `@anthropic-ai/claude-code@latest` | print, JSON, json-schema, explizite Tools |
| `@deepseek-ai/dsh@latest` | headless, JSONL, Modell über Profil-Patch |

Node 24; Linux x86_64 geprüft, ARM64 nicht praktisch validiert.
npm-Lifecycle-Skripte bleiben aktiv. Claude-Autoupdates sind im Image deaktiviert;
DSH-Pluginänderungen im Workerprofil gesperrt. Keine unbudgetierten Subagent-Tools.
Neue Pakete: `make stop`, `make rebuild`, `make recreate` auf dem Host.
Bestehendes Home und Projektabhängigkeiten werden dabei nicht ersetzt.

Skillquelle: `.agents/skills/delegate-change`; regulärer Claude-Einstieg unter
`.claude/skills/delegate-change`. Keine einheitliche Slash-Syntax voraussetzen.
`agent-delivery` ist die verbindliche CLI. Maßgeblich sind installierte Tools und
lokale Hilfe; Auth-Präsenz bestätigt keinen erfolgreichen Provideraufruf.

[Betrieb und Credentials](../../../../README.md#delegation-und-telegram) ·
[Sandbox und Hostinstallation](../../../../docs/security.md) ·
[Konfiguration und Recovery](help.md) · [Telegram](telegram.md)
