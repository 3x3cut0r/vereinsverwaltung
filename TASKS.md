# Arbeitsplan

Stand 21.12.2026 · Planungspaket. Keine Anwendung implementiert. Die IDs verweisen auf docs/TESTS.md. Jede Zeile umfasst ihre automatisierten Tests. Bei Teilfortschritt den Rest offen lassen.

- [ ] **T00 · Referenzanalyse** – docs/DEMO.md vervollständigen. Jede Zeile hat Quelle, Zielfunktion und Test. Bei fehlendem Zugang Versuch protokollieren und unbestätigte Punkte offen lassen. T01 darf nach dem Versuch starten.
  - **Partial:** [Public login and manual crosswalk](docs/DEMO.md) documented. Internal screens, actual field requirements, permissions and demo limits still need a controlled read-only session. No implementation started.
  - **Additional acceptance coverage** ([test contract](docs/TESTS.md)): T02 A03 (also check at each protected action); T03 M04–M05; T04 F03; T05 B06; T06 I04; T07 P03–P04; T08/T09 X07. Planned only.
- [ ] **T01 · Grundlage** – Leeres Django-Projekt, uv-Lockfile, PostgreSQL, Dockerfile, Compose, lokales Beispiel für Umgebungsvariablen ohne Secrets. CI und Dependabot abgleichen. Nach sauberem Checkout starten, migrieren und prüfen. A01.
- [ ] **T02 · Zugang und UI** – Nach T01 Rollen, Anmeldung, Abmeldung, geschützte Navigation, responsive Grundansicht, Fehlerseiten. A02, U01.
- [ ] **T02a · Accounts and lists** – After T02, admin-managed accounts, email-confirmed club-domain registration, role assignments and department-scoped read-only lists. Keep exports separate. [Access matrix](docs/RULES.md). A04–A05.
- [ ] **T03 · Mitglieder** – Nach T02 Liste, Suche, Detailansicht, Aufnahme, Korrektur, Austritt und Abteilungsverlauf. M01–M03, U01.
  - Allocate sequential numbers, configure custom fields and record re-entry intervals. Preserve ambiguous legacy notes for review in T06. M06, I05.
- [ ] **T04 · Familien und Mandate** – Nach T03 Zahler unabhängig von Mitgliedern, Familienhistorie, Mandatswechsel, gesonderte Rechte. F01, F02, A02.
  - Record dated family roles separately from payer links. Review unknown roles at import (T06). F04.
