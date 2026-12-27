# Membership guide

This guide describes the implemented T03 membership workflows.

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
