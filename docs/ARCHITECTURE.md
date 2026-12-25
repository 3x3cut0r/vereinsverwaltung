# Architecture and delivery plan

**Decision, 22.12.2026:** Use one modular Django application, PostgreSQL, uv, Django Templates, locally served HTMX and CSS. Use Docker Compose on the club's VPS. No Node build required. T01 defines a local-only foundation with Python 3.14.11, Django 5.2.20 LTS, PostgreSQL 18.7 and uv 0.14.0 with locked dependencies; see the [development guide](DEVELOPMENT.md). The sandbox is not a membership model or an authenticated application. Application CI and remote and production deployment remain planned.

## Environments

| Environment | Purpose and revision | Isolation and access |
|---|---|---|
| Local (`tsv-local`) | Work on a feature branch. `make dev` starts the local stack with labelled synthetic `sandbox` samples. | Loopback only; no host database port. Reset known synthetic rows only on explicit request. |
| CI (`tsv-ci-<run>-<attempt>`) | Build and test a push or proposed merge on a fresh GitHub-hosted runner. | Temporary PostgreSQL, files and credentials per run. Remove containers, networks and volumes even after failure. |
| Remote DEV (`tsv-dev`) | Test a green `develop` revision with synthetic data. Show `DEV` and the commit SHA in a persistent banner. | Proposed `https://dev.vereinsverwaltung.tsv-aschach.de` on an isolated test host. Restricted testers, separate accounts, no debug output. |
| Production (`tsv-prod`) | Run an explicitly released, tested `main` image on the club VPS at `https://vereinsverwaltung.tsv-aschach.de`. | Only environment with live data. HTTPS reverse proxy, no debug or source mounts, independent backups and restricted operator access. |

### One build definition, separate stacks

