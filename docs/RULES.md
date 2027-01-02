# Fachliche Grundlage

This document records reference policies and decisions, not a guide to implemented behavior. For implemented membership workflows, see the [membership guide](MEMBERS.md).

**Scope decision (27.12.2026, project owner):** TSV Aschach provides reference cases. Its rates, dates, eligibility rules and import codes are not defaults for other clubs. Preserve the source and effective date when separating these cases from [general application behavior](ARCHITECTURE.md#one-club-per-installation). Never infer a missing financial rule from the demo.

**G11 decision (28.12.2026, source: user instructions):** Import demo version `1` only into fresh local or protected DEV installations, or an isolated CI test database; never production. Protected DEV requires HTTPS, a verified revision, secure cookies, disabled debug and a restricted proxy. Require separate setup review and operator approval, or a trusted interactive operator shell with target verification. Only the administrator initially receives a password; the other seven accounts require administrator action. Import is atomic and marked `Demo-Daten`. A LOCAL operator may reset package member and department data and names in place only with strict provenance, row and assignment checks; passwords, accounts, permissions, logo and registration remain unchanged. No web reset or reopening setup. See [operator steps](DEVELOPMENT.md#demo-provisioning-g11).

**G12 decision (28.12.2026, source: user confirmation):** `make dev` starts noninteractively without `seed_local`, `demo_accounts` or automatic data and preserves existing data. Fresh users choose normal setup or separately reviewed and approved demo setup at `/setup/`, or an operator explicitly imports demo version `1`. The T02 Sample set is not automatic; there is no data takeover. Legacy `make dev-reset` and `make dev-password` remain separate and unchanged, not G11 operations; see their [existing semantics](DEVELOPMENT.md#stack-isolation).

**Local demo decision (2027-01-01, source: user request):** On fresh LOCAL installations only, `make dev-demo` calls `import_demo 1 --local-accounts` to create nine test logins with one shared operator-chosen test password. `developer@example.invalid` has all eight application roles, not Django staff or superuser privileges; the other eight logins each have one application role. Normal wizard and import behavior remain unchanged, including the G11 password policy above. This decision specifies requirements, not implementation.

**T04 decision (29.12.2026, source: user confirmation):** Membership maintains individual and family contracts with dated member roles, including unknown roles for review, independently of the payer. Only administrators control optional department scopes, initially off and no longer disableable after a department contract is created. A member has at most one contract per scope on any date, with inclusive endpoints. Treasury reads necessary membership assignment, manages one existing-person or external-nonmember payer per contract and records mandate reference, signing date, start and optional inclusive end per payer. Revocation ends evidence inclusively; a payer switch ends the previous assignment the day before and carries no evidence forward. No automatic fees, fee rules, IBAN or account data are included; evidence is not authority to debit. A separate protected IBAN follow-up is required before payment import or SEPA. See the [T04 scope](MEMBERS.md#t04-contracts) and acceptance cases F01–F04, A02–A03.

The implemented contract workflows are described in the [membership guide](MEMBERS.md#t04-contracts); the [test mapping](TESTS.md#t04-contract-test-mapping) identifies their scope.

**T05 decision (29.12.2026, source: user confirmation):** Treasury alone manages versioned tariffs at `/fees/` and explicitly assigns a tariff once per contract year at `/contracts/<pk>/fees/`. Each version has an annual date, a late date, two explicit euro amounts and a source; there are no general defaults. An explicit read-only annual calculation requires confirmation of existing membership or the actual entry date, prior coverage through a date or no prior coverage, and resolved transitions. The effective date is the annual date or a later entry date; the later rate applies from the late date inclusive. Unknown or partial coverage and unknown family roles require review. Bounded, inclusive exceptions require a reason and cannot overlap within a contract: waiver or honorary membership sets zero, reduction sets a fixed final amount, and deferral retains the amount but blocks collection. T05 has no automatic age changes, charges, collection or batch preview. See the [implementation status](ARCHITECTURE.md#t05-fee-scope).

**T05a decision (30.12.2026, source: user confirmation):** Treasury plans a `second_date` per year at `/fees/collections/`; December 1 is a suggestion that requires explicit selection, never an implicit date. The annual date comes from the tariff. Other payment methods require explicit enablement for the year, default off and apply per contract year. At `/fees/collections/<assignment.pk>/`, a manual date replaces the scheduled date only for that contract year and may cross calendar years. Require confirmed coverage and transitions, a positive amount and a mandate valid on that date. Entries after the second date stay in a separate follow-up section even after a manual date is set. The planning workflow is implemented; calendar dates remain provisional and coverage and transition confirmations are not persisted. Management is not authorization; actual collection, transmission, release and IBAN handling are excluded.

## T06 import decision

**Decision (30.12.2026, source: user choices):** Use an importer-only neutral import at `/imports/`, with an explicit source, unique source/UID identity and cutover date. The [implemented workflow](MEMBERS.md#t06-import) defines formats, limits, mappings and session-bound reupload confirmation. Payer and coverage values are review-only and have no financial effect; interruption text is preserved and any re-entry is only a review candidate. Exact replays do nothing; changed records conflict. No payment data or uploaded file is stored. Implementation does not establish acceptance or authorize access to private data.

## Club policy boundaries (G13)

**Scope confirmation (29.12.2026, source: user confirmation):** Separate general rules from club-specific decisions, examples, reporting codes and source-specific legacy mapping candidates. This section records the intended policy boundary, not an implementation claim.

- **General rules:** One installation serves one club. Club-specific rates, dates, eligibility and mappings must be explicitly configured or confirmed, with their source and effective date retained. Do not infer missing financial rules or silently apply another club's values. Show affected cases and amounts in previews and block their release until the relevant decision is confirmed; independent cases may proceed without a silent partial release.
- **Reference club:** The fee schedule below cites the admission page and the schedule dated 29.03.2025; verify the current resolution before a real run. The planning decisions dated 21.12.2026 identify their source and, where specified, their applicable dates. Examples, including the 15 April annual run, the 1 July half-fee boundary and the configurable 1 December second run, are reference-club cases, not general defaults. A decision's recording date alone does not establish its effective date.
- **Future decisions:** Record their source, decision date, effective date and applicable club, cases and periods when confirmed. Until then, keep affected cases blocked rather than inventing applicability or a financial default.
- **GC08 contract:** A music club without the reference club's departments, fee rules or import mappings must explicitly configure its own policies; unresolved financial cases remain blocked. See [generic club acceptance](TESTS.md#generic-club-acceptance). This is an acceptance case, not evidence that it has passed.

### Legacy mapping candidates and reporting codes

Keep file mappings specific to the source export. None of these candidates is enabled by normal setup or by demo import.

| Source field | Candidate use | Block until confirmed |
| --- | --- | --- |
| `UID` | Match records across exports | Verify stability and uniqueness before linking records. |
| `Abweichender Zahler UID` | Identify a separate payer | Require an unambiguous match; a shared payer does not define a family. |
| `BeitragBerechnetBis` | Review previously calculated periods | Confirm field semantics and cutover date. Never infer an unpaid fee from this field. |

The three existing [note definitions](#membership-history-and-custom-fields-m06-i05-r07) are not mapping decisions. Preserve their labels and access restrictions. A date in free text does not establish a membership period.

The BLSV table below records reference-club reporting assignments and BLSV reference codes, not legacy import mappings. The [demo reference](DEMO.md) is evidence only within its stated observation limits; it does not establish these mappings or missing financial rules.

## Reference club schedule (2025)

Quelle sind die [Beitrittsseite](https://www.tsv-aschach.de/mitglied-werden-neu/) und die Datei „Beitragsordnung TSV Aschach 2025.pdf“ vom 29.03.2025 im [Vereinsordner](https://drive.google.com/drive/folders/19C8NaNvjKsmgEOYXC9oAHCC1oSzHFVZz). Vor dem ersten echten Lauf den aktuellen Beschlussstand prüfen. Keine Beträge im Quellcode festschreiben.

| Tarif | Pro Jahr | Neueintritt ab 1. Juli |
|---|---:|---:|
| Kinder und Jugendliche | 30 € | 15 € |
| Aktiv | 70 € | 35 € |
| Familie | 100 € | 50 € |
| Passiv | 40 € | 20 € |
| Ab 65 | 40 € | 20 € |
| Ehrenmitglied oder Ehrenvorstand | 0 € | 0 € |

- Jahreslauf zum 15. April. Bei Eintritt ab Juli sofortige Fälligkeit. Fachliche Fälligkeit und bankseitiges Einzugsdatum getrennt halten.
- Jugend- und Familienvergünstigung für Kinder bis zum 18. Geburtstag. Die Ordnung nennt Nacherhebungen im folgenden Kalenderjahr. Alterswechsel sichtbar vorlegen. Keine eigenmächtige rückwirkende Berechnung.
- Beitragsänderungen mit Gültigkeitsdatum führen. Stundung verschiebt Fälligkeit, Ermäßigung ändert Betrag, Erlass entfällt für den betreffenden Zeitraum. Entscheidung mit Zeitraum und Begründung dokumentieren.
- Austritt zum Jahresende mit vier Wochen Frist. Eingangsdatum und bestätigtes Ende getrennt speichern. Grenzfälle zur Prüfung vorlegen.
- Fußball, Tischtennis, Volleyball, Gymnastik, Mountainbike, Kickboxen und Walking als änderbare Ausgangsdaten. Mehrere Abteilungen begründen allein keinen zweiten Grundbeitrag.

## Reference club planning decisions · 21.12.2026

Source: the club representative's requirements and clarification on age changes and reporting dates. These are product requirements, not amendments to the fee schedule above. Acceptance cases: [TESTS.md](TESTS.md).

### Accounts and lists (A02–A05)

Source: club representative, 21.12.2026. Start with one administrator. Administrators can create password accounts and assign roles and departments. Only the exact `tsv-aschach.de` email domain qualifies for self-registration via a confirmation form. External accounts require an administrator. Verification confirms mailbox access, not membership or permission to view data. Require a role assignment before showing club data; never let a registrant select a role. Recheck changes of address and revoke access immediately when a role is removed.

### Registration policy (G09)

**Decision (28.12.2026, project owner):** For G09, registration defaults to disabled on fresh installations and upgrades. An active application administrator may optionally configure exactly one ASCII DNS domain in Vereinsprofil for LOCAL, CI and DEV; only an exact domain match qualifies. Clearing the domain disables registration. Any policy change invalidates pending codes, including if the same domain is re-enabled later. Captured confirmation mail uses the profile's full club name. Confirmed accounts receive no roles. PROD registration remains blocked; external delivery is not included. The 21.12.2026 domain above remains a reference-club decision, not a general default. See [GC05](TESTS.md#generic-club-acceptance).

G09 implements this policy; see the [registration behavior](ARCHITECTURE.md#one-club-per-installation) and GC05 for test mappings and their limits.

### Proposed reference-club list permissions

The table is a reference proposal, not a set of automatic grants. Treat viewing, editing, export (including PDF/Excel), bulk email and SEPA release as separate permissions. Scope rows **and fields** before filtering, searching or counting. Apply the same restrictions to direct links, reports and downloads.

| Role | Visible lists | Restrictions |
|---|---|---|
| Administrator | All club lists, users, roles and review queues | Manages permissions and settings |
| Membership administration | Members, families, departments, changes, birthdays and anniversaries | Edit member records; grant sensitive fields, reports, exports and sending separately |
| Treasurer | Fees, vouchers, invoices, payment exceptions and SEPA runs | Only required identity and payment data; no general notes or user administration |
| Board | Approved read-only summaries and explicitly released lists | No changes, financial details or exports by default |
| Department head | Read-only roster of assigned departments | No other affiliations, sensitive fields, notes, family links, financial data, edits, exports or mailings |

### Membership history and custom fields (M06, I05, R07)

Assign sequential, unique member numbers to new admissions, preserving imported numbers and leading zeros. Keep configurable fields with the original labels `Allgemeine Notiz`, `Beitrags-Notiz` and `zwischenzeitlich ausgetreten`; restrict fee notes to authorised staff. Preserve original text on import. Interpret parenthesised dates as candidate re-entry dates, not instructions. Flag reversed, overlapping or unclear periods for review rather than silently fixing dates. Use confirmed membership intervals for calculations, never unverified notes.

### Fee scheduling and payment (B02, B09, P03, X08, K01)

Source: club representative, 21.12.2026. No admission or department surcharges. Direct debit is the normal payment method. Other methods may be configured but start disabled and never generate SEPA entries.

| Case | Fee for the entry year | Collection plan |
|---|---|---|
| Existing member or entry through 15 April | Full | Annual run on 15 April |
| Entry 16 April through 30 June | Full | Second run, suggested 1 December, or manual collection |
| Entry from 1 July through the second run | Half, due immediately | Same configurable second run or manual collection |
| Entry after the second run through year end | Half, due immediately | Show in the manual follow-up list, separate from next April's regular fee |

The 30.12.2026 T05a decision supersedes the earlier default: 1 December is a suggestion and requires explicit selection. Keep the agreed tariff boundaries independent of the run date. A manual selection is available at any time for eligible fees and uses the same approval, mandate, date and duplicate checks as a scheduled run. A committed export locks the same fee and period out of subsequent runs, including December. Preview, invoice creation and a rolled-back export do not consume it. A failed debit is a review case, not an automatic retry.

Track export, reported submission and payment separately. The treasurer can confirm a successful batch and mark individual exceptions without treating them as paid. Keep the actor, time and reason for corrections. No bank connection, general ledger or automatic collection of returned items.

### Sports vouchers (V01–V02)

Historical example only: the [DOSB ReStart review](https://www.dosb.de/aktuelles/news/detail/starke-impulse-fuer-vereinssport-in-deutschland) describes a €40 reimbursement to the club for each submitted Sportvereinsscheck. The [DOSB closing notice](https://www.dosb.de/aktuelles/news/detail/danke-fuer-150000-eingeloeste-sportvereinsschecks) reports all 150,000 redeemed by 15 November 2023. Do not offer this campaign as active. No current submission endpoint or successor programme has been verified.

**T05b decision (30.12.2026, source: user confirmation):** Treasury alone manages vouchers at `/fees/vouchers/`. Configure each programme separately with issuer, eligibility rules, official instructions, submission route, fixed value, expiry and filing deadline. Expiry and deadline are inclusive local dates. No programme is active by default; treasury explicitly activates each verified programme and confirms each voucher for a member and contract year. Codes are externally issued. Store voucher codes and submission references only as per-programme fingerprints; retain both originals externally, outside the application. Codes are case-sensitive and surrounding whitespace is stripped.

Programme identity is the official programme name, including its edition, paired with the issuer; the pair is unique case-insensitively. Historical programme information is reference material, not an active programme. Loss of membership requires an eligibility review.

Apply confirmed credit after fee exceptions; an unconfirmed voucher does not reduce the fee. Show a deadline list for manual submission and record a fingerprint of the submission reference. Track reimbursement or rejection separately from the member credit, without automatic reversal. Do not automatically transmit data.

For a confirmed €40 credit against a €70 fee, show €70 gross, €40 covered and €30 to collect. Never create a negative debit, pay out a surplus or charge an unapproved shortfall automatically. Hold ambiguous eligibility and excess credit for review. A declined reimbursement requires manual review independently of the member credit; it does not automatically reverse that credit. A reimbursement is not another discount or a second member payment.

### Contribution invoices and delivery (D01–D03)

Scope clarification, 21.12.2026: only invoices for club fees and their payment status are requested, not general invoicing or accounts receivable. Automatically issue a uniquely numbered invoice for each individual membership fee and period, even if never printed. A family fee produces **one** invoice to the payer listing the covered members, linked from each authorised profile. Four people on a €100 family fee mean one €100 invoice. A common payer alone never merges separate contracts.

Issue on confirmation of a fee, not during preview or PDF download. Reprinting, retrying or re-downloading does not change the number or create another fee. Confirm invoice content, correction policy and handling of fully exempt memberships before production.

Automatic invoice email is **off by default**, independent of age-change notices. Require explicit activation by an authorised administrator, preview recipient counts and sample output, then send individually to the verified billing contact. Use a rate-limited queue with per-invoice delivery tracking, duplicate protection and review for uncertain outcomes. Never expose a distribution list or another payer's PDF. Confirm provider limits before enabling a club-wide run. Azure nonprofit availability alone does not establish an Exchange Online mailbox or bulk delivery capability.

### Age changes (F04–F05, B03, B07–B08)

**T06b.2 decision (01.01.2027, source: user confirmation):** Treasury must explicitly classify each new annual tariff version at `/fees/` as `Einzel aktiv`, `Einzel passiv`, `Familie` or `Sonstiger Tarif`. Treasury assigns existing unclassified versions once; reject stale submissions and never infer classifications. The family age review flags unknown and non-family classifications. Classification does not change fees or trigger automatic actions. Multiple tariff versions may share a classification; classification is not unique. This decision specifies requirements, not implementation.

**T06b.3 decision (01.01.2027, source: user confirmation):** Treasury explicitly selects one target tariff per effective year and age threshold at **Beitragstarife → Zieltarife für Alterswechsel** (`/fees/age-targets/`): individual active for age 18 and individual passive for age 65. Each selection is irreversible. Never infer a target or use a fallback, even if only one option exists. The family age review shows the target for the effective year or a warning when it is missing. Selection and review do not apply changes. This decision specifies requirements, not implementation.

**T06b.4 decision (01.01.2027, source: user request):** Treasury manages one shared club-wide timing setting for ages 18 and 65 under **Beitragstarife → Einstellungen für Alterswechsel** (`/fees/age-settings/`). Default to January 1 following the birthday; alternatively use the birthday itself. The effective year determines the target tariff shown in the family age review. Review leap-day birthdays manually. The setting and review do not automate transitions or change fees, contracts or memberships. This decision specifies requirements, not implementation.

**T06b.5 decision (01.01.2027, source: user confirmation):** Treasury manages a club-wide child-transition switch in the age-change settings. It defaults to off, and its state is visible in the family age review. Changing or displaying the switch does not automate transitions or cause side effects. This decision specifies requirements, not implementation.

- Record the family role (child, spouse/partner or parent) independently of who pays. A non-paying family tariff, a shared account or an age difference does not identify a child. Resolve missing or conflicting roles before automatic changes.
- At the selected date, list **children still on the family tariff aged 18 or older**, including missed transitions. Show the birthday, effective date, payer and any blocker. Keep the list available even when automation is off. Spouses remain on the family tariff, including when the last child leaves.
- A club-wide switch controls automatic child transitions. Off: list for manual review only. On: change the eligible child to active membership and an individual active fee, retaining the existing payer. Verify mandate coverage before collection. Do not duplicate the family charge or change the spouse's tariff.
- **Correction from the club representative, 21.12.2026:** At 65, change **only the fee** for active members on the individual active tariff to the passive rate (currently €40 annually). Active members stay active. Never change club status, department status or sport assignments. Paying a family fee does not qualify someone for this change.
- Timing for both rules: default to 1 January following the relevant birthday. Settings must also offer the birthday itself. Example: for a threshold reached on 20.09.2026, the default is 01.01.2027, not the next collection date; the alternative is 20.09.2026. Timing does not enable the child switch.
- Keep dated history. Applying a change twice must not create another fee. Reports and previews never apply changes. Do not rewrite past exports or infer a partial-year adjustment from the effective date.

### Automatic family fee notices (N01–N07)

Source: club representative, 21.12.2026. Automate routine cases; show only exceptions requiring action. This notice explains a tariff change, not a SEPA collection date or a payment demand.

- Use the **actual scheduled transition** from a family child to the individual active fee. An authorised club administrator sets the annual start day and month in the preceding calendar year (default 1 June, Europe/Berlin). The notice date does not change the fee date. Recheck outstanding cases daily until the change, including late entries and missed runs. With default settings, for an 18th birthday in October 2026 and a change on 01.01.2027, start on 01.06.2026. In birthday mode the same child's change is in 2026, so the default window starts on 01.06.2025.
- Allow editing the subject and message body with a preview using synthetic data. Provide placeholders for the child's name, old and new tariff, effective date and annual fee. Reject unknown placeholders and missing required information before activation. Show the next run and affected count when changing settings. Recalculate pending notices only; editing a date or template never resends an accepted message.
- Send automatically only for a confirmed upcoming change with child automation enabled. No blanket family mailing, spouse or age-65 notice. Address the payer and the affected child separately using permitted contacts. Send once per transition and distinct address, even for shared mailboxes, retries or concurrent jobs.
- Include the child's name, old and new tariff, effective date and annual fee from the approved tariff version for that period. Distinguish the annual rate from a partial-year charge. Do not disclose bank details or information about siblings. Never guess a charge or send an outdated amount.
- Recheck recipient, eligibility, timing and tariff immediately before sending. Show missing contacts, uncertain costs and delivery problems in a review list; continue independent cases. Record acceptance separately from confirmed delivery. Do not retry an uncertain outcome blindly. Flag later cancellations and material changes for correction rather than sending duplicates.
- Restrict configuration and preview to authorised users. Preview never sends. Confirm the sending mailbox and the rules for contacting minors before enabling live delivery. Tests use synthetic recipients and a fake transport only.

### Annual BLSV return (R01–R02, R05–R06) · required

Produce a real Excel workbook (`.xlsx` or `.xls` according to the confirmed annual specification), **never CSV**, for manual submission. The [BLSV annual return page](https://www.blsv.de/startseite/verein/vereinsverwaltung/blsv-bestandserhebung/) lists the 1–31 January filing window via verein360 and changes for 2027. That window does not establish a membership cutoff or workbook layout. Excel is a reference-club requirement; verify the accepted format against the reporting year's blank template.

The header-only sample `examples/blsv-export.csv` has seven columns: `Titel;Name;Vorname;Namenszusatz;Geschlecht;Geburtsdatum;Spartennummer`. The club representative confirmed on 31.12.2026 that the empty `examples/blsv-export.xls` sheet `blsv-export` has the same seven headers. These are layout references, **not** a substitute for checking other reporting years. The [2027 guide, pp. 4, 7, 15–16](https://www.blsv.de/wp-content/uploads/2026/11/Leitfaden-zur-Bestandserhebung-2027.pdf) calls the last field `Spartenkennzeichen`. Title and name suffix are optional; surname, given name, gender (`m/w/d`), date of birth (`TT.MM.JJJJ`) and sport code are required.

Sources: the reference club's `Fachverbandszuordnung` screenshot and the club representative's confirmation for Walking (21.12.2026), compared with the [BLSV sport assignment list, December 2024](https://www.blsv.de/wp-content/uploads/2024/12/Zuordnungsliste-Sportfachverbaende_2024_12.pdf). The screenshot confirms seven import codes; the club's sports map onto these departments as follows.

| Club activity | verein360 assignment | Club import code | BLSV reference (PDF page) |
|---|---|---|---|
| Fußball | Fußball | 9 | Fußball 9 (3) |
| Tischtennis | Tischtennis | 33 | Tischtennis 33 (8) |
| Volleyball | Volleyball | 36 | Volleyball 36 (8) |
| Gymnastik | Turnen | 34 | Turnen 34 (3) |
| Mountainbike | Radsport | 20 | Radsport 20 (5) |
| Kickboxen | Kickboxen (BAKU) | 55 | Kickboxen (BAKU) 55 (4) |
| Walking | Turnen | 34 | Leichtathletik 17 (8); club confirmed 34 for 2027 |
| Explicit other assignment | Sonstiges | 99 | Exceptional use only (FAQ p. 5) |

Per the [2027 FAQ, p. 5](https://www.blsv.de/wp-content/uploads/2026/11/FAQ_Bestandserhebung_2027.pdf), clubs can override the default federation number. Store the `Kürzel für den Basisimport` as text separately from the federation number. Reuse verified mappings. On 31.12.2026 the club representative confirmed Walking as Turnen (34), not 17, for 2027. Other years are unverified; review the mapping before release and never silently remap it to 17. Do not confuse Walking with Nordic Walking (Ski, 30, p. 5).

Prüfe zuerst, ob die Zuordnungen des Referenzvereins für deine Installation gelten. Führe dann
`python manage.py confirm_blsv_2027 --reference` aus. Die Pflichtoption bestätigt, dass leere Codes
bei bestehenden Abteilungen mit exakt übereinstimmenden Namen ergänzt werden. Fehlende Abteilungen
werden nicht angelegt, bereits passende Codes bleiben unverändert. Hat eine passende Abteilung
einen abweichenden, nicht leeren Code, bricht der Befehl ab, ohne Änderungen zu speichern.

The club representative confirmed on 31.12.2026 a default cutoff of 31 January and one row per member and distinct sport code. Include active and passive members and all applicable sports; a shared code appears only once per member. Do not default missing mappings to `99` or infer sports from the fee. Other reporting years remain unverified: check their template and mappings before release. The exporter at `/reports/blsv/` provides a preview and manual download only. Preview counts and issues, restrict downloads and omit unrelated data. No automatic upload or submission.

### Date-based lists (R03–R04, R07–R08)

- **T06c.1 R03, user confirmation 01.01.2027:** The round-birthday list at `/reports/birthdays/` is for the membership management role only. Both viewing the list and downloading Excel are explicitly granted to that role only, not configured per account. Enforce two separate server-side checks: viewing requires the view grant, and downloading requires both the view and Excel download grants. Include only members with a known birth date and membership valid on the selected reference date, including its boundaries. Accept freely entered comma-separated ages, for example `30,40`, and match completed age on that date, not age in the calendar year. Show name, birth date and age; the Excel download must contain the same selection and fields. R03 does not include membership anniversaries.

#### Membership anniversaries

Reference-club decision, 21.12.2026: select the calendar year in which the member reaches a milestone, not the number of completed years on the day the report runs. Default to **25 years and every five years thereafter** (25, 30, 35, 40, …). Keep individual and multiple milestones configurable.

- Include each milestone once if its anniversary falls between 1 January and 31 December of the selected year, inclusive. Show the actual date and whether it is upcoming or reached. For continuous membership starting 15.10.2002, the 25-year anniversary is 15.10.2027. It appears throughout the 2027 report, not again in early 2028.
- Count confirmed earlier membership periods after re-entry, exclude gaps and never count overlapping time twice. Use calendar anniversaries, not a fixed number of days per year. Do not project through a confirmed exit before the milestone.
- **BLSV comparison:** The [BLSV/BSJ honours rules, 22 June 2024](https://www.blsv.de/wp-content/uploads/2025/03/Ehrenordnung_2024_0712.pdf) specify personal awards every five years starting at five, including five-year steps beyond 50 (III, p. 2). Each level can be awarded only once (I.5, p. 1). The rules do not prescribe a calendar-year report or how to count gaps. The 25-year default and annual preview are reference-club choices, not proof of eligibility for early presentation. A preview is not an award.

## Development and production boundary

Club decision, 22.12.2026: keep Django and PostgreSQL on the club VPS. The production hostname is `vereinsverwaltung.tsv-aschach.de`. This does not change the email registration domain. New features must be testable locally and on a separate protected DEV URL using synthetic data only. No live mail or production access from development or CI. Direct commits to `develop` are allowed; `main` requires the [review and release process](ARCHITECTURE.md#from-a-change-to-a-release). Approval of a change is not approval to deploy it (ENV01–ENV03, CI01–CI02, REL01).

## Offene Entscheidungen vor betroffenen Läufen

The following decisions remain open for the affected club, records and periods. Before releasing a BLSV return, verify the reporting-year template and unresolved assignments; the Walking confirmation above applies to 2027 only.

1. Confirm invoice requirements, billing contacts, correction handling and the mail service before enabling automatic delivery. Confirm club VPS capacity, separate test hosting, protected DEV address, production access policy and responsible operators before provisioning.
2. How are mid-year family additions, birthday-mode adjustments and subsequent-year catch-up charges calculated? Confirm the treatment of leap-day birthdays and exceptional tariffs before applying affected changes.
3. Check programme-specific voucher rules and submission instructions before activating a campaign.
4. The club named VR-Bank Bad Kissingen. Confirm the applicable CORE profile, deadlines, advance notices and procedure for an erroneous file after export. A bank name alone does not select a schema.
5. Verify the stability of `UID` and `Abweichender Zahler UID` across exports and the meaning of `BeitragBerechnetBis` before migration. Confirm the cutover date; block uncertain matches and periods rather than assuming a fee is unpaid.

Offene Punkte nur für betroffene Datensätze sperren. Vor Freigabe ausgeschlossene Datensätze und Betrag transparent machen. Keine stille Teilmenge.
