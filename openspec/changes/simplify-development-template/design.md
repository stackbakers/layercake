# Design

## Context

Heute verweist Compose auf einen Build-Service aus .vendor/tools. Der zugehörige npm-Installer setzt feste Versionen und erlaubt nur bestimmte Extras. Der Starter liest zusätzlich .devenv.json, Optionen für interaktive Sitzungen und einen Komponenten-Lock. Der aktuelle Template-Updater schützt diese Dateien ausdrücklich. Ein kompatibler Übergang braucht deshalb auch Änderungen am Updater.

## Goals / Non-Goals

Die täglichen Änderungen eines Projekts sollen anhand von Compose und Dockerfile verständlich sein. Gegenstand der ersten Lieferung ist das öffentliche Template. Die Neuerzeugung des Maintainers erfolgt separat. Das bisherige Home mit absoluten Links ist keine Grundlage für die Abnahme.

## Decisions

1. Copier erzeugt zwei projektbesessene Einstiegspunkte. Compose erweitert eine gemeinsame Service-Definition im Template-Verzeichnis. Das Projekt-Dockerfile baut auf der gewählten Debian- oder Alpine-Basis auf. Gemeinsame Vorgaben liegen gesammelt im Template-Verzeichnis. Native zusätzliche Build-Kontexte erlauben weitere Dockerfiles oder vorbereitete Images, ohne Komponentenmanifest oder Import-CLI.
2. Das kleine Makefile ruft Compose auf. Ein Host-Helfer ermittelt UID/GID, SSH-Socket und optional Display, X11-Socket und Cookie für den aktuellen Benutzer. Ein Container-Einstieg initialisiert nur fehlende Home-Vorgaben und kann einen ausdrücklich eingebundenen User-Hook aufrufen. Dies sind die einzigen allgemeinen Laufzeit-Helfer. Lokale Werte und secrets.env sind Git-ignoriert. VS Code referenziert denselben Service. Die Desktop-Anbindung bleibt auf Linux mit X11 oder XWayland beschränkt.
3. Der Dev-Service bleibt für wiederholtes Exec erreichbar. Der Terminal-Einstieg verbindet per tmux mit einer benannten Sitzung und aktualisiert die Sitzungsumgebung beim Attach. Bash ist Vorgabe, die Installation einer anderen Shell erfolgt im Dockerfile und die Auswahl in Compose. Die bereitgestellte tmux-Konfiguration bindet beide X-Selektionen ein.
4. Installationsanweisungen und Paketmanager bleiben Sache des Projekts. Beispiele zeigen Codex, Claude, OpenCode und DSH getrennt vom erzeugten Standardprojekt. Der normale Build nutzt den Cache. Beim Rebuild werden die Basis aktualisiert und die beteiligten Installationsstufen erneut ausgeführt. OpenSpec-IDs stehen in Compose. Explizite Make-Ziele nutzen die unterstützte OpenSpec-CLI für Einrichtung, erweiterten Workflow-Umfang und Aktualisierung.
5. Der VM-Skill erhält Docker-CLI, Compose und expliziten Zugang zum lokalen Docker-Daemon. KVM, TUN und NET_ADMIN gehören zum VM-Container. Das Template übernimmt Skill und relevante Historie aus agent-skills. Commit, Delegation, agentenspezifische Reviewer und Telegram bleiben extern. Bestehende Repositories und ihre Refs werden erhalten.
6. Copier-Metadaten tragen Quelle und Basisrelease. Der Update-Skill ermittelt das neueste stabile SemVer-Tag, rendert auf einem separaten Branch und integriert nach Konfliktprüfung und Tests lokal. Ein bereits aktuelles Projekt benötigt keinen Updatecommit. Eigene Dateien werden nur bei einem notwendigen Vertragswechsel gezielt migriert.

## Risks / Trade-offs

- Bewegliche Agent-Versionen können distroabhängig ausfallen. Installierte Versionen dokumentieren und Beispiele bis zum interaktiven Start prüfen.
- Ein weitergereichter Docker-Socket ermöglicht Hostzugriff. Anbindung für VM-Nutzung explizit konfigurieren. X11 mit passendem Cookie prüfen und keine globale Freigabe des Displays voraussetzen.
- Docker-Caches und Compose-Profile können fehlende oder veraltete Build-Abhängigkeiten verbergen. Frische Checkouts und einen zweiten Rebuild mit geänderter Paketquelle auf Compose 5.0.0 prüfen.

## Migration Plan

Den Übergang vom letzten stabilen Vertrag an einem abgeleiteten Testprojekt mit eigenen Paketen und Mounts prüfen. Alte Installationsanweisungen und Integrationserweiterungen vor Entfernung aus dem Lock-/Vendor-Layout den neuen Projektdateien zuordnen. Bei mehrdeutiger Zuordnung auf dem Updatebranch anhalten. Bis zur Integration bleibt die alte Version nutzbar. Nach Integration lässt sich der Updatecommit bei Bedarf gezielt zurücknehmen. Template-Release nach Abschluss der Abnahme markieren.
