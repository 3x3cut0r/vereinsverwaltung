---
description: Use when reviewing changes and test coverage (no arguments). Do NOT use for fixes.
agent: build
---
Input arguments: $ARGUMENTS

Rules: Accept no arguments. Compare the working tree including new files and task status against AGENTS.md and docs/TESTS.md. Run isolated local checks. Review permissions, duplicate collections, XML profiles, privacy, migrations and scope. Do not edit project files or connect to external demos or banks.

Skip task publication: do not stage, commit, push or modify pull requests.

Output requirements: Reply in German. Rank findings by severity with paths, reproduction steps and missing tests. Missing tests are not a pass.
