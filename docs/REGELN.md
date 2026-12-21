# Fachliche Grundlage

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

## TSV planning decisions · 21.12.2026

Source: the club representative's requirements and clarification on age changes and reporting dates. These are product requirements, not amendments to the fee schedule above. Acceptance cases: [TESTS.md](TESTS.md).

### Age changes (F04–F05, B03, B07–B08)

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

Produce a real Excel workbook (`.xlsx` or `.xls` according to the confirmed annual specification), **never CSV**, for manual submission. The [BLSV annual return page](https://www.blsv.de/startseite/verein/vereinsverwaltung/blsv-bestandserhebung/) lists the 1–31 January filing window via verein360 and changes for 2027. That window does not establish a membership cutoff or workbook layout. Excel is a TSV requirement; verify the accepted format against the reporting year's blank template.

The header-only sample `examples/BLSV Export.csv` has seven columns: `Titel;Name;Vorname;Namenszusatz;Geschlecht;Geburtsdatum;Spartennummer`. This is a layout reference, **not** the output format. The [2027 guide, pp. 4, 7, 15–16](https://www.blsv.de/wp-content/uploads/2026/11/Leitfaden-zur-Bestandserhebung-2027.pdf) calls the last field `Spartenkennzeichen`. Title and name suffix are optional; surname, given name, gender (`m/w/d`), date of birth (`TT.MM.JJJJ`) and sport code are required.

Sources: TSV's `Fachverbandszuordnung` screenshot and the club representative's confirmation for Walking (21.12.2026), compared with the [BLSV sport assignment list, December 2024](https://www.blsv.de/wp-content/uploads/2024/12/Zuordnungsliste-Sportfachverbaende_2024_12.pdf). The screenshot confirms seven import codes; the TSV sports map onto these departments as follows.

| TSV activity | verein360 assignment | TSV import code | BLSV reference (PDF page) |
|---|---|---|---|
| Fußball | Fußball | 9 | Fußball 9 (3) |
| Tischtennis | Tischtennis | 33 | Tischtennis 33 (8) |
| Volleyball | Volleyball | 36 | Volleyball 36 (8) |
| Gymnastik | Turnen | 34 | Turnen 34 (3) |
| Mountainbike | Radsport | 20 | Radsport 20 (5) |
| Kickboxen | Kickboxen (BAKU) | 55 | Kickboxen (BAKU) 55 (4) |
| Walking | Turnen | 34 | Leichtathletik 17 (8); review discrepancy |
| Explicit other assignment | Sonstiges | 99 | Exceptional use only (FAQ p. 5) |

Per the [2027 FAQ, p. 5](https://www.blsv.de/wp-content/uploads/2026/11/FAQ_Bestandserhebung_2027.pdf), clubs can override the default federation number. Store the `Kürzel für den Basisimport` as text separately from the federation number. Reuse verified mappings. Walking currently uses Turnen (34) by TSV practice, not a separate entry in the screenshot. Flag the difference for annual review before release, never silently remap it to 17. Do not confuse Walking with Nordic Walking (Ski, 30, p. 5).

Include active and passive members and all applicable sports. Do not default missing mappings to `99` or infer sports from the fee. Confirm the cutoff, workbook headers and representation of multiple sports against the current basis import before release. Preview counts and issues, restrict downloads and omit unrelated data. No automatic upload.

### Date-based lists (R03–R04)

- Round birthdays: show qualifying members as of the selected date, with an Excel and/or PDF download matching the displayed selection. Confirm the milestone ages and whether to show the completed age or birthdays occurring within a period before fixing the filter.
- Membership anniversaries: match **exact completed years on the selected date** against one or more configurable values, e.g. 10 alone or 10, 20, 30, 40 and 50. For entry on 15.06.2016, the 10-year filter matches 15.06.2026 through 14.06.2027 inclusive. It is not a minimum-years filter or an anniversary-day-only list. Confirm how interrupted membership counts.

## Offene Entscheidungen vor betroffenen Läufen

1. Wann werden Eintritte vom 16. April bis 30. Juni eingezogen? Vollbeitrag ist klar, Einzugstermin offen.
2. How are mid-year family additions, birthday-mode adjustments and subsequent-year catch-up charges calculated? Confirm the treatment of leap-day birthdays and exceptional tariffs before applying affected changes.
3. Welche Zusatzgebühren gibt es tatsächlich? Bis zur Klärung keine automatisch hinzufügen.
4. Welche Bank, welches CORE-Lastschriftprofil, welche Annahmefristen und welches Vorgehen bei bereits exportierter fehlerhafter Datei gelten? Wie organisiert der Verein Vorabinformationen außerhalb des Exports?
5. Welche Spalten und stabilen Schlüssel liefert ein anonymisiertes Exportmuster wirklich? Welcher Stichtag trennt Alt- und Neusystem?

Offene Punkte nur für betroffene Datensätze sperren. Vor Freigabe ausgeschlossene Datensätze und Betrag transparent machen. Keine stille Teilmenge.
