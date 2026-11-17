# Explizite Migration eines Altprojekts

Nur mit gesondertem Migrationsauftrag ausführen. Ein Updateauftrag erlaubt keine
Migration. Ziel ist eine belegte neue Copier-Basis **plus** erhaltene
Projektabweichungen, kein Kopieren des heutigen Entwicklungsroots ins Projekt.

## Herkunft und Zuständigkeiten vor jedem Schreiben

- Dieselben Werkzeug-, Git-Zustands- und Branchprüfungen wie beim Update anwenden:
  sauberer Worktree/Index, kein detached HEAD, kein fremder Git-Vorgang. Original-
  und Hauptbranch, Ausgangscommit, alten integrierten Templatecommit, neue Quelle,
  Zielrelease und dessen vollständigen Quellcommit protokollieren.
- Den tatsächlich integrierten **alten Templatecommit** aus Mergehistorie,
  ursprünglichem Generierungs-/Releasebeleg oder eindeutigem Projektprotokoll
  ermitteln. Erreichbarkeit und den alten Baum prüfen. Ein Remote gleichen Namens,
  ähnlicher Inhalt oder ein beliebiger gemeinsamer Vorfahr reichen nicht. Bei
  Mergeherkunft den integrierten Template-Elterncommit und seine Erreichbarkeit
  vom Projekt-Hauptbranch (`git merge-base --is-ancestor`) belegen; einen alten
  Quellcheckout anhand dieses Commits prüfen.
  `check-update.py legacy-base --project <projektroot> --old-commit <voller_hash>`
  prüft Werkzeug/Git-Zustand, Commitexistenz und Abstammung vom aktuellen HEAD.
  Dazu auf dem bestimmten Hauptbranch stehen. Das ist nur der Git-Nachweis;
  die fachliche Zuordnung zur tatsächlich integrierten Vorlage und der Abgleich
  mit dem alten Quellcheckout bleiben erforderlich.
- Fehlt der Beleg, **ohne Projektänderung stoppen**. Nutzer um verifizierbaren
  alten Stand und pfadweise Eigentumszuordnung bitten. Manuelle Zuordnung kann
  erst nach dokumentierter Klärung stattfinden; weder einen heutigen Stand als
  alte Basis ausgeben noch `.copier-answers.yml` von Hand erfinden.
- Neues stabiles Release explizit auswählen, auf vollständigen Commit auflösen,
  Pin/Templatevertrag und unverändertes Tag prüfen. Nicht automatisch das neueste
  Release migrieren. Kein `--trust` oder Legacy-Merge-Fallback.

## Drei Bäume außerhalb des Projekts vergleichen

1. Private temporäre Verzeichnisse **außerhalb** von Projekt und Quelle anlegen.
   Alten belegten Templatebaum aus genau dem alten Commit exportieren, etwa
   `git archive <old_template_commit>` im geprüften alten Quellcheckout. Nur
   geprüfte Archive entpacken; nie Git-Metadaten oder Secrets übertragen.
2. Mit dem vorhandenen Releasewerkzeug aus einem geprüften Entwicklercheckout
   eine **frische Generierung** des ausgewählten Releases herstellen:

   ```sh
   "$COPIER_PYTHON" /pfad/zum/entwicklercheckout/tools/template-release.py generate \
     --source <kanonische_quelle> --ref <release_tag> \
     --project-name <projektname> --output <neuer_temporaerer_pfad>
   ```

   Das Releasewerkzeug rendert mit Copier und prüft echte Herkunft und
   Dateiinventar; keinen zweiten Renderer implementieren. Den protokollierten
   Zielcommit mit `_source_commit` der generierten Antworten vergleichen. Bei
   Abweichung stoppen. Keine bloße Kopie von `template/`: Antworten müssen aus
   der **tatsächlichen Generierung** stammen. Der Entwicklercheckout gehört
   nicht ins Altprojekt. Ist das Werkzeug nicht verfügbar, als Blocker melden.
3. Drei Stände lesen: alter Templatebaum, Projekt bei Ausgangscommit, neue
   Generierung. Eine pfadweise Zuordnung dokumentieren: unverändert zentral,
   projektbesessen, lokal geändert/gelöscht, neu upstream, umbenannt, strittig.
   `git diff --no-index <alt> <projekt>` und `<alt> <neu>` unterstützen die
   Prüfung (Exitcode 1 bedeutet Unterschiede). Bei alter Rootvorlage explizit
   die ausgewählten Laufzeitpfade auf die neue Renderwurzel abbilden; alte
   Entwicklungspfade sind nicht pauschal Vorlagenbesitz.
