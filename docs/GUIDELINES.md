# Coding guidelines

## Code and verification

- Follow `.editorconfig` and PEP 8 for Python. Ruff uses a 100-character line length; keep mypy strict.
- Use English for filenames, identifiers, code, comments, logs and tests. Use `snake_case` for modules and functions, `PascalCase` for classes and `UPPER_CASE` for constants. Preserve external field names at the import boundary. Keep user-facing text translatable.
- Keep Django views thin. Check access on the server for lists, direct requests and downloads. Pass the effective date into domain functions; use integer cents or `Decimal`, never binary floats. Enforce unique financial allocations in database transactions, not just form validation.
- Prefer small domain functions with explicit inputs and outcomes. Keep business decisions traceable to the [club rules](RULES.md); do not silently invent money-related defaults.
- Add tests for money calculations, dates and authorization, including boundary and failure cases. The [acceptance criteria](TESTS.md) describe planned behavior, not completed application tests.
- Keep logs useful without recording personal data, bank details, credentials or other sensitive information. Use synthetic data in tests and documentation.
- Run `make check` before proposing changes. Use `make format` only as an explicit formatting step; see [development](DEVELOPMENT.md) for the local workflow.

## Commit messages

Write a meaningful English imperative header using `type(scope)!: description`. The scope is optional and, when present, uses lowercase kebab-case with digits allowed. The `!` is optional and marks a breaking change. The entire header is limited to 100 characters. Separate any body from the header with a blank line.

Allowed types: `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`, `chore`, `revert`. The local `commit-msg` hook and CI enforce the format. See the [Conventional Commits specification](https://www.conventionalcommits.org/en/v1.0.0/).

```text
fix(fees): exclude manually exported periods from the December run
docs: explain how to restore a development database
feat(import)!: require a stable member identifier

BREAKING CHANGE: older exports must supply a verified identifier mapping.
```

The allowed types, casing, length and rejection of placeholders like `wip` are project conventions. Reviewers still check that the summary describes the change and the body explains why. Keep personal data and credentials out of commit messages and PRs.
