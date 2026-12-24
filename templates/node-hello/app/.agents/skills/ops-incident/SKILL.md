---
name: ops-incident
description: Prod incident handling for "hello" — prod health/version watch and the git-revert rollback runbook. Use when prod looks down, prod version drifts from the latest release / production branch HEAD, or a rollback is explicitly ordered.
---

# Hello Incident Skill

> Guardrail: incident rollback is the ONLY path that pushes to `main`
> directly (`git revert` + push on explicit owner order), followed by a new
> patch release tag that promotes the revert to `production` and prod.
> Still never merge a PR, never claim preprod, never push `v*` tags, never
> force-push or rewrite `production`, never move a tag. Runs ONLY on explicit
> owner order; otherwise assess + prepare commands, do not execute.

Prod health + version watch and git-revert rollback. The agent verifies and
prepares — Arcane owns deploys. Rollback runs ONLY on explicit owner order.

## Prod green (all must hold)

- `GET https://hello.patates.club/api/healthz` → 200 with `status ok`,
  `db ok`.
- Running version equals the latest release / `production` branch HEAD past
  the sync + build grace window (Arcane syncs `production` every 5 minutes —
  `version-stuck` with expected-vs-running versions otherwise). Prod does
  not track `main`: `main`-branch merges do not deploy prod.
- Boot logs show the OpenBao fetch-and-revoke; OIDC discovery ok and login
  not answering 503 when `OIDC_MODE` requires auth.
- No sustained 5xx (RED lens from `ops-observe`).
- Container `PORT` matches the Caddy `reverse_proxy hello:<PORT>` target —
  health passed at the declared URL catches env-to-Caddy drift.

## Rollback (explicit owner order ONLY)

`git revert <bad commit>` + push to `main`; then the human pushes a new
patch release tag (`vX.Y.Z+1`) whose release workflow promotes the revert to
the `production` branch; Arcane syncs and redeploys; verify prod green
again. Never force-push or rewrite `production`, never move a tag, never
rebase `main`.

## Assessment template (evidence-backed, never secrets)

```
[PROD RED] <cause: down|version-stuck|oidc-config|5xx|exporter-break>
health: <body or unreachable>
running: <version>  expected(production): <sha>  since: <UTC time>
logs: <tail excerpt, secrets redacted>
```