4. Projektanpassungen als Abweichungen vom **alten** belegten Stand behandeln.
   Kompatible Änderungen auf den frischen Baum übertragen, überlappende Änderungen
   fachlich auflösen. Lokale Löschungen und ausführbare Modi berücksichtigen.
   Bei unklarer Eigentümerschaft anhalten und Nutzerentscheidung einholen.
   `openspec/`, `.agent-delivery/`, fachliche Dateien, `.env`, lokale Freigaben,
   projektspezifische Checks, `project/`, `project.mk` und Providerkonfiguration
   erhalten; aus ihrem Fehlen im frischen Render folgt **kein Löschauftrag**.
   Keine Verzeichnisse mit `rsync --delete`, pauschalem `cp` oder Reset ersetzen.

## Auf Migrationsbranch etablieren und Probeupdate prüfen

1. Vor Änderungen Hauptbranch nochmals gegen Ausgangscommit prüfen. Eigenen freien
   Branch `chore/template-migration[-N]` am Hauptbranch-Ausgangscommit erstellen.
   Bei Kollision keinen bestehenden Branch ersetzen.
2. Nur die zuvor zugeordneten Pfade aus der neuen Basis samt geprüften
   Projektabweichungen übertragen. Aus der echten Generierung die unveränderte
   `.copier-answers.yml` übernehmen und gemeinsam mit dem Ergebnis prüfen. Das
   behauptet keine frühere Copier-Nutzung: im Bericht festhalten, dass **jetzt**
   auf dieses Release migriert wurde. Quelle, Release, Quellcommit und Antworten
   müssen dem Render entsprechen. Alte Nutzdaten bleiben erhalten.
3. Gesamtdiff, Index, Konfliktmarker und `.rej` prüfen; neue Metadaten mit der
   temporären Generierung vergleichen. Ausgewählte Projektchecks ausführen.
   Nur geprüfte Pfade stagen. Erst nach Erfolg neue Basis plus Projektabweichungen
   lokal committen; Hooks nicht umgehen. Hauptbranch bis zur Freigabe unverändert.
4. **Vor Integration** in einem weiteren isolierten temporären Git-Repository
   aus dem Migrationscommit ein Probeupdate auf ein nachfolgendes Release prüfen.
   Ist kein nachfolgendes Release vorhanden, ein lokales Fixture-Quellrepository
   mit zwei Testtags verwenden; niemals Tags im echten Quellrepository erstellen.
   Nur in dieser Wegwerfkopie eine frische Generierung mit der Fixture-Quelladresse
   und denselben Antworten durchführen und dieselben Projektabweichungen
   übertragen. Keine Testmetadaten ins reale Projekt zurückkopieren.
   Das Probeupdate muss fachliche Inhalte, lokale Freigaben und Anpassungen
   erhalten sowie eine echte Templateänderung übernehmen oder Konflikte sichtbar
   machen. Keine blinde Wiederholung auf dasselbe Release als Lebenszyklusnachweis.
5. Scheitert Probeupdate oder ein erforderlicher Check, Migrationsbranch mit
   Befunden erhalten und nicht integrieren. Bei Erfolg unveränderten Hauptbranch,
   sauberen Status und genaue Metadaten prüfen, dann lokal per `--ff-only`
   integrieren und zum Originalbranch zurückkehren. Wiederaufnahme anhand des
   Protokolls, niemals Migration/Render blind erneut starten. Veränderten
   Hauptbranch oder unklare Teilübertragung als Blocker melden.

Bericht: Herkunftsbeleg und Pfadzuordnung, Renderrelease/-commit, übernommene
Projektabweichungen, Probeupdate- und Projektergebnisse, Branches/Commits und
verbleibende Hostschritte. Keine echten Projektmigrationen, Pushes,
Veröffentlichungen oder Containerneustarts ohne den jeweiligen Auftrag.

## Breaking layout migration to separate repositories

Before any changes, record an explicit reviewed mapping (never infer from a
filename): old verified source commit/release; new template source/commit/tag;
unchanged distribution or consciously selected switch; old core image to fixed
tools plus optional personal revision; old HOME volume name/target and UID/GID;
workspace/extra Git metadata; old Engine security mode to `sandbox` explicitly
(or separately authorized ordinary Compose); each legacy secret source to raw
secrets.env syntax and each duplicate-key resolution. Preserve original sources.

Use the existing legacy-base guard on a copy of the proven old basis, compare
three trees, and stage no generated metadata until the mapping is reviewed.
Project compose/Dockerfile/project.mk become project-owned. Materialize selected
components with their revision/hash lock, then validate configuration and inspect
changes. This operation never starts/recreates a container or deletes a volume.
Distribution, image/security/Home and runtime secret changes need their own
explicit decisions. A regular template update does not authorize this migration.