- [ ] **T05 · Beiträge** – Nach T04 versionierte Tarife, Stichtage, begründete Ausnahmen, schreibfreie Berechnung. B01–B05.
- [ ] **T05a · Collection schedule** – After T05, configurable second run (default 1 December), optional manual collections, separate late-entry follow-up and non-SEPA exclusion. B02, B09, P03.
- [ ] **T05b · Sports vouchers** – After T05, programme rules, verified credit, submission deadline list and reimbursement tracking. No automatic submission or active legacy programme. V01–V02.
- [ ] **T06 · Umzug** – Nach T05 Importvorschau, Spaltenzuordnung, Konfliktliste, bestätigter atomarer Import. I01–I03.
- [ ] **T06a · Annual BLSV return (required)** – Use the [seven TSV import codes](docs/RULES.md). Review Walking (Turnen 34 vs. reference 17), template and cutoff. After T06, validate membership and sport assignments and provide a protected Excel download, not CSV. No submission. R01–R02, R05–R06, A02.
- [ ] **T06b · Age transitions** – After T06, list adult family children, support the club-wide child switch and automate only the fee change at 65, never a status change. Apply [timing and payer rules](docs/RULES.md) before T07, never as a preview side effect. F05, B07–B08, P04.
- [ ] **T06c · Member reports** – After T03, provide round birthdays by date with matching download. For [membership anniversaries](docs/RULES.md#membership-anniversaries), list reached and upcoming milestones in the selected calendar year. Default to 25 and every five years thereafter, configurable. Count prior membership periods but exclude gaps. R03–R04, R07–R08, A02, A05.
- [ ] **T06d · Family fee notices** – After T06b, automate notices to payer and child. Configure annual start (default 1 June before the transition year), subject and body. Preview, reuse the scheduled change and future tariff, avoid duplicates and surface exceptions. Confirm authorised contacts and delivery setup before enabling mail. N01–N07, A02.
- [ ] **T07 · Beitragsvorschau** – Nach T05 und T06 Stichtag, Ausschlussgründe, Einzelbeträge, Gesamtsumme, veraltete Vorschau erkennen. P01, P02.
  - Include T05a, T05b and T06b decisions; preview never issues invoices, changes status or reserves a debit. P03–P04, D01.
- [ ] **T08 · XML-Profil** – Nach T07 Bankvorgaben klären, Quelle, Gültigkeit, XSD und Testvektoren dokumentieren. Lokalen Generator separat testen. X01–X03. Unbestätigtes Profil nicht produktiv freigeben.
  - Confirm CORE requirements with VR-Bank Bad Kissingen before enabling production output. X07.
- [ ] **T09 · Export** – Nach T08 Freigabe, unveränderlicher Export, Rechte, Wiederholung, Konkurrenz und Fehlerbehandlung. X04–X06, A02.
  - Manual and scheduled runs share the same unique fee allocation. X08.
- [ ] **T09a · Payment confirmation** – After T09, allow the treasurer to confirm a batch with individually excluded exceptions. No bank reconciliation. K01.
- [ ] **T09b · Contribution invoices** – After T07, issue numbered PDFs for confirmed individual fees or one shared family fee, independent of printing, payment and SEPA export. D01–D02.
- [ ] **T09c · Optional invoice delivery** – After T09b, check sender capacity and authorisation, preview and queue individual messages. Separate from age notices, off by default. D03.
- [ ] **T10 · Abnahme** – Nach T09 isolierter Probelauf mit 650 synthetischen Personen, Vergleich je Zahler, Restore, Bedienanleitung und Betriebscheck. E01, E02. Keine Bankeinreichung.

## Übergabeprotokoll

Pro Sitzung eine Zeile ergänzen. Fehlende Werkzeuge, spätere Entscheidungen und offengebliebene Referenzprüfungen ausdrücklich vermerken.

| Datum | Aufgabe | Ergebnis und Prüfbefehl | Offen | Weiter |
|---|---|---|---|---|
| 21.12.2026 | Vorbereitung | Demologin-Seite und Quellen geprüft | Innenansichten | T00 |
| 21.12.2026 | T00 (partial) | `git status --short --branch` clean at entry; isolated Chrome `--headless --dump-dom` confirmed SV Beispiel 9.5.4 login only. Test references and `git diff --check` passed; no application tests. | No interactive browser tool for sign-in. Verify internal workflow and permissions; resolve collection dates, family/age transitions, surcharges, import keys/cutover and bank profile/corrections. | T01 allowed on separate request: clean startup and migration check (A01). Keep T00 live checks open. |
| 21.12.2026 | T00 follow-up / planning | Isolated Playwright session confirmed the official login page and popup test. Keep MCP enabled. Age and reporting requirements added; test references and `git diff --check` passed. No implementation. | Demo interiors still unverified. Confirm BLSV layout and cutoff, partial-year billing, birthday selection and interrupted membership. | Obtain a blank annual template; operator-led demo login for remaining checks. |
| 21.12.2026 | T06a/b/d planning | Compared the sample header and TSV screenshot with BLSV PDFs via `pdftotext`. Corrected the age-65 fee rule and specified automatic notices with editable timing and text. `git diff --check` passed; no app tests or mail. | Verify Walking (TSV 34), cutoff and multi-sport Excel format. Confirm mailbox and recipient permissions before live use. Demo interiors still open. | Review the annual basis import and preview notices with synthetic data before release. |
| 21.12.2026 | Requirements follow-up | Documented list permissions, registration, re-entry, collection dates, vouchers, payment confirmation and family invoices. `git diff --check` passed; no application tests or external actions. | Confirm hosting, mail service, future voucher terms, invoice corrections and bank profile before use. Demo interiors still open. | T01 on separate request. |
| 21.12.2026 | T06c planning | Checked BLSV honours rules I.5 and III with `pdftotext`. Updated the annual membership report and R04, R07–R08; no implementation. | No published BLSV report cutoff verified. Annual preview and 25-year starting point are TSV choices. | Implement with T06c after T03. |
| 21.12.2026 | Repository maintenance | Renamed the rules document to `docs/RULES.md`, updated links and added the root `.gitignore`. `git hash-object` confirmed unchanged content; `git check-ignore` and `git diff --check` passed. | None for this change. | T01 on separate request. |
