# Harnessintegration und Prüfstand

## Aktueller Integrationsstand (26.10.2026)

Bubblewrap und die drei Harnesses werden im Image installiert. Der reguläre
Template-Start verwendet jetzt `make up` beziehungsweise den VS-Code-
Initialisierungsschritt: Compose liefert eine gestoppte Konfigurationsvorlage,
die Engine erstellt den gleichnamigen Entwicklungscontainer mit den geprüften
AppArmor-/Seccomp-Regeln und der gezielten procfs-Ausnahme. Voraussetzung ist die
einmalige Hosteinrichtung. Ein separater `-sandbox`-Container ist dafür nicht nötig.

Ein isolierter Live-Test des neuen Startwegs mit neuem Projektnamen bestand
Erstellung, Wiederverwendung, Neustart, Neubau und alle 13 Sandbox-Smoke-Prüfungen.
Die vollständige Host-/VS-Code-Migration und authentifizierte Modellaufträge
stehen noch aus. Neubauten erfolgen auf dem Host mit `make stop; make recreate`,
danach **Reopen in Container**; der native VS-Code-Rebuild wird nicht unterstützt.
Details und Grenzen: [regulärer Template-Start](../../../../infra/security/README.md#regulärer-template-start).
Die späteren datierten Befunde dokumentieren den vorherigen Stand.

Die Installation gehört ausschließlich zum Image-Build in `infra/Dockerfile`,
unmittelbar neben OpenCode/OpenSpec: globale npm-Pakete `@openai/codex@latest`,
`@anthropic-ai/claude-code@latest` und `@deepseek-ai/dsh@latest`. Der Skill bringt
nur seinen Helper mit und findet extern bereitgestellte Harnesses über `PATH`.
Projektabhängigkeiten und das persistente Home werden dabei nicht verändert.
Es gibt weder ein Tool-Lockfile noch eine feste Versionssperre im Adapter.
`doctor` meldet die vorgefundene Version und prüft die benötigten Headless-Flags.
Fehlende CLIs oder inkompatible Hilfe führen weiterhin zur Ablehnung.
Keine Zugangsdaten oder Build-Logins.

`latest` wird nur bei Ausführung des npm-Buildschritts neu aufgelöst. Für Updates
den Image-Build ohne Cache ausführen (`docker compose build --no-cache`) und
den Entwicklungscontainer neu erstellen; laufende Container aktualisieren sich
nicht automatisch. Paketwahl und Installationsoptionen bleiben im Dockerfile
anpassbar. Projekte können eigene CLIs über `PATH` bereitstellen.

| Paket | Adapter |
| --- | --- |
| @openai/codex | exec, JSONL, output-schema, sandbox |
| @anthropic-ai/claude-code | print, JSON, json-schema, explizite Tools |
| @deepseek-ai/dsh | headless, JSONL, Modell über Profil-Patch |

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
Maßgeblich für die lokale Kompatibilitätsprüfung sind die tatsächlich installierten
CLIs und deren Hilfe. Die folgenden Prüfberichte sind historische Befunde und
belegen keine Abnahme zukünftiger `latest`-Versionen.

## Tatsächliche Prüfungen

- Docker-Image gebaut; Build-Smoke als Entwicklungsbenutzer erfolgreich für
  Versionen und Headless-Hilfe aller drei Harnesses, ohne Provider-Aufrufe.
- Python-Suite: 58 Tests, davon 57 bestanden und ein Sandbox-Test übersprungen.
  Enthalten: Konfiguration, Locks/Worktrees, Fake-Prozesse, echter Prüfprozess,
  Reparatur, finales Re-Review, Budgeterhalt und Resume nach externem Edit.
- Shellsyntax und `git diff --check` geprüft.
- Unabhängige Vorwärtsprüfung identifizierte Fehler bei Resume und finaler
  Schlichtungsevidenz; diese wurden korrigiert und Regressionstests ergänzt.

## Frühere Abnahmegrenzen vor Host-/Engine-Integration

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

Die anschließend bereitgestellten Host-Auditmeldungen zu
`ubuntu_pro_esm_cache_systemd_detect_virt` und `ubuntu_pro_esm_cache//cloud_id`
betreffen `perfmon` und sind kein Nachweis einer Bubblewrap-Ablehnung. Fehlende
SECCOMP-Logzeilen schließen eine Seccomp-Sperre nicht aus: Die Standardaktion
SCMP_ACT_ERRNO liefert einen Fehlercode und ist keine Audit-Logaktion.
Die Referenzdatei für den gemeldeten Engine-Tag 29.1.2 war über die geprüften
Moby-Quellpfade nicht abrufbar; eine Prüfung genau dieses Quellstands ist daher
nicht belegt. Das allgemeine Docker-Standardprofil bleibt eine begründete
Ursachenhypothese, keine abschließend identifizierte Einzelregel.

Der anschließend vom Nutzer auf dem Docker-Host ausgeführte Vergleich
`unshare --user --map-root-user true` scheitert mit
`write failed /proc/self/uid_map: Operation not permitted` und Exit 1.
Das ist ein anderer Fehlerpunkt als der Namespace-Erzeugungsfehler im Container:
Der Hosttest erreicht die Einrichtung der UID-Zuordnung. Dies passt zur in den
[Ubuntu-24.04-Release-Notes](https://documentation.ubuntu.com/release-notes/24.04/)
beschriebenen AppArmor-Policy, welche Namespace-Erzeugung gestattet, anschließende
Capabilities jedoch einschränkt. Eine konkrete AppArmor-Auditmeldung für diesen
Aufruf fehlt weiterhin; andere Mapping-/LSM-Beschränkungen sind damit nicht ausgeschlossen.
Ein generischer unshare-Test beweist nicht, dass ein gezielt freigegebenes
Bubblewrap-Programm auf dem Host ebenfalls scheitern würde.

Der ursprüngliche Auditfilter war zu eng: Er erfasste nur `apparmor="DENIED"`
oder `SECCOMP`, nicht alle AppArmor-Meldungen zur Namespace-Erzeugung. Für einen
gezielten Vergleich unmittelbar nach dem Test die Host-Kernelmeldungen der letzten
zwei Minuten nach `apparmor|userns|uid_map|unshare|bwrap|seccomp` durchsuchen.
Vor einer Host-Policyänderung muss die betroffene Regel konkret identifiziert werden.

## Bestätigter Hostbefund

Die vom Nutzer bereitgestellten Auditmeldungen des Hosttests um 23:39:44 belegen:

```text
apparmor="AUDIT" operation="userns_create" profile="unconfined"
info="Userns create - transitioning profile" target="unprivileged_userns"
execpath="/usr/bin/unshare"
apparmor="DENIED" operation="capable" profile="unprivileged_userns"
comm="unshare" capability=21 capname="sys_admin"
```

Damit ist die AppArmor-Ursache des fehlgeschlagenen Host-UID-Mappings bestätigt.
Die Verweigerung betrifft die Capability im neuen User-Namespace; sie begründet
keine Empfehlung, dem Entwicklungscontainer CAP_SYS_ADMIN zu geben.

Der Containerfehler bleibt davon getrennt: Dort scheitert bereits die
Namespace-Erzeugung unter `docker-default` und aktivem Seccomp. Eine Freigabe
für das Hostprogramm `/usr/bin/unshare` behebt diesen Containerpfad nicht.
Auch ein Hostprofil für `/usr/bin/bwrap` allein ist kein Nachweis, dass das
im Container laufende Bubblewrap unter seinem Containerprofil funktionieren wird.

Für eine Containerlösung sind ein ausdrücklich geprüftes AppArmor-Profil mit
User-Namespace-/Sandbox-Mount-Rechten und ein passendes Seccomp-Profil vorzubereiten.
Sie müssen die vorhandenen übrigen Beschränkungen erhalten und opt-in sein.
Die Hostinstallation eines AppArmor-Profils und ein Containerstart mit veränderten
Sicherheitsprofilen benötigen vor Ausführung die konkrete Freigabe gemäß AGENTS.md.
Keine globale Abschaltung des Userns-Schutzes, kein `--privileged`, kein pauschales
CAP_SYS_ADMIN und keine unconfined-Profile als Produktionslösung.

Abnahme nach einer freigegebenen Profilintegration: Namespace-Probe, realer
Sandbox-Smoke einschließlich Schreib-/Netzwerkgrenzen und echte Headless-Prozesse.
Erst danach kann ein separat autorisierter Modell-Smoke folgen. Der aktuelle
Status bleibt BLOCKED; die bestätigte Diagnose ersetzt diese Prüfungen nicht.

## Vorbereitete opt-in Profile

Die konkreten [Profile und Freigabeschritte](../../../../infra/security/README.md)
liegen unter `infra/security/`. Der Generator übernimmt den aktuellen Projektdienst
und erzeugt ein separates Compose-Override; die Standardkonfiguration wird nicht
verändert. Die Basis ist ein festgeschriebener Moby-Profiles-Quellstand mit Lizenz
und SHA-256-Nachweisen, kein Export des derzeit installierten Daemonprofils.

Früherer Vorprüfungsstand: sechs Policy-/Generatortests erfolgreich, AppArmor-Syntaxprüfung mit
Parser 4.1.0 im separaten Build und `--skip-kernel-load --skip-cache` erfolgreich,
Compose-Merge mit beiden security_opt-Einträgen erfolgreich. Keine Hostprofile geladen,
kein Container mit diesen Profilen gestartet. Reale Isolation unter den neuen
Profilen, mögliche procfs-Maskierungsblocker und Modellaufrufe bleiben ungeprüft.

## Aktualisierter Laufzeitstand vom 25. Oktober 2026

Das AppArmor-Profil ist nach Freigabe auf dem Testhost geladen. Mit den normalen
Docker-procfs-Maskierungen scheitert der Runner an `VFS: Mount too revealing`.
Ein separat freigegebener Vergleichstest nahm ausschließlich die Docker-Maskierungen
und Schreibschutz-Mounts unter `/proc` aus; sämtliche `/sys`-Maskierungen blieben
erhalten. Dabei wurde das private Runner-Home nach `/tmp/delivery-home` verlegt,
damit dessen Mountpunkt im privaten tmpfs angelegt werden kann.

Unter diesen Bedingungen bestanden alle 13 realen Smoke-Prüfungen, einschließlich
Schreibgrenzen, Netzwerksperre und Headless-Hilfe aller drei Harnesses. Details und
Image-ID stehen in der [Profil-Dokumentation](../../../../infra/security/README.md).
Es gab keine Modellaufrufe. Der Entwicklungscontainer und das Compose-Override
haben die procfs-Ausnahme nicht erhalten; deren Status bleibt BLOCKED.
