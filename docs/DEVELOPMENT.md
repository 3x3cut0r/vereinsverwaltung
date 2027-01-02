# Development

The application includes a Django sandbox, membership management and T04 contract workflows. T01a defines environment variants and T01b provides CI automation. Protected DEV proxy acceptance and releases require separate operator work.

## Local setup

The T01 local stack requires Git, Make, Docker Engine 28 or newer for [loopback port isolation](https://docs.docker.com/engine/network/port-publishing/), Compose v2.33 or newer and a local Docker Unix socket. It uses a Python 3.14.11 image, Django 5.2.20 LTS, PostgreSQL 18.7 and uv 0.14.0 with locked dependencies. Django version updates stay on 5.2 LTS; the Python image stays on the 3.14 minor line. Review any new runtime line as a separate compatibility change. Host Python is not needed to start the application. See the official [Django](https://docs.djangoproject.com/en/5.2/), [uv Docker](https://docs.astral.sh/uv/guides/integration/docker/) and [PostgreSQL](https://www.postgresql.org/docs/18/) documentation.

Start the local stack with `make dev`. It binds to `127.0.0.1:8000`; use `make dev LOCAL_PORT=8080` if the documentation server or another process occupies that port. Startup is noninteractive and does not create samples or demo accounts. No `.env` file is required and the database port is not published to the host.

**G12 decision, 28.12.2026 (user confirmed):** `make dev` starts noninteractively, without `seed_local`, `demo_accounts` or automatic data, preserving existing data. Fresh users choose normal setup or separately reviewed and approved demo setup at `/setup/`; an operator may instead explicitly import demo version `1`. The T02 Sample set is not automatic. There is no data takeover. Legacy commands remain separate and unchanged.

On macOS, start Docker Desktop first. If `docker` is missing from `PATH`, the project launcher also checks the standard Docker Desktop and user CLI directories without changing your shell configuration.

### Club setup

Before initially exposing a fresh installation, restrict access at the HTTPS reverse proxy to the operator network and throttle `POST /setup/` there. This is an operator-configured control, not an application-provided request rate limit. Keep the restriction in place throughout setup: the 32 active anonymous draft limit can otherwise be exhausted, causing HTTP 429. If capacity is exhausted, wait for the drafts to expire while access remains private. Verify that the installation is configured before lifting the restriction.

For `POST /club/profile/`, configure the reverse proxy to allow a 2 MiB request body. The Django logo file limit is 1 MiB; the larger request allowance accommodates multipart form overhead. The proxy limit is an operator configuration, not a verified application setting.

For a fresh installation with the initial migration and fresh marker, open `/setup/`, review the club name, short name and administrator email, and create the draft. The operator must independently review that exact draft and approve only their own reviewed draft, never one supplied by a third party. With the local stack running, replace `<uuid>` with the reviewed draft UUID and run:

```bash
bash tools/local_compose.sh exec web python manage.py approve_setup <uuid>
```

Use the reviewed draft UUID. Return to the same browser session to confirm and set the administrator password; do not put passwords in commands or output. The draft expires after 15 minutes. At most 32 active anonymous drafts are allowed; a new review at capacity returns HTTP 429. Expired drafts do not count towards capacity and are deleted on the next valid review. A valid review can replace the same session's active draft. Editing the matching draft removes it and returns to the form; a stale or incorrectly session-bound edit returns HTTP 409 without deleting a newer draft. Successful completion deletes all drafts.

For an existing installation without a profile, sign in as an active application administrator, open `/setup/`, review and confirm the club name and short name. No new account or password is created. Django staff or superuser status alone is not sufficient. The wizard does not recover an unavailable administrator; resolve access separately. An already configured profile closes `/setup/`.

The legacy local synthetic seed creates an existing installation, not a fresh wizard installation; it is no longer run at startup.

### Demo provisioning (G11)

Import version `1` only into a fresh non-production installation: local or protected DEV; CI is limited to an isolated test database. PROD is excluded. Protected DEV requires HTTPS, the verified revision, secure cookies, disabled debug and a restricted proxy. In `/setup/`, select and separately review the demo import. For local setup, an operator must independently verify the draft, replace `<uuid>` with its UUID and run:

```bash
bash tools/local_compose.sh exec web python manage.py approve_setup <uuid> --demo-version 1
```

Complete setup in the original browser session. Alternatively, after `make dev`, an operator who has verified the fresh local target can import directly without the wizard:

```bash
make dev-demo
```

This runs the following interactive command:

```bash
bash tools/local_compose.sh exec web python manage.py import_demo 1 --local-accounts --extended
```

The LOCAL-only extended roster contains 100 synthetic members, including a former member, and six tariffs. Its names were generated offline with [Faker 37.12.0](https://pypi.org/project/Faker/37.12.0/); Faker is not required at runtime.

For `make dev-demo`, enter a unique local test password twice. All nine logins share it. `developer@example.invalid` has all eight application roles and all demo departments, without Django staff or superuser privileges. The single-role logins use `@example.invalid` with `administrator`, `membership`, `treasurer`, `board`, `department`, `preview`, `importer` or `exporter`.

The wizard and `import_demo 1` without the flag still set only the administrator password. The other seven accounts have unusable passwords until an administrator sets them through `/accounts/`. Import is atomic and sets the reference crest as the club profile logo. The DEV header already identifies test data, so no additional banner appears. Neither `make dev-reset` nor `make dev-password` is for G11 imports.

To start over with the running LOCAL stack, run `make reset` and type `club_local` at the prompt. **This permanently clears all local application data, including non-demo records, settings and accounts.** Run `make dev-demo` again to import a new roster and choose a new password. The import itself still refuses a populated installation.

For the standard package without contracts or tariffs only, a LOCAL operator may instead restore package member and department data and names in place:

```bash
python manage.py reset_demo --confirm club_local
```

`reset_demo` does not change passwords, accounts, permissions, logo or registration, and refuses uncertain provenance, extra, missing or replaced rows, and changed assignments. There is no web reset and `reset_demo` does not reopen setup.

Verify the target and a recoverable backup before migration. Reversing `0007_demo_provenance` discards demo drafts before removing their identifying fields. It preserves ordinary drafts and imported records but removes the demo marker and inventory. Applying the migration again cannot reconstruct them.

The T04 `0008_contracts` migration is additive. Verify the target and a recoverable backup before applying it; rolling it back loses the new contract records. Reapplying it cannot recover those records. This migration guidance does not establish that T04 acceptance has passed.

Migration `0009_fees` adds empty tariff, assignment and exception tables. Verify the target and a recoverable backup first. Reversing this migration drops those records; rehearse recovery on an isolated synthetic copy.

The T05a migration `0010_collection_schedule` adds collection planning tables. Its rollback loses collection planning data; verify the target and a recoverable backup and rehearse recovery on an isolated synthetic copy before migration or rollback.

The T05b migration `0011_vouchers` adds voucher programme and voucher tables. Before applying or reversing it, verify the target and a recoverable backup, inspect its operations and rehearse migration and recovery on an isolated synthetic copy. Rollback discards voucher records; reapplying the migration does not restore them.

For implemented T06, inspect `0012_import_records` before applying or reversing it. Verify the target and a recoverable backup, and rehearse migration and recovery on an isolated synthetic copy. Plan rollback around the loss of import records; reapplying a migration cannot restore discarded data. This guidance does not establish migration test results or production acceptance. Use synthetic input only for development and testing; see the [import guide](MEMBERS.md#t06-import).

### Local synthetic account

Before G12, local startup could create the following legacy accounts with a shared synthetic password. Startup no longer creates them or prompts for a password. Never use a real password or put it in a command or file.

Where the legacy accounts already exist, sign in at `/` with one of these synthetic addresses; each was created with exactly the named application role. Reserve these addresses for demo use: the reset identifies accounts by login and email, not original database ID.

| Login | Role |
|---|---|
| `administrator@example.invalid` | `administrator` |
| `membership@example.invalid` | `membership` |
| `treasurer@example.invalid` | `treasurer` |
| `board@example.invalid` | `board` |
| `department@example.invalid` | `department` |
| `preview@example.invalid` | `preview` |
| `importer@example.invalid` | `importer` |
| `exporter@example.invalid` | `exporter` |

Legacy account setup also created the synthetic department `Demo Volleyball`, its roster person `Alex Example`, and assigned the department account as its head. The department is released to the board. These are read-only roster projections, not T03 membership records. Only `administrator` grants access to `/samples/`, which has no navigation menu entry; see the [role boundaries](ARCHITECTURE.md#t02-access-boundaries).

Legacy account setup is local only and leaves unrelated accounts unaffected. Partial or conflicting demo logins, or an already occupied demo department name on initial setup, stop it rather than overwrite existing data. Inspect and resolve the conflict before retrying.

To reset the shared password, rebuild with `make dev` after updating the code, then run `make dev-password` in an interactive terminal while the stack is running. Enter the new password twice (hidden). Only the initialized local demo accounts are updated, all or none. Missing, inactive, Django staff or superuser accounts in the demo set block the reset. Roles and other accounts stay unchanged. Sign back in after the reset.

Manage accounts, roles, department assignments, activation and passwords at `/accounts/`. An administrator must create accounts for external addresses. New accounts use a trimmed, lowercase ASCII email address for login; it cannot be edited. For an address change, create a new account and perform a fresh access check. Account forms apply the configured password validators.

Deactivating an account invalidates its password and sessions. Set a new password before the user signs back in. If an edit conflicts with another administrator's change, reload the account and review the current assignments before saving.

Registration starts disabled, including after upgrades. An active application administrator may set one exact ASCII DNS domain in Vereinsprofil for LOCAL, CI and DEV, or clear it to disable signup. `/register/` accepts only the configured domain and is unavailable during fresh setup. Confirmation at `/register/confirm/` requires the original browser session and a random code valid for 15 minutes; five failed attempts submitted with an otherwise valid form end the attempt. A confirmed account starts without roles. Mail uses the fake in-memory backend only; it does not reach a mailbox. Production signup remains disabled pending mail authorization and delivery throttling. Never use real member data for these flows.

Every policy change invalidates pending codes, even if the same domain is re-enabled. Captured mail uses the full club name. External delivery is out of scope. See [GC05](TESTS.md#generic-club-acceptance).

When registration is enabled, restrict access to isolated test clients and throttle signup requests at the proxy. The in-memory mail outbox can grow, and the application does not throttle requests. A mail backend failure may allow existing accounts to be distinguished. Do not enable live mail.

Assign additional department heads through `/accounts/` to exercise their scope. Before migrations, verify the target and a recoverable backup as described under [stack isolation](#stack-isolation).

### Stack isolation

The G16 target uses only one active checkout per Docker daemon: the local Compose project is always `club-local`. `make dev-stop` preserves the database volume. With the stack running, legacy `make dev-reset` creates missing `demo-1` through `demo-3` Sample rows and restores their labels; it is not a G11 reset. Startup does not add Sample rows or other data, preserves existing data and does not import files from `examples/`.

The G16 target local override sets `CLUB_ENVIRONMENT=local`. PostgreSQL listens only on a shared Unix socket, not TCP. The sandbox role owns its database and can create disposable test databases. Keep the socket volume private to this local project. No passwords, mail credentials or host database settings are needed. Django generates a temporary signing key on startup and sends mail only to memory.

Each stack combines `compose.yaml` with exactly one environment override; see the [environment design](ARCHITECTURE.md#one-build-definition-separate-stacks). The G16 target uses secret environment names `CLUB_DEV_DJANGO_KEY` and `CLUB_DEV_DB_PASSWORD` for DEV, and `CLUB_PROD_DJANGO_KEY` and `CLUB_PROD_DB_PASSWORD` for production. Generate distinct per-environment values: signing keys must contain at least 50 characters and database passwords at least 32, without whitespace. They are read from `/run/secrets`, not hardcoded. Do not use real data or external mail in these stacks.

Changing environment or project identity can point at a different database or volume; migrations can make rollback incompatible. For synthetic tests, verify the target and a recoverable backup before migration. On failure, stop and inspect the target; restore an isolated synthetic copy or return to a previous image only if its schema is compatible. Do not operate or reset real systems as part of these checks.

#### Remote configuration and storage

- DEV and PROD must each receive the same pair `CLUB_DEV_HOST` and `CLUB_PROD_HOST`. Use distinct lowercase ASCII DNS names with at least two labels, a letters-only final label and no trailing dot. IP addresses, localhost, URLs and wildcards are not allowed. The internal redirect check does not verify the proxy: confirm HTTPS reaches the login page separately.
- `CLUB_PROJECT_PREFIX` and `CLUB_DB_PREFIX` are independently optional and each defaults to `club`. Each must match `[a-z][a-z0-9]{0,30}` and must not equal `pg`. The remote Compose top-level `name` selects `prefix-env`; the database and role are `prefix_env`. With defaults, DEV uses `club-dev` and `club_dev`.
- The external database and files volumes are named `${COMPOSE_PROJECT_NAME}_database` and `${COMPOSE_PROJECT_NAME}_files`; the socket volume remains unchanged. Never share volumes between environments or installations.

**G16 implemented, confirmed 31.12.2026:** There is no productive deployment. Local and CI identities use fixed `club` names; `CLUB_PROJECT_PREFIX` and `CLUB_DB_PREFIX` independently default to `club` for remote environments. No old-name aliases are supported. Rename operator environment and secret references to the new names. No data or volumes are automatically migrated or deleted. Verify the intended project identity before applying any override.

For an existing installation, record its current project, database, role and volume identities and verify a recoverable backup before changing configuration. Keep the existing data mapped to the intended stack; stop if the expected volumes are missing rather than creating an empty installation. Provision a new installation with its own distinct identities and volumes. Rehearse upgrade and recovery on an isolated synthetic copy. If an upgrade fails, stop and restore the backup or return to the previous image only when its schema is compatible; never attach another stack's volumes as a shortcut.

For GC02, rehearse backup, migration and rollback only on disposable populated synthetic stacks. Check record counts, ownership, storage and host isolation after recovery; refuse missing expected volumes. This rehearsal does not authorize or demonstrate operations on real installations or data.

For disposable `club-check-...` DEV and production test projects, the target design runs migrations as a separate one-shot before starting Gunicorn. The runtime requires `migrate --check`; readiness checks database access and the HTTP redirect. A networkless Django runtime preflight must succeed before the database starts. The local nginx gateway removes its default route before listening and drops privileges; the web bridge is internal and PostgreSQL has no TCP network.

The following separate setup is for repository developer tools, not for starting the application:

On macOS or Linux, use Python 3.14. From the repository root, run:

```bash
make setup PYTHON=python3.14
```

`make setup` installs the tools from `requirements-dev.txt` into `.venv-tools` and installs Git hooks. Use synthetic data only.

The reviewed blank `examples/blsv-export.xls` is allowed only at that exact path and with a pinned SHA-256 digest of its contents. Any approved replacement must be reviewed before updating the digest. This exception grants no other allowances.

## Checks

Run the following from the repository root:

```bash
make check
make test
make docs
```

The T01b check contract separates `make check-repo`, the original non-Docker lint checks including strict mypy, guarded unittest tooling and a strict Zensical build, from the full `make check`: `check-repo`, `test-environments` and `test-local-stack`. The full check includes a locked image build with fresh PostgreSQL, runtime readiness and upgrade, migration drift, type checks and pytest branch coverage reported in logs. Reject empty or skipped suites and clean up disposable resources with traps, including on failure. `make test` runs the unit tests; `make docs` builds the documentation.

For the T01 stack, start `make dev` before `make test-app`, which runs checks and pytest against a separate Django test database through the running local stack. `make test-local-stack` uses its own disposable local Docker project to exercise a fresh build, recreation and persistence. `make test-environments` uses `.venv-tools`, Docker Engine 28+ and Compose 2.33+ to check synthetic environments only. The T01b browser check uses Playwright installed through `make tools` and preinstalled Google Chrome stable headless on the host. It accesses only the dynamic localhost loopback gateway at 390 and 1440 pixels, using isolated synthetic samples. Checks do not deploy the application, use secrets or touch an existing stack.

For G14, `make test-local-stack` (also part of `make check`) runs `app_tests/installations.py::check_installations` after pytest through `tools/test_local_stack.sh`. The probe accepts only its disposable LOCAL smoke project. Within the same web build, Django Client exercises normal music setup and the version 1 demo wizard with operator approvals against independently migrated PostgreSQL test databases. It checks login branding and membership inventory, then rechecks isolation and sessions. Both databases are removed with the smoke volume. This is not a two-server test and does not replace the focused GC01–GC08 tests or outstanding acceptance cases; see the [test contract](TESTS.md#generic-club-acceptance).

Formatting is an explicit, separate operation:

```bash
make format
```

See the [coding guidelines](GUIDELINES.md) and the planned [acceptance criteria](TESTS.md).

## Contributions and releases

Do not commit directly to `main`. Direct commits to `develop` are permitted and must pass the same hooks. Full CI runs for pull requests on `opened`, `synchronize`, `reopened`, `ready_for_review` and `edited`, and for manual dispatch, not automatically on push. Edits revalidate the PR title and base target. A new run supersedes earlier runs for the same PR; manual dispatch runs an independent `manual-check` on the checked-out HEAD. Only a same-repository `develop` to `main` pull request may target `main`. Promotion does not deploy the application. Production release remains a separate manual decision.

Use the commit template when creating a commit:

```bash
git -c commit.template=.gitmessage commit
```

The `commit-msg` hook and CI enforce the header format described in the [guidelines](GUIDELINES.md). Configure the repository settings below before relying on server-side protection; local hooks are not a substitute.

**Bootstrap note:** `make setup` blocks direct commits to `main` immediately. Create the initial baseline on `develop` (or install hooks after the one-time repository import) instead of bypassing hooks. A first push that creates `main` validates only the pushed tip message; a first push that creates `develop` validates the commits beyond `main`.

**Merge commits:** Prefer the validated PR title as the commit subject. When checking existing history, CI recognises GitHub's `Merge pull request #… from …` wrapper only on two-parent merges and validates the embedded PR title instead. It still checks every incoming commit. Direct commits and PR titles must use Conventional Commits; plain `Merge branch ...` messages are not accepted.

**Known limits:** The required `ci-gate` check is defined in this repository, so a pull request can propose changes to the gate itself. Branch protection, required checks and review are the enforcement boundary; treat the workflow as detection, not as a standalone security control. Development dependencies in `requirements-dev.txt` are version-pinned but not hash-pinned; application dependencies use a separate uv lockfile.

### T01c PR and release runbook

**DEV build input:** For a candidate build, use a clean checkout of the CI-approved `develop` commit. Compare `git rev-parse HEAD` with the CI record and supply that full ID as `DEV_REVISION` to DEV Compose (preflight and web). Never override the image value at runtime. DEV rejects missing or malformed IDs (40 or 64 lowercase hexadecimal characters required). The banner reports build metadata, not proof of origin: compare it with the independent CI record and tested image digest. Disposable tests use a synthetic ID, never a release candidate.

**Local synthetic rehearsal** (CI02, ENV03):

1. Record `git rev-parse HEAD` and `git status --short --branch`. Disclose local differences; a dirty checkout is not proof of a released revision.
2. Run `make test-local-stack` with disposable synthetic data. Record the browser results at 390 and 1440 px. The local banner identifies the sandbox, not the commit.
3. Simulate stale evidence: compare a previous record (use `git rev-parse HEAD^` as a stand-in) with the full current ID. Reject a mismatch without changing branches. Do not copy the previous approval.
4. Run `make check` for the current candidate. This repeats the browser smoke and exercises the CI gate with invalid sources and unsuccessful jobs. Recheck the ID and working tree afterwards; discard results if the candidate changed. Neither the local gate tests nor the checkout ID prove remote enforcement or the deployed revision.

**External operator checks:** An authorized operator must verify CI02 server-side protection using the [administrator setup](#github-administrator-setup). Confirm that a direct push to `main` and a PR with a failing `ci-gate` are blocked. Separately, verify ENV03 on the isolated DEV host: HTTPS, isolated cookies, debug disabled, synthetic data and a banner matching the full candidate commit ID. Perform and record the affected browser acceptance against that revision. Stop on a mismatch or revision change and repeat acceptance against the new candidate; local rehearsal is not evidence of these external checks.

Open or update the cumulative same-repository `develop` to `main` PR immediately after pushing checked work. Local testing and PR review do not require a remote host. For DEV acceptance, select a `develop` revision checked by a fresh independent manual CI run. A missing banner revision blocks acceptance just like a mismatch. Before merging, require acceptance of the current candidate and green CI on the current merge result. After a successful independent manual CI run on the checked-out `main` commit, compare the source tree to be released with the accepted candidate; if it differs, retest before release. Merging does not deploy the application. Image digest, backup, migration and rollback belong to the separate manual T01d release process; do not rehearse a live release.

**Evidence template** (record outcomes, not secrets or real member data):

```text
Scope: local synthetic rehearsal / external operator check
Candidate full commit ID:
CI result and current PR merge result:
Browser flows, environment and result:
Mismatch or revision change and retest result:
CI02 protection verification and result:
ENV03 HTTPS, cookies, debug, synthetic data and banner verification:
Operator, date and evidence reference:
Open blockers and next action:
```

Leave external fields unverified until an authorized operator actually checks them.

## GitHub administrator setup

Read-only GitHub API inspection confirmed that the `main` rules require a pull request and `ci-gate`; an actual denial has not been tested. The following manual steps describe the intended configuration. Confirm that the repository's GitHub plan supports the required branch protection features for a private repository.

1. In GitHub, open the repository's **Settings > Branches** and add a branch protection rule matching `main` (or configure an equivalent ruleset). Require a pull request before merging and require status checks to pass. Select the stable `ci-gate` check as required after it is available.
2. Apply the protection to administrators and other bypass-capable roles; do not grant bypass access. Disable force pushes and branch deletion. Verify the effective rules for `main` and that an unapproved or failing change cannot merge.
3. In **Settings > General > Pull Requests**, enable squash merging and configure the default commit message to use the pull request title rather than the default `Merge pull request ...` message. Check the setting for each enabled merge method.
4. If the repository's plan and rulesets support pull request metadata restrictions, optionally enforce the title format there as an additional safeguard. Verify that CI enforces the same-repository `develop` to `main` restriction and that pull requests to both `develop` and `main` run the required checks.

See GitHub's [branch protection documentation](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches) and [merge message configuration](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/configuring-commit-squashing-for-pull-requests).

## Public documentation

The separate `.github/workflows/docs.yml` builds Zensical from `main` only after a push, normally the successful merge of a pull request. A read-only build job uploads only `site/`; a separate job deploys it to the `github-pages` environment. Pull requests do not publish, and the workflow never deploys the application. GitHub Pages source should be **GitHub Actions**. The project site URL is `https://3x3cut0r.github.io/vereinsverwaltung/`.

All Markdown files below Zensical's `docs_dir` are public, including pages not shown in navigation. The only artifact uploaded is the generated `site/` directory. Review every source change as public. GitHub may take a few minutes to finish the first build after merge. Check the `Publish documentation` workflow and the `github-pages` deployment environment for its result.
