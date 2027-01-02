# Membership guide

This guide describes the implemented membership, contract, fee and collection planning workflows.

## Access

- Administrators can view members and manage note fields, but cannot edit member records.
- Users with the membership role can view, admit and edit members and maintain their history.
- The treasurer role alone does not grant member access. Restricted notes require both the membership and treasurer roles.

## Find and view members

The member list supports filtering by name, exact member number, active status, department and reference date. Sort by number or name and navigate through pages of 50 members. Search criteria are held in the session rather than placed directly in the URL.

Open a name in the list to see the member number, name and any recorded title, name suffix, birth date and gender. Use the section links to jump to membership periods and departments or to the notes you can read. Administrators can configure note fields, including restricted fields; no specific fields are created by default.

If you can open both the member and [contract details](#t04-contracts), `Verträge` links to each assigned contract once, including past assignments. The section is absent without matching contracts or access. Being a payer alone does not count as a member assignment. Check dates and roles in the contract itself.

`Zur Liste` restores the search, filters, sort order and page. If the member is still on that page, the browser jumps to their name.

## Admit and correct members

Admission requires a first name, last name and entry date. The application allocates a member number. Name corrections preserve the member record and number. A stale revision is rejected rather than silently overwriting a newer change.

## Maintain membership history

Record and correct membership periods, exit notices and confirmed membership end dates. An exit notice does not automatically end membership or set an exit date. Re-entry can be recorded after a membership period has ended.

Record department joins, exits and period corrections within membership history. Department end dates can follow the confirmed membership end; separately recorded ends remain independent. Invalid date sequences and overlapping periods are rejected.

## T04 contracts

T04 implements the contract scope confirmed on 29.12.2026. See the [test mapping](TESTS.md#t04-contract-test-mapping) for its boundaries.

- Membership users maintain individual and family contracts at `/contracts/`, with explicitly dated member roles. Unknown roles remain for review; do not infer them from the payer, address or age.
- Only administrators toggle optional department scopes. These default to off and cannot be disabled once a department contract has been created. A member may have at most one contract per scope on any date, including interval endpoints. Contracts do not create fees automatically.
- Treasury may read the membership assignment needed for its work and manages one payer per contract. The payer may be an existing person or an external nonmember and is independent of family roles.
- Treasury maintains mandate evidence per payer: reference, signing date, start date and optional end date. Revocation uses an inclusive end date. On a payer switch, the previous assignment ends the day before the switch; mandate evidence does not carry over to the new payer.
- Fee rules and automatic fees are outside T04.

IBAN and account data are outside T04. Protected IBAN handling is a separate follow-up; mandate evidence alone does not establish authority to debit.

## T05 fees

Only treasury can manage [annual fees](ARCHITECTURE.md#t05-fee-scope).

1. Open `/fees/` and enter a tariff for one year, including its source, both dates and both euro amounts. Add a new version for the next year.
2. Open the contract and check the year before assigning the tariff. A second assignment cannot replace it. Record any exception with its reason and inclusive dates. For a reduction enter the final amount, not the discount.
3. Check one year. Leave entry blank for an existing contract. For a new contract, enter the first assignment date, not the date another family member joined. Confirm coverage even when there is none (leave the date blank and check the confirmation). Verify transitions, including birthdays, manually. Resolve any review notice before relying on an amount.

The check does not save its inputs, create charges or collect fees. A deferral keeps the amount visible but blocks collection.

In **Beitragstarife → Volljährige Familienkinder**, treasury can select a date (default: today) to review adults still assigned as children in club-level family contracts. The list includes the 18th birthday and both assignment endpoints. It excludes department contracts and people without a known birth date. Check the displayed annual tariff: a family contract alone does not confirm the tariff type. Missing tariffs, unclear payers and missing or ambiguous memberships are flagged.

The suggested change date follows the club's age-change timing setting. Review leap-day birthdays manually. The list never changes a contract, tariff or membership.

### T06b.2 tariff classification

At `/fees/`, select `Einzel aktiv`, `Einzel passiv`, `Familie` or `Sonstiger Tarif` when creating an annual tariff. Existing versions start as `Ungeklärt`. Check the year and source before selecting **Tarifklasse speichern**: treasury can classify each version only once. If another treasurer saved first, check the displayed class. The family age review flags unknown and non-family classes. Classification alone never changes a fee or triggers a transition.

### T06b.3 age-change target tariffs

Under **Beitragstarife → Zieltarife für Alterswechsel** (`/fees/age-targets/`), treasury selects the individual active tariff for age 18 and the individual passive tariff for age 65. Check the effective year before saving: each choice is final. Even a single eligible tariff requires an explicit selection. The family age review shows the target for the effective year or warns when it is missing. Neither step changes a member's tariff.

### T06b.4 age-change timing

Under **Beitragstarife → Einstellungen für Alterswechsel** (`/fees/age-settings/`), treasury manages one club-wide timing setting for both ages 18 and 65. The default is January 1 following the birthday; the alternative is the birthday itself. The effective year determines which target tariff the family age review displays. Review leap-day birthdays manually. The setting and review do not automate transitions or change fees, contracts or memberships.

### T06b.5 child-transition switch

Under **Einstellungen für Alterswechsel**, treasury can set **Vereinsweiter Kinderwechsel ab 18** to **Ein** or **Aus** (default). The family review shows the saved setting. Continue to review children manually in both modes: even **Ein** does not yet trigger any changes.

## T05a collection planning

Treasury manages each year's `second_date` at `/fees/collections/`. December 1 is a suggestion that must be explicitly selected, not an implicit date; the annual date comes from the tariff. Other payment methods are explicitly enabled per year, default off, and apply per contract year.

At `/fees/collections/<assignment.pk>/`, a manual date replaces the scheduled date only for that contract year and may fall in another calendar year. Planning requires confirmed coverage and transitions, a positive amount and a mandate valid on that date. Entries after the second date remain in a separate follow-up section even after a manual date is set.

Calendar dates are provisional. Coverage and transition confirmations are not persisted; provide them again when checking or saving a plan. Managing a plan is not authorization. T05a does not collect, transmit or release payments, or handle IBANs.

## T05b vouchers

Treasury manages vouchers at `/fees/vouchers/`. Configure each programme with its fixed value, issuer, eligibility rules, official instructions, submission route, expiry and deadline; expiry and deadline are inclusive local dates. No programme is active by default. Treasury must explicitly activate each programme and confirm each voucher for a member and contract year.

Identify a programme by its official programme name, including its edition, and issuer. The name and issuer pair is unique without regard to case. Historical campaigns are reference data, not active programmes; verify and configure a current programme separately. If membership is lost, review eligibility rather than assuming it continues.

Codes come from external issuers. The application stores voucher codes and submission references as programme-specific fingerprints, not as originals. Retain both originals externally for manual submission and reference; the application does not provide their external storage. Codes are case-sensitive and surrounding whitespace is stripped. Apply confirmed credits after fee exceptions; unconfirmed vouchers do not reduce the fee. Excess credit requires review, not a negative debit or payout. Submission is manual; pending and rejected cases remain visible for review. A declined reimbursement requires manual review independently of the member credit, without automatically reversing it. See the [decision](RULES.md#sports-vouchers-v01v02).

## T06 import

The T06 workflow is implemented. Only the importer role may use `/imports/`. Supply an explicit source and cutover date and map the columns without club-specific defaults. Source and UID together identify a record uniquely. Use synthetic input only for development and testing; this does not establish production acceptance or access to private data.

- Accept UTF-8 CSV with semicolon or comma delimiters, BIFF8 XLS, or XLSX. Excel files must have exactly one sheet and contain only literal text or empty cells, including identifiers and dates; formulas, macros, embedded objects and external links are rejected. Limit uploads to 1 MiB, 5,000 rows including the header, 100 columns and 4,096 characters per field.
- Required mappings: `uid`, `number`, `first_name`, `last_name`, `start`. Optional: `end`, repeated `department`, `note`, `interruption`, `payer_uid` and `coverage`. Dates use ISO or `DD.MM.YYYY`; preserve identifiers as text, including leading zeros.
- Departments must match existing names. A payer UID must identify a member in the same source; it is for review only and has no financial effect. Coverage is also for review only and has no financial effect. Preserve interruption text as supplied; an exit with a parenthesized re-entry is only a candidate for review.
- Preview first, then upload the same file contents and extension with the same source, cutover date and mapping to confirm within 15 minutes in the same session. The HTTP request limit is 2 MiB including form fields, separate from the 1 MiB file limit. Do not include payment data. An exact replay is a no-op; changed records are conflicts, not updates. See the [decision](RULES.md#t06-import-decision).

For a synthetic CSV trial, save the following as UTF-8, choose a synthetic source and cutover date, and map each column to the matching field:

```csv
uid;number;first_name;last_name;start
0001;0042;Alex;Example;2024-01-01
```
