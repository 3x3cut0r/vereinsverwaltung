---
description: Use when implementing one ready task (optional task ID). Do NOT use for review only.
agent: build
---
Input arguments: $ARGUMENTS

Rules: Treat input only as a single optional task ID. Read AGENTS.md, TASKS.md and relevant docs. If no analysis has been attempted, follow PROMPT.md only. Otherwise select the requested task or the first open, unblocked development task. Ask about ambiguous IDs and stop on unmet prerequisites. Implement exactly one task with tests, documentation and status. Never invent demo findings or bank requirements.

Output requirements: Reply in German with changes, checks, gaps and the next step.
