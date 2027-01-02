# Vereinsverwaltung

Self-hosted membership and department management for one club per installation. The [reference club's fee rules and proposed legacy field mappings](docs/RULES.md#club-policy-boundaries-g13) are not application defaults.

**Development status:** Club branding and registration policy are configurable. The [synthetic reference package](docs/ARCHITECTURE.md#synthetic-reference-package) supports explicit fresh non-production import; see [demo provisioning and reset](docs/DEVELOPMENT.md#demo-provisioning-g11).

G09 defaults registration to disabled, including on upgrades, with an optional single domain managed in the club profile. Production signup remains blocked; see the [decision and acceptance cases](docs/RULES.md#registration-policy-g09).

Each installation can store one club name and short name. Titles and login use the name, navigation uses the short name, and unconfigured installations use neutral branding. After setup, active application administrators can edit the names and optional logo together in the German-language Vereinsprofil at `/club/profile/`; see [profile behavior](docs/ARCHITECTURE.md#one-club-per-installation). The `/setup/` wizard supports fresh installations and existing upgrades; see [setup and operator approval](docs/DEVELOPMENT.md#club-setup). Installation state grants no setup permissions.

Run `make dev` with Docker Engine 28+ and Compose 2.33+ to start the [local sandbox](http://127.0.0.1:8000/) noninteractively, without automatic data. Existing data is preserved. On a fresh installation, use `/setup/` for normal setup or approved demo import, or run `make dev-demo` to import the demo directly in the terminal. See [local setup and checks](docs/DEVELOPMENT.md#local-setup).

`make dev-demo` imports an extended LOCAL demo with the reference club's crest, 100 synthetic members (including a former member) and six tariffs. It creates nine local logins with one shared test password. Use `developer@example.invalid` for all application roles or [test each role separately](docs/DEVELOPMENT.md#demo-provisioning-g11).

To start over, run `make reset` and confirm with `club_local`, then run `make dev-demo` again. **This permanently deletes all local application data, including accounts and your own changes.**

T02 adds session login and role-scoped navigation. Manage accounts at `/accounts/`; the [legacy demo accounts](docs/DEVELOPMENT.md#local-synthetic-account) are not created on startup. T02a adds scoped, read-only roster projections, not the T03 membership model; see [access boundaries](docs/ARCHITECTURE.md#t02-access-boundaries). Use synthetic data only. Production self-signup is disabled pending mail authorization and delivery throttling.

After rebuilding with `make dev`, use `make dev-password` to [reset the legacy shared local demo password](docs/DEVELOPMENT.md#local-synthetic-account); it is not for demo imports.

T03 covers member lists, search, details and membership changes. Administrators have read access and manage fields; membership users edit members. Restricted access requires both membership and treasurer roles. See the [T03 scope](docs/ARCHITECTURE.md#t03-membership-scope) and [test mapping](docs/TESTS.md#t03-membership-test-mapping).

The [member workspace](docs/MEMBERS.md#find-and-view-members) links to assigned contracts when permitted. `Zur Liste` returns to the selected search result.

T04 implements [contracts](docs/MEMBERS.md#t04-contracts) with dated individual and family assignments, independent payers and mandate evidence. It does not calculate fees. IBAN handling is a separate follow-up.

Treasurers can [configure tariffs and check annual fees](docs/MEMBERS.md#t05-fees) for a single contract without creating a charge.
See also [age-change target tariffs](docs/MEMBERS.md#t06b3-age-change-target-tariffs).
Treasury can [set the effective date rule](docs/MEMBERS.md#t06b4-age-change-timing) without triggering a transition.

[T05a collection planning](docs/MEMBERS.md#t05a-collection-planning) is implemented with provisional dates; it does not authorize or perform collection.

[T05b vouchers](docs/MEMBERS.md#t05b-vouchers) support confirmed fee credits and manual submission tracking. Programme rules and externally held references require treasury review; submission and reimbursement remain manual.

The [T06 import](docs/MEMBERS.md#t06-import) implements a neutral, source-specific mapping with preview and confirmation. Use synthetic input only for development and testing; implementation does not establish production acceptance.

## Start mit OpenCode

1. ZIP inklusive versteckter Ordner im Repo-Root entpacken. OpenCode dort mit `opencode` starten. Ein eigenes Modell ist nicht vorgegeben.
2. Restart OpenCode after command changes. For T00 analysis and documentation only, run `/project-start` or paste `PROMPT.md`. The external demo requires an interactive browser; see [demo research](docs/DEMO.md).
3. Review `docs/DEMO.md` and `TASKS.md`. Run `/project-next` for one ready task or specify its ID, for example `/project-next G02`.
4. Run `/project-check` to review changes and tests without editing project files.

## Development and release plan

Develop and test locally with synthetic data. Push checked changes to `develop` and maintain one cumulative same-repository `develop` → `main` pull request. G17 runs full CI on eligible pull requests, including edits, or manual dispatch, not automatically on push; see the [CI contract](docs/ARCHITECTURE.md#from-a-change-to-a-release). The separate documentation workflow runs on pushes to `main`. Neither deploys the application. The protected DEV host is for shared browser acceptance before merging, not for pushing code. Production on the club VPS requires a separate manual release.

Run `make tools PYTHON=python3.14` to install the test tools. `make check` also needs Docker and Google Chrome stable. It builds disposable stacks, checks migrations and exercises the sandbox in a browser. Use `make check-repo` for a quick check without Docker; this is not full acceptance.

See the [environment and release design](docs/ARCHITECTURE.md), [implementation plan](TASKS.md), [acceptance criteria](docs/TESTS.md), [development guide](docs/DEVELOPMENT.md) and [coding guidelines](docs/GUIDELINES.md). The [T01c runbook](docs/DEVELOPMENT.md#t01c-pr-and-release-runbook) separates local rehearsal from operator verification of branch protection and HTTPS DEV. The release rehearsal (T01d) remains planned.

DEV image builds require `DEV_REVISION` (the full tested commit ID). Local development needs no revision setting.

DEV and production require distinct `CLUB_DEV_HOST` and `CLUB_PROD_HOST` values and existing project-specific volumes. Check the [upgrade and isolation requirements](docs/DEVELOPMENT.md#remote-configuration-and-storage) before starting either stack.

G16 uses fixed `club` identities for local and CI and independently configurable `CLUB_PROJECT_PREFIX` and `CLUB_DB_PREFIX` for remote environments, both defaulting to `club`. There are no old aliases or automatic data or volume migration or deletion. Operators must rename environment and secret references; see the [operator guidance](docs/DEVELOPMENT.md#remote-configuration-and-storage).

## Documentation quickstart

Start with the [member guide](docs/MEMBERS.md) for current features. The [reference examples](docs/index.md#reference-examples) document club policies and external workflow research separately.

Membership managers can open `/reports/birthdays/`, select a date and enter completed ages such as `30, 40` to preview and download the [birthday list](docs/RULES.md#date-based-lists-r03r04-r07r08) as Excel. Membership anniversaries are separate.

Browse the [documentation in Git](docs/index.md). Set up local developer tooling as described in the [development guide](docs/DEVELOPMENT.md), then start [Zensical](https://zensical.org/docs/) locally:

```bash
.venv-tools/bin/zensical serve
```

Build the documentation with strict checks:

```bash
make docs
```

Git tracks the Markdown sources, not the generated `site/` directory. After the GitHub Pages workflow is merged into `main` and its deployment succeeds, browse the public site at [3x3cut0r.github.io/vereinsverwaltung](https://3x3cut0r.github.io/vereinsverwaltung/).

[OpenCode-Projektregeln](https://opencode.ai/docs/instructions) · [Befehle](https://opencode.ai/docs/commands) · [Dependabot](https://docs.github.com/en/code-security/reference/supply-chain-security/dependabot-options-reference)
