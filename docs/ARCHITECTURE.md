# Architecture and delivery plan

**Decision, 22.12.2026:** Use one modular Django application, PostgreSQL, uv, Django Templates, locally served HTMX and CSS. Use Docker Compose on the club's VPS. No Node build required. T01 provides a sandbox foundation with Python 3.14.11, Django 5.2.20 LTS, PostgreSQL 18.7 and uv 0.14.0 with locked dependencies; see the [development guide](DEVELOPMENT.md). The sandbox is not a membership model. CI automation (T01b), the protected DEV proxy (T01c) and releases (T01d) remain planned.

## One club per installation

**Decision (27.12.2026):** Each installation manages one club. Other clubs run the same application with their own database and configuration. There is no tenant selector. The following describes the G01–G15 design; individual features may still be planned.

| Owner | Responsibility |
| --- | --- |
| Operator | Configure hosts, trusted origins, database and storage independently of the club name. Preserve environment isolation. |
| Club administrator | Manage one persistent profile (name, short name, optional logo), registration policy and, as features ship, fee schedules and other club rules. |
| Application | Enforce permissions and validation. Render the profile in navigation, titles and mail, with neutral branding before setup. |
| Reference package | Supply versioned synthetic examples for the reference club. Keep legacy file mappings separate from demo provisioning. |

On a fresh installation, require operator authorization before creating the first administrator. Review the profile and administrator together, then complete setup once. An existing database without a profile is an upgrade, not an invitation to register. Preserve its accounts and records; require an authorized administrator to finish configuration.

G05 provides a singleton `ClubProfile` with `name` and `short_name` and installation-state classification. Create a `fresh_marker=True` row only after one full initial Django migration, including auth, sessions, contenttypes and club through `0003`. It is fresh only while there are no accounts, people or departments. No row, including empty upgrades and partial installations, means existing; a named profile is configured. State never grants authorization. Rolling back the profile migration drops the profile table; back up first.

G06 renders the configured name in titles and login, the short name in navigation, and neutral branding without a configured profile. The internal `set_logo` function allows only a currently active administrator to set or remove a logo for a configured profile. It validates PNG or JPEG input up to 1 MiB and 1024 pixels per dimension, then stores and renders an inline PNG of at most 192 pixels per dimension. Reversing the logo migration loses the stored logo.

G08 provides the German-language Vereinsprofil at `/club/profile/` to active application administrators after configuration. Names and the optional logo are saved together: omitting a logo keeps the existing one, the removal checkbox removes it, and simultaneous replacement and removal is rejected. Invalid submissions leave no partial writes. A stale form returns HTTP 409; reload before editing again.

**G09:** Registration defaults to disabled, including for upgrades. An active application administrator may configure one exact ASCII DNS domain in Vereinsprofil for LOCAL, CI and DEV; clearing it disables registration. Policy changes invalidate pending codes, including when the same domain is later re-enabled. Captured confirmation mail uses the profile's full name, and confirmed accounts receive no roles. PROD signup remains blocked and no mail is delivered externally. See [GC05](TESTS.md#generic-club-acceptance).

