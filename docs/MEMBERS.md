# Membership guide

This guide describes the implemented T03 membership and T04 contract workflows.

## Access

- Administrators can view members and manage note fields, but cannot edit member records.
- Users with the membership role can view, admit and edit members and maintain their history.
- The treasurer role alone does not grant member access. Restricted notes require both the membership and treasurer roles.

## Find and view members

The member list supports filtering by name, exact member number, active status, department and reference date. Sort by number or name and navigate through pages of 50 members. Search criteria are held in the session rather than placed directly in the URL.

A member's detail view shows their number, membership periods, departments and notes accessible to the current user. Administrators can configure note fields, including restricted fields; no specific fields are created by default.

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
