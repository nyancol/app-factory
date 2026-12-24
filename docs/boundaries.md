# Repository boundaries and change flow

This document is the charter of `app-factory`: what it owns, what it must
never become, and how changes flow between the repositories it coordinates.
The same rules are enforced mechanically by `tools/validate.py` for
everything a manifest can express; everything else is enforced by review.

## The ownership contract

Four repositories with four distinct jobs:

| Repository | Owns | Must not do |
|---|---|---|
| `nyancol/selfhosted-deployments` | Arcane deployment desired state and OpenBao desired state: canonical per-app policies, AppRoles, JWT roles, bootstrap and import configuration, shared platform compose (OpenBao, LGTM, Backups, ReverseProxy, runner). | — |
| each application repository (e.g. `nyancol/secret-santa`) | Application source, Dockerfile, docker compose files, migrations, tests, and the environment contract (`.env.sample`, entrypoint, workflows). | — |
| `nyancol/app-factory` (this repository) | Reusable onboarding, CI/CD, identity, release and operating workflows; manifest schemas; validation; templates; cross-repository orchestration. | Must NOT become a second canonical home for OpenBao HCL/JSON, application compose files, or application source. |
| nowhere (no repository) | Actual secret values. | Secrets never belong in any Git repository. References, paths, field inventories and non-secret metadata are allowed. |

Canonical means: the file in the owning repository is the only version that
is true. Anything app-factory holds is a pointer to it plus facts *about* it
(names, statuses, evidence), never a copy.

## Non-goals for app-factory

- No OpenBao policy/role/JWT-role content, inline or verbatim. Manifests
  reference `OpenBao/openbao/apps/<app>/...` in the deployments repository.
- No application compose content, Dockerfile contents, or application
  source. Manifests reference the files by repository and path.
- No `.env` content beyond field-name inventories (names only, never values).
- No live mutations. app-factory does not apply manifests, provision
  identities, deploy, sync, redeploy, or rotate anything. It proposes and
  validates; the owning repositories and the owner's approved operators act.

## Change flow

1. **Propose.** app-factory proposes a change to canonical content by opening
   a PR in the *owning* repository (e.g. a policy change lands as a PR in
   `nyancol/selfhosted-deployments`, an app change as a PR in the app
   repository). It does not silently apply changes to other repositories.
2. **Review.** The owning repository's owner approves or rejects the PR.
3. **Apply.** The owning repository's own flow applies it (Arcane sync for
   deployment state, the OpenBao bootstrap scripts for identity, app CI for
   application code).
4. **Verify.** The applying system exposes evidence (Arcane runtime state,
   health endpoints, workflow runs); the app-factory manifest records that
   evidence with a verification date.
5. **Record.** The manifest is updated in app-factory to match the new
   verified reality — never ahead of it.

Live provisioning, deployment, and destructive actions (restore, revoke,
delete, rotate) additionally require explicit owner approval. The owner's
operators (for example the OpenBao and Pocket-ID operator bots) work only on
explicit orders; app-factory work products may *prepare* such actions but
never execute them.

## Secret handling

- No secret values in manifests, examples, tests, fixtures, logs, or PR
  bodies. The validator rejects credential-shaped values and configuration
  embeddings; the pre-commit of the owning repositories (e.g. betterleaks)
  provides a second line of defense.
- Allowed: secret *paths* (`santa/prod/app`), field-*name* inventories
  (`client_id`, `client_secret`, ...), credential *locations* (where a
  bootstrap pair lives), and non-secret metadata (expiry dates, versions,
  counts).
- Finding a secret in any repository is a blocker: report it to the owner,
  never copy, commit, print or reformat it.

## Canonical environment model

- Environments are `dev`, `preprod`, `prod`. Canonical, case-sensitive,
  enforced by the schema and validator.
- **preprod is the test tier.** Existing paths, GitHub environments, Vault
  role names and KV prefixes already say `preprod` (e.g. the OpenBao JWT
  bound claim `environment: preprod`, the GitHub environment `preprod`,
  KV `santa/preprod/*`). They must not be silently renamed to `test`.
  Owner-chosen *display* names (Pocket-ID clients suffixed `[Test]`) are
  labels, not environment names.
- One environment block per tier per app; unknown environment keys are
  rejected.

## Identity model

One OpenBao identity per app per tier, with the tier-appropriate auth:

- **dev — AppRole plus a credential loader.** The app holds an AppRole
  (e.g. `santa-dev`) whose credentials live in a bot/developer home outside
  every repository. A local launcher logs in, fetches the tier's KV
  sub-secrets, revokes the token immediately, and execs the command with the
  values in process memory. No `.env` files in worktrees.