- One [multi-stage Dockerfile](https://docs.docker.com/build/building/multi-stage/) shares the locked runtime dependencies. Development and test targets add their own tools. Remote DEV and production use the same minimal non-root runtime target. Keep secrets, local environments, examples, exports and database dumps out of the build context.
- Plan a shared `compose.yaml` plus exactly one explicit override: `compose.local.yaml`, `compose.ci.yaml`, `compose.dev.yaml` or `compose.prod.yaml`. Keep mounts, ports and debug settings out of the base. Validate the [merged configuration](https://docs.docker.com/compose/how-tos/multiple-compose-files/merge/) for each target. No default production target.
- Each [Compose project](https://docs.docker.com/compose/how-tos/project-name/) owns its PostgreSQL instance, database role, volumes, private network, file storage and job state. No shared external volumes, host paths, fixed container names or Docker socket mounts. Do not publish database ports. Project names avoid collisions; they are not a security boundary.
- Keep Django settings, secrets, allowed hosts, CSRF origins and host-only session cookies separate. Reject missing or inconsistent settings before migrations, resets or jobs. Production must reject development settings, sample seeding and reset commands. Never copy production backups, member records or access credentials into DEV or CI.
- In all non-production environments, use synthetic fixtures, capture email locally and deny live integrations at both application and network level. Exercise scheduled tasks against local test data only. Mark generated test files clearly and isolate them from real downloads. No bank submission in any environment.

## From a change to a release

1. **Develop locally.** Commit directly to `develop` or use a short-lived branch with a PR to `develop`. Follow the [commit policy](GUIDELINES.md#commit-messages) on every branch. Never commit or push directly to `main`.
2. **Check the change.** Run GitHub Actions on pushes and [pull requests](https://docs.github.com/en/actions/using-workflows/events-that-trigger-workflows#pull_request) targeting `develop` or `main`, including Dependabot. Test the proposed merge, not just the head branch. Use read-only repository permissions, pinned actions and no deployment credentials. Never execute PR code in a privileged workflow or on the club VPS.
3. **Run the same checks locally and in CI.** `make check` checks repository files, Python code, tooling tests and the documentation build. T01b will extend it to build the locked application, start the runtime with fresh PostgreSQL, wait for readiness, migrate, verify HTTP and database access, run Django checks, migration drift and upgrade tests, integration tests, Playwright and coverage. CI must clean up even on failure. See the [test contract](TESTS.md).
4. **Try the feature.** After a successful `develop` build, an operator explicitly selects that tested image for the protected DEV URL. The tester checks the displayed revision, tries the affected workflows and records the result against the full commit ID. A changed candidate needs fresh acceptance. No automatic deployment from a push or PR.
5. **Promote through a PR.** Open `develop` → `main` only after acceptance. Require the current merge result to pass again. Check both source branch and source repository; fail the gate for any other source, including a fork named `develop`. A merge changes the release candidate, not the live system.
6. **Release separately.** After green `main` CI, record the commit, tested runtime image digest and migration plan. Verify the source tree matches the accepted candidate; re-test discrepancies before application release. An authorised operator selects the immutable tested image, checks a recoverable encrypted backup, applies migrations once and checks readiness. Do not rebuild on the VPS or follow a moving tag. If startup fails, halt rollout. Revert to the previous digest only with a compatible schema; otherwise follow the rehearsed recovery plan. Test recovery on an isolated synthetic copy, never against live data.

**Documentation exception, 26.12.2026:** The separate `.github/workflows/docs.yml` workflow builds the Zensical site from `main` after merge, then publishes only its `site/` artifact. The build job has read-only permissions; only a separate deploy job can publish. It has no application credentials or production data. GitHub Pages is public; every Markdown file under the Zensical `docs_dir` is published regardless of navigation.

**GitHub administration:** Bootstrap `develop` from the agreed `main` baseline. Follow the [administrator checklist](DEVELOPMENT.md#github-administrator-setup) to require PRs and a current `ci-gate` on `main` only. Keep normal pushes to `develop` enabled. The gate must fail if either prerequisite job is missing, skipped, cancelled or failed. Avoid path filters that omit it. Verify enforcement and plan support for a private repository; do not make it public to enable checks.

**Handover:** The club controls hosting, DNS, repository, image storage and recovery access. Document how a second authorised operator can start DEV, identify the accepted revision, restore service and rotate credentials without a maintainer's personal machine. Keep credentials outside the repository and handover notes.

## Abhängigkeiten

- Django-Views prüfen die Sitzung, parsen Formulare und rendern HTML. Geschäftsregeln liegen in separat aufrufbaren Python-Funktionen. Keine Berechnung in Templates oder versteckten Model-Signalen.
- Anwendungsfälle erhalten Akteur, fachliche Eingaben und expliziten Stichtag. Sie prüfen Rechte, kapseln Transaktionen und liefern strukturierte Ergebnisse sowie Fehlercodes. Eine spätere API könnte diese Funktionen verwenden. Heute keine API-Routen oder zusätzlichen Abstraktionsschichten dafür.
- Person, Mitgliedschaft, zeitliche Abteilungszuordnung, Familie, Zahler und Mandat getrennt modellieren. Gleiche IBAN oder Adresse beweist keine Familienbeziehung. Tarifversion und Abrechnungszeitraum nachvollziehbar halten.
- Import in zwei Schritten. Zuerst normalisieren, prüfen und Differenzen zeigen. Danach exakt die geprüfte Eingabe atomar übernehmen. Externe IDs als Text bewahren. Keine Zusammenführung bloß nach Namen. Wiederholte Spalten für Abteilungen und Tarife verlustfrei zuordnen. Unbekannte Zuordnungen melden.
- Beiträge in Eurocent oder Decimal, kein Float. Stichtage in Europe/Berlin. Ein Beitrag gehört zu Mitgliedschaft oder Familienvertrag, Beitragsart und Zeitraum. Separater Zahlerwechsel erzeugt keinen zweiten Beitrag.
- Vorschau ohne Reservierung. Bei Freigabe Rechte und Datenstand erneut prüfen. Pro fachlichem Beitrag eine eindeutige Exportzuordnung in PostgreSQL erzwingen. Parallelaufrufe und überlappende Läufe absichern. Validierung und Speicherung des unveränderlichen XML mit Exportreferenz atomar abschließen. Wiederholter Download liefert dieselben Bytes. Ein Export ist kein Zahlungsnachweis.
- SEPA Core Direct Debit pain.008. Version anhand der Bankvorgaben wählen. Offizielle Schemaquelle, Versionsstand und Prüfsumme dokumentieren. Offline gegen lokales XSD und zusätzliche Profilregeln prüfen. IDs, Anzahl und Summe je Gruppe und Datei prüfen. Nie an eine Bank übertragen.
- Sitzungsanmeldung, CSRF, sparsame Rechte, geschützte Downloads ohne öffentliche URLs, maskierte Kontodaten und minimales Ereignisprotokoll. Verschlüsselte Backups, Wiederherstellung und Löschkonzept einschließlich XML vor Produktivbetrieb testen.

## Bedienung

Startansicht mit Suche, zuletzt relevanten Arbeitsvorgängen und konkreten Prüffällen. Desktop mit kompakter Seitennavigation, mobil mit einklappbarem Menü. Tabellen mit sortierbaren Spalten, sichtbaren Filterchips, Trefferzahl und verständlichem Leerzustand. Beim Zurückkehren Filter und Seite erhalten. Keine Bankdaten in Such-URLs.

Mitgliedsprofil mit Stammdaten, Abteilungen, Familie, Beiträgen und separat geschützten Mandaten. Änderungen mit klaren Feldfehlern und Schutz vor ungespeichertem Verlassen. Exportweg über Auswahl, Vorschau, Prüfung und Download. Zeige Anzahl Personen, Lastschriften, Ausschlüsse und Summe getrennt. Tastaturbedienung, sichtbarer Fokus, Kontraste, Text statt reiner Farbcodes. Formate TT.MM.JJJJ und 1.234,56 €.