G07 provides `/setup/`: fresh setup requires a session-bound reviewed draft and separate operator approval before creating one application administrator; an existing installation requires an active application administrator and creates no account. At most 32 active anonymous drafts are allowed; a review that exceeds capacity returns HTTP 429. Drafts expire after 15 minutes and expired drafts do not occupy active capacity. Expired drafts are removed on the next valid review; successful completion removes all drafts. A stale or incorrectly session-bound edit returns HTTP 409 without deleting a newer draft. There is no administrator recovery through this wizard. See the [operator steps](DEVELOPMENT.md#club-setup).

G11 supports explicit, atomic demo import into fresh LOCAL or protected DEV installations, and only isolated test databases in CI. PROD is excluded. Protected DEV requires HTTPS, a verified revision, secure cookies, disabled debug and a restricted proxy. Setup requires a separate demo review and operator approval, or an operator may use the trusted interactive shell. The `Demo-Daten` banner identifies the import. Only the administrator receives a password initially; the other seven accounts require an administrator to set one. LOCAL-only reset restores package member and department data and names in place, with strict provenance and assignment checks; it does not reopen setup or modify accounts, permissions, passwords, logo or registration. See [operator steps](DEVELOPMENT.md#demo-provisioning-g11).

**G12 decision (28.12.2026, user confirmed):** Local `make dev` starts noninteractively without `seed_local`, `demo_accounts` or automatic data, preserving existing data. Fresh users choose normal setup or separately approved demo setup at `/setup/`, or an operator explicitly imports demo version `1`. The T02 Sample set is not automatic; there is no data takeover. The separate legacy `make dev-reset` and `make dev-password` retain their existing semantics and are not G11 commands.

G16 and G17 are implemented. The user confirmed on 31.12.2026 that there is no productive deployment. See the [acceptance cases](TESTS.md#generic-club-acceptance).

### Synthetic reference package

G10 provides `sandbox.demo_package.reference_package("1")`, a read-only snapshot with a stable demo key and the exact version string `1`. Unknown versions raise `ValueError` rather than selecting another version. Publish changed examples under a new version and include only shipped features.

`config/club/profiles/reference.py` holds the demo snapshot, name and prefix. The loader imports the profile only when a package is requested. The key stays stable for existing installations.

The snapshot contains the reference club names and crest, the [seven departments](RULES.md), eight single-role account descriptions using the [reserved addresses](DEVELOPMENT.md#local-synthetic-account) and four fictional T03 members. Import sets the crest as the profile logo. Only Volleyball is released to the board and assigned to the department account in this example. Member `001` has two concurrent affiliations, `002` exits the club, `003` rejoins after a gap and `004` changes departments without leaving the club. Accounts are separate from members. No passwords, registration domain, fee rules or legacy mappings are included.

Reading the package neither provisions a database nor sends mail. It does not change the local seed or make these examples defaults. G11 provides the separate import and reset safeguards; G12 defines startup behavior above.

## T02 access boundaries

T02 adds session authentication to the sandbox foundation, not a membership application. Active users receive roles through Django groups. `/overview/` lists and filters only their own recognised roles; direct requests for unassigned or unknown role details return 404. The non-production `/samples/` view has no navigation menu entry and requires `view_samples`, granted only by `administrator`.

`config/access.py` defines these role/action pairs: `administrator` (`manage_accounts`, `view_samples`), `membership` (`view_members`, `edit_members`), `treasurer` (`view_fees`), `board` (`view_released_lists`), `department` (`view_assigned_roster`), `preview` (`preview_fees`), `importer` (`upload_import`) and `exporter` (`export`). These action names are not enforcement of future member, fee, import or export operations; each future operation must enforce its own access boundaries.

T02a account management is available at `/accounts/`; external addresses require an administrator. New email logins are normalized to lowercase ASCII and immutable: an address change requires a new account and a fresh access check. The account and signup forms apply configured password validators. Non-production signup verifies an exact club-domain address with a random, 15-minute code in the original browser session, with five failed valid-form attempts; it grants no roles. Mail is fake and in-memory only. Signup is unavailable during fresh setup and disabled in production pending mail authorization and delivery throttling.

The read-only roster projection in `config/club/models.py` is separate from accounts and is not the T03 membership model. Administrators and membership managers see all departments, board users only departments released to the board, and department heads only assigned departments. List, search and detail use that scope; roster exports are not provided. See the [access rules](RULES.md) and [synthetic local setup](DEVELOPMENT.md#local-synthetic-account).

## T03 membership scope

T03 covers member lists, search, details, admission, corrections, exits and department history, including member numbers and configurable note fields. Administrators have read access and manage fields; membership users edit members. Restricted access requires both membership and treasurer roles. The T02a roster projection remains separate from the T03 membership model.

## T04 contract scope

The [implemented T04 contract scope](MEMBERS.md#t04-contracts) separates dated individual or family member roles from the contract payer and payer-specific mandate evidence. Membership maintains contracts; treasury reads only necessary membership assignment and manages payer and evidence; administrators alone toggle optional department scopes. Scope intervals are inclusive and a member can have at most one contract per scope on any date. Department scopes default off and cannot be disabled after a department contract exists. Unknown roles require review. Payer changes end the previous assignment the day before the switch and do not transfer evidence.

T04 creates no automatic fees and includes no fee rules. See the [T04 test mapping](TESTS.md#t04-contract-test-mapping) for the corresponding test names.

IBAN and account data are outside T04. Protected IBAN handling is a separate prerequisite for payment import or SEPA; evidence alone is not authority to debit.

## T05 fee scope

The [decision confirmed on 29.12.2026](RULES.md) restricts tariff management at `/fees/` and explicit assignment at `/contracts/<pk>/fees/` to treasury. Each tariff version records its source, annual and late dates, and two explicit euro amounts. There are no club-specific defaults. A unique constraint prevents a second assignment for the same contract year. Exception writes lock the contract before checking for overlapping dates.

An explicitly requested annual calculation is read-only. Confirm existing membership or the actual entry date, prior coverage through a date or none, and resolved transitions. Use the annual date or a later entry date as the effective date; the later amount applies from the late date inclusive. Unknown or partial coverage and unknown family roles require review, not inferred values.

Contract exceptions have bounded inclusive dates and a reason; they cannot overlap. Waiver and honorary exceptions yield zero, reduction specifies a fixed final amount, and deferral retains the amount while blocking collection. T05 does not automate age changes, create charges, collect fees or provide a batch preview. Later preview and release workflows are separate.

### T05a collection planning

**Implemented decision, 30.12.2026 (user confirmed):** Treasury manages a `second_date` per year at `/fees/collections/`; December 1 is only a suggestion and requires explicit selection, while the annual date comes from the tariff. Other payment methods require explicit annual enablement, default off, and apply per contract year. At `/fees/collections/<assignment.pk>/`, a manual date replaces that year's scheduled date and may cross calendar years. Require confirmed coverage and transitions, a positive amount and a mandate valid on the selected date. Entries after the second date remain in a separate follow-up section even after a manual date is set. Calendar dates are provisional; coverage and transition confirmations are not persisted.

Planning management is not authorization. T05a excludes actual collection, transmission, release and IBAN handling. Rolling back `0010_collection_schedule` loses planning data; see [migration guidance](DEVELOPMENT.md#demo-provisioning-g11).

### T05b vouchers

**Confirmed design, 30.12.2026:** Treasury alone uses `/fees/vouchers/`. Programmes require explicit activation and configured issuer, fixed value, eligibility rules, instructions, submission route, expiry and deadline; both dates are inclusive local dates. Voucher codes and submission references are stored as programme-specific fingerprints; retain both originals externally, outside the application. Codes are case-sensitive and surrounding whitespace is stripped. Code fingerprints are unique within a programme; submission-reference fingerprints have no such uniqueness constraint. Confirm each credit for a member and contract year, apply it after exceptions and send excess to review. Unconfirmed vouchers do not reduce fees. Track manual submission, reimbursement and rejection separately, without automatic reversal. No programme is active by default.

The `0011_vouchers` migration requires backup and rollback precautions; see [migration guidance](DEVELOPMENT.md#demo-provisioning-g11).

## Environments

| Environment | Purpose and revision | Isolation and access |
|---|---|---|
| Local (`club-local`) | Work on a feature branch. `make dev` starts noninteractively without automatic sample or demo data. | Loopback only; no host database port. Existing data is preserved; reset known synthetic rows only on explicit request. |
| CI (`club-ci-<run>-<attempt>`) | Build and test a proposed merge or a manually selected commit on a fresh GitHub-hosted runner. | Temporary PostgreSQL, files and credentials per run. Remove containers, networks and volumes even after failure. |
| Remote DEV (`club-dev`) | Test a green `develop` revision with synthetic data. Show `DEV` and the commit SHA in a persistent banner. | Example `https://dev.club.example.org` on an isolated test host. Restricted testers, separate accounts, no debug output. |
| Production (`club-prod`) | Run an explicitly released, tested `main` image on the club VPS, for example at `https://club.example.org`. | Only environment with live data. HTTPS reverse proxy, no debug or source mounts, independent backups and restricted operator access. |

Remote project names in the table are defaults and URLs are reference examples. For DEV and production, use the [remote configuration](DEVELOPMENT.md#remote-configuration-and-storage): `<project-prefix>-dev` or `<project-prefix>-prod`, database and role `<db-prefix>_<env>`. Both prefixes default to `club`.

LOCAL displays `DEV · Lokale Entwicklung · Nur Testdaten`; CI displays `DEV · Nur Testdaten`; remote DEV displays `DEV · Nur Testdaten` and the revision. A demo profile shows `Demo-Daten` only when there is no environment header.

**G16 decision, 31.12.2026 (user confirmed):** Local and CI use fixed `club` identities. Remote project and database prefixes are independently configurable and default to `club`. There are no old-name aliases and no automatic data or volume migration or deletion. Operators must rename environment and secret references and verify the intended identities before use; see [operator guidance](DEVELOPMENT.md#remote-configuration-and-storage).

### One build definition, separate stacks

- One [multi-stage Dockerfile](https://docs.docker.com/build/building/multi-stage/) shares the locked runtime dependencies. Development and test targets add their own tools. Remote DEV and production use the same minimal non-root runtime target. Keep secrets, local environments, examples, exports and database dumps out of the build context.
- Use `compose.yaml` plus exactly one explicit override: `compose.local.yaml`, `compose.ci.yaml`, `compose.dev.yaml` or `compose.prod.yaml`. Project names are `club-local` or `club-smoke-<digits>-<digits>` for local, `club-ci-<digits>-<digits>` for CI, `club-dev` by default for DEV and `club-prod` by default for production. `club-check-<env>-<digits>` names are test-only, not deployments. Validate the [merged configuration](https://docs.docker.com/compose/how-tos/multiple-compose-files/merge/) for each environment.
- Each [Compose project](https://docs.docker.com/compose/how-tos/project-name/) owns its PostgreSQL instance, database role, volumes, private network, file storage and job state. No shared external volumes, host paths, fixed container names or Docker socket mounts. Do not publish database ports. Project names avoid collisions; they are not a security boundary.
- Keep Django settings, secrets, allowed hosts, CSRF origins and host-only session cookies separate. Reject missing or inconsistent settings before migrations, resets or jobs. Production must reject development settings, sample seeding and reset commands. Never copy production backups, member records or access credentials into DEV or CI.
- PostgreSQL uses `network_mode: none` and a Unix socket with target role `club_{env}` for local and CI, and `<db-prefix>_{env}` for DEV and production. Local and CI use disposable socket trust and `CREATEDB`; DEV and production use SCRAM and separate per-project secrets. Local and CI generate signing keys; DEV and production require distinct generated signing keys of at least 50 characters and database passwords of at least 32 characters, without whitespace, read through `/run/secrets` rather than hardcoded.
- A networkless preflight runs Django's runtime checks before PostgreSQL starts, enforced by `depends_on`. The web network is an internal isolated bridge; PostgreSQL has no TCP network. Only the local nginx loopback gateway attaches to ingress. It removes its default route and applies a default-deny output policy before dropping privileges. Only loopback, replies and the web upstream are allowed. Remote variants use the Gunicorn runtime target without host ports; production excludes sandbox commands. ENV02 probes use only disposable stacks, synthetic data and in-memory email. No bank submission in any environment.
- In disposable DEV and production test projects, migrations run as a separate explicit one-shot before Gunicorn starts. The runtime requires `migrate --check`; readiness checks database access and the HTTP redirect. These test profiles are not deployments.

## From a change to a release

1. **Develop locally.** Commit directly to `develop` or use a short-lived branch with a PR to `develop`. Follow the [commit policy](GUIDELINES.md#commit-messages) on every branch. Never commit or push directly to `main`.
2. **Check the change.** The **G17 implementation** runs full CI on pull requests targeting `develop` or `main` for `opened`, `synchronize`, `reopened`, `ready_for_review` and `edited`, including Dependabot, and on `workflow_dispatch`. The `edited` action revalidates the PR title and base target. PR runs test the proposed merge; manual dispatch starts a fresh independent `manual-check` on the checked-out HEAD. There is no automatic push CI. PR concurrency supersedes earlier runs by PR number. Use read-only repository permissions, pinned actions and no deployment credentials. Never execute PR code in a privileged workflow or on the club VPS.
3. **Run the same checks locally and in CI.** The T01b contract defines `make check` as `check-repo`, `test-environments` and `test-local-stack`: repository checks plus an isolated locked-image build, fresh PostgreSQL, runtime readiness and upgrade, migration drift, type checks, pytest branch coverage in logs and Playwright. Cleanup traps must remove disposable resources on failure; empty or skipped suites must fail. The GitHub quality job runs `make check` with read-only permissions. Metadata checks the same-repository `develop` → `main` source and `ci-gate` requires successful prerequisite jobs. Independent server-side enforcement remains T01c. See the [test contract](TESTS.md).
4. **Open the PR and test the candidate.** Open or update one cumulative `develop` → `main` PR immediately after pushing checked changes. After a successful independent check of the selected `develop` commit, an operator explicitly selects that tested image for the protected DEV URL. The tester checks the displayed revision, tries the affected workflows and records the result against the full commit ID. A changed candidate needs fresh acceptance. No automatic deployment from a push or PR.
5. **Promote through a PR.** Merge only after acceptance. Require the current merge result to pass again. Check both source branch and source repository; fail the gate for any other source, including a fork named `develop`. A merge changes the release candidate, not the live system.
6. **Release separately.** After a successful independent manual CI run on the checked-out `main` commit, record the commit, tested runtime image digest and migration plan. Verify the source tree matches the accepted candidate; re-test discrepancies before application release. An authorised operator selects the immutable tested image, checks a recoverable encrypted backup, applies migrations once and checks readiness. Do not rebuild on the VPS or follow a moving tag. If startup fails, halt rollout. Revert to the previous digest only with a compatible schema; otherwise follow the rehearsed recovery plan. Test recovery on an isolated synthetic copy, never against live data.

**Documentation exception, 26.12.2026:** The separate `.github/workflows/docs.yml` workflow builds the Zensical site from `main` after merge, then publishes only its `site/` artifact. The build job has read-only permissions; only a separate deploy job can publish. It has no application credentials or production data. GitHub Pages is public; every Markdown file under the Zensical `docs_dir` is published regardless of navigation.

**GitHub administration:** Read-only GitHub API inspection confirmed that the `main` rules require a PR and `ci-gate`; an actual denial has not been tested. Follow the [administrator checklist](DEVELOPMENT.md#github-administrator-setup) and verify enforcement separately. Keep normal pushes to `develop` enabled. The gate must fail if either prerequisite job is missing, skipped, cancelled or failed. Avoid path filters that omit it. Do not make a private repository public to enable checks.

**Handover:** The club controls hosting, DNS, repository, image storage and recovery access. Document how a second authorised operator can start DEV, identify the accepted revision, restore service and rotate credentials without a maintainer's personal machine. Keep credentials outside the repository and handover notes.

## Abhängigkeiten

- Django-Views prüfen die Sitzung, parsen Formulare und rendern HTML. Geschäftsregeln liegen in separat aufrufbaren Python-Funktionen. Keine Berechnung in Templates oder versteckten Model-Signalen.
- Anwendungsfälle erhalten Akteur, fachliche Eingaben und expliziten Stichtag. Sie prüfen Rechte, kapseln Transaktionen und liefern strukturierte Ergebnisse sowie Fehlercodes. Eine spätere API könnte diese Funktionen verwenden. Heute keine API-Routen oder zusätzlichen Abstraktionsschichten dafür.
- Person, Mitgliedschaft, zeitliche Abteilungszuordnung, Familie, Zahler und Mandat getrennt modellieren. Gleiche IBAN oder Adresse beweist keine Familienbeziehung. Tarifversion und Abrechnungszeitraum nachvollziehbar halten.
- Import in zwei Schritten. Zuerst normalisieren, prüfen und Differenzen zeigen. Danach exakt die geprüfte Eingabe atomar übernehmen. Externe IDs als Text bewahren. Keine Zusammenführung bloß nach Namen. Wiederholte Spalten für Abteilungen und Tarife verlustfrei zuordnen. Unbekannte Zuordnungen melden.
- Implemented T06 narrows this import to the [user-confirmed neutral member mapping](MEMBERS.md#t06-import), not tariff import. Confirmation requires the same file, source, cutover date and mapping in the original session within 15 minutes; the file and payment data are not stored. Source and UID uniquely identify import records; exact replays are no-ops and changes conflict. Preview does not authorize partial import. Implementation does not establish production acceptance; use synthetic input in development and testing.
- Beiträge in Eurocent oder Decimal, kein Float. Stichtage in Europe/Berlin. Ein Beitrag gehört zu Mitgliedschaft oder Familienvertrag, Beitragsart und Zeitraum. Separater Zahlerwechsel erzeugt keinen zweiten Beitrag.
- Vorschau ohne Reservierung. Bei Freigabe Rechte und Datenstand erneut prüfen. Pro fachlichem Beitrag eine eindeutige Exportzuordnung in PostgreSQL erzwingen. Parallelaufrufe und überlappende Läufe absichern. Validierung und Speicherung des unveränderlichen XML mit Exportreferenz atomar abschließen. Wiederholter Download liefert dieselben Bytes. Ein Export ist kein Zahlungsnachweis.
- SEPA Core Direct Debit pain.008. Version anhand der Bankvorgaben wählen. Offizielle Schemaquelle, Versionsstand und Prüfsumme dokumentieren. Offline gegen lokales XSD und zusätzliche Profilregeln prüfen. IDs, Anzahl und Summe je Gruppe und Datei prüfen. Nie an eine Bank übertragen.
- Sitzungsanmeldung, CSRF, sparsame Rechte, geschützte Downloads ohne öffentliche URLs, maskierte Kontodaten und minimales Ereignisprotokoll. Verschlüsselte Backups, Wiederherstellung und Löschkonzept einschließlich XML vor Produktivbetrieb testen.

## Bedienung

Startansicht mit Suche, zuletzt relevanten Arbeitsvorgängen und konkreten Prüffällen. Desktop mit kompakter Seitennavigation, mobil mit einklappbarem Menü. Tabellen mit sortierbaren Spalten, sichtbaren Filterchips, Trefferzahl und verständlichem Leerzustand. Beim Zurückkehren Filter und Seite erhalten. Keine Bankdaten in Such-URLs.

Mitgliedsprofil mit Stammdaten, Abteilungen, Familie, Beiträgen und separat geschützten Mandaten. Änderungen mit klaren Feldfehlern und Schutz vor ungespeichertem Verlassen. Exportweg über Auswahl, Vorschau, Prüfung und Download. Zeige Anzahl Personen, Lastschriften, Ausschlüsse und Summe getrennt. Tastaturbedienung, sichtbarer Fokus, Kontraste, Text statt reiner Farbcodes. Formate TT.MM.JJJJ und 1.234,56 €.
