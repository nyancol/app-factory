---
name: ops-ship
description: Monthly patching inspection (Dependabot + SAST, read-only) and version cuts (release PR + tag) for "hello". Mutates releases — invoke explicitly.
disable-model-invocation: true
---

# Hello Ship Skill

> Guardrail: agents use this skill prep-only. Prepare the release branch/PR
> and the post-merge `git tag vX.Y.Z && git push` commands; never push a
> `v*` tag, never merge the release PR, never move a pushed tag. The human
> merges and pushes tags.

Monthly patching inspection (read-only) and version cuts (release PR +
tag). Patching never merges, rebuilds, or deploys; releases never bundle
feature code with the version bump and never move a pushed tag.

## Part 1 — patching inspection (read-only)

- Open Dependabot PRs (per `.github/dependabot.yml`, once the app has one)
  plus the latest SAST run on `main` (once the app adopts the full CI
  gates). Open Dependabot PRs are informational, never a red by
  themselves; a SAST failure on `main` is the red (it blocks the monthly
  train).
- Never merge a dependency PR without the full drill: audit + review,
  base-image rebuild, tests green. Patching never deploys prod — a merge to
  `main` does not advance `production`; only the release tag workflow does
  (Arcane syncs `production` every 5 minutes and redeploys prod).

## Part 2 — version cut

- Release PR: version bump and `CHANGELOG.md` entry only, no feature code.
- After the human merges it, the human pushes the `vX.Y.Z` tag; CI builds,
  publishes the GitHub Release, and the release workflow fast-forwards the
  `production` branch to that release commit. Arcane syncs `production` and
  redeploys prod (main-branch merges do not deploy prod).
- Never move a pushed tag; releases are immutable. A bad release is fixed
  by the next one (or an `ops-incident` rollback), never by rewriting.
- Post-release verification (read-only): the Release workflow run is green;
  the `production` branch HEAD equals the release tag commit SHA; Arcane's
  sync for the app reports that same commit and the prod runtime/health is
  green past the sync + build grace window.
