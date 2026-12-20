---
name: ops-runner
description: Health watch for the single self-hosted github-runner that drives the preprod preview loop. Use when preview CI runs are stuck, missing, or the runner container looks unhealthy. Read-only.
---

# Hello Runner Skill

The preprod preview loop depends on the single self-hosted `github-runner`.
Check: container alive + every open `preview` PR has a `preprod-preview`
run on its current head (stuck = non-completed run older than 15m).

Exit codes follow the family check convention (`ops` router skill):
`0` = green, `1` = red, `2` = indeterminate.

Read-only: report what you see; restarting or replacing the runner is an
owner action. This skill matters only once the app adopts the preprod
preview machinery (see `ops-preview`).
