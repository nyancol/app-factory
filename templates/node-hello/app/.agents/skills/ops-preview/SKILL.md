---
name: ops-preview
description: Deploy a branch to the single preprod preview slot and verify it green for requestor validation. Mutates preprod — invoke explicitly.
disable-model-invocation: true
---

# Hello Preview Skill

> Guardrail: agents use this skill verify-only. Never add the `preview`
> label, never evict another branch's slot, never tear down a preview you
> did not claim. Prepare the claim/teardown commands; the human executes.

Deploy a branch to the single staging slot for requestor validation. The
slot file records `SLOT_BRANCH` / `SLOT_SHA` / `SLOT_SINCE` /
`SLOT_VALIDATED` — the slot is a scarce shared resource: evicting another
branch's preview is an owner decision, never an agent task.

## Secrets: federation, not storage

Preprod holds **no stored long-lived credential** (the App Factory
standard): the CI job mints a GitHub Actions OIDC JWT (job-level
`id-token: write`, `environment: preprod`) and exchanges it at OpenBao's
JWT auth role `hello-preprod` for a short-lived token. A local run without
OIDC uses an explicitly handed-over token and skips the exchange — never a
fallback credential file.

## Green verification (all must hold)

- Preprod container running and healthy.
- `GET /api/healthz` → 200 with `status ok`, `db ok`.
- OIDC login redirects (a 503 `auth_not_configured` means OIDC is not
  configured in the preprod env yet — set it or skip explicitly, never
  silently).
- Backup endpoint fail-closed: the snapshot path answers 401/403 without
  the staged preprod token.

## Machinery

The preprod machinery (compose overlay, preview workflow, secrets fetcher)
is deliberately not shipped by the factory template — the onboarding
checklist owns copying it from the reference apps once the tier lands.
When it does, point this skill at the concrete scripts and delete this
paragraph.