- **preprod — GitHub OIDC/JWT federation, no stored long-lived credential.**
  The CI workflow mints a short-lived JWT (job-scoped `id-token` permission
  and a GitHub environment), exchanges it at OpenBao's `auth/github` mount
  under a role whose bound claims pin the repository, the environment and the
  exact workflow ref, and receives a token that lives minutes.
- **prod — AppRole plus a workload loader.** The scheduler (Arcane) holds
  the bootstrap pair; the app's entrypoint performs AppRole login, fetches
  the tier's KV sub-secrets, revokes the token, deletes the SecretID from the
  child environment, and execs the app. With the pair present the loader
  fails closed (invalid or half a pair, or a missing required value, abort
  the boot); without any pair it passes through to the wrapped command, and
  the app's own production config check is the backstop — pass-through at
  the entrypoint level is recorded as a gap in the manifest.
- Secrets are stored per source system as KV sub-secrets under
  `secret/<app>/<env>/` (one sub-secret per consumer, e.g. `app`,
  `pocketid/client_u2m`, `resend`), with KV custom metadata (`type`, `app`,
  `env`, `source`, `owner`).

## Platform practices (verified facts, not universal claims)

The statements below were verified on 2026-12-19/20 against the live systems
and the owning repositories, with the deployment practice re-verified on
2026-12-24. They are the owner's current practice — do not generalize them
beyond this platform without re-verification:

- **30-day secret expiry.** Pocket-ID client secrets are created with a
  30-day `expiresAt` (owner policy since 2026-12-08); OpenBao AppRole
  SecretIDs carry a live `secret_id_ttl` of 2592000 (30 days), read from the
  live role configuration on 2026-12-20. Secrets that predate the policy have
  no expiry and are pruned after the next rotation.
- **Overlap-safe rotation.** Pocket-ID accepts multiple active client
  secrets; rotation adds a new secret, stages it into KV, and prunes the old
  one only after the consumer is confirmed working. Old deployments keep
  working until they re-read.
- **Secrets delivery.** OpenBao KV v2 under mount `secret`; per-app/per-env
  prefixes; loaders fetch-and-revoke (no long-lived tokens in workloads).
- **Deployment.** App production Arcane GitOps syncs track the app
  repository's `production` branch (autoSync every 5 minutes — `syncInterval`
  is minutes — `redeployPolicy`: `running`, `redeployAfterSync`: false, built
  from source; `pullImageAfterSync` is false for santa and places and true
  for brick; verified live 2026-12-24). The `production` branch is
  fast-forwarded only by the app's tag-driven release workflow after the
  GitHub Release is published; `main`-branch merges do not deploy prod.
  Rollback is a `git revert` on `main` followed by a new patch release tag
  promoting the revert. No deploy credential is added to app repos (the
  release workflow uses only the workflow's `GITHUB_TOKEN` with
  `contents: write`). OpenBao config files sync into the OpenBao project but
  the bootstrap that applies them runs manually.
- **Observability.** One shared LGTM stack (`Lgtm/compose.yaml`), OTLP over
  the shared `telemetry` network at `http://lgtm:4318` (loopback-only for
  host-run instances), instances distinguished by `service.name` and
  `deployment.environment` resource attributes.
- **Backups.** zerobyte (restic) snapshots volumes nightly to Pi-side REST
  repos, and restores run only on explicit order, rehearsal first — the
  current inventory (verified read-only on 2026-12-20) covers vaultwarden,
  immich, pocket-id, places and LGTM. Coverage is per app and per volume:
  a backup a runbook mentions but zerobyte does not have does not exist.
  App manifests record backup as a gap until a fresh snapshot proves it.
  The reusable per-app procedure (inventory, include sets, scheduling,
  retention, restore verification, status rules) lives in app-factory:
  [`docs/backup-procedure.md`](backup-procedure.md) — Santa's manifest
  instantiates it first.

## Known platform drift observed during verification

Recorded 2026-12-20 so it is not silently lost; each item is a proposal for
the owning repository, not something app-factory can fix itself:

- The OpenBao tooling policies in the deployments repository still contain
  the three pre-consolidation operator AppRoles (`arcane-operator`,
  `bao-operator`, `pocketid-operator`), but the operator skills state those
  AppRoles were revoked on 2026-12-19 in favor of a merged `super-operator`
  identity whose policy is not (yet) committed to the repository.
- The Arcane operator skill documents Arcane v2.17.3 API paths
  (`/api/environments/0/...`); the live instance is v3.3.1 and the API has
  moved to `/api/agents/0/...`. Skills referencing the old paths need
  updating in the owning repository.
- The local `selfhosted-deployments` checkout was behind `origin/main`
  (LGTM stack and Backups provisioning landed only on the remote); all
  verification of those files used `origin/main`.
