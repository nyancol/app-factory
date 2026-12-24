# New app from template — the onboarding checklist

This walks a fresh `node-hello` instantiation through the full App Factory
flow. It is a **checklist that links**, not a second copy of the canonical
procedures: the operator skills and the app-factory docs own their content.
Every step that mutates a live system is applied by the owner or an
owner-approved operator — app-factory (and you) propose and validate, never
apply (see [`../../docs/boundaries.md`](../../docs/boundaries.md)).

Canonical references this checklist links instead of duplicating:

| Topic | Canonical source |
|---|---|
| Manifest semantics, statuses, lifecycle | [`../../docs/manifest.md`](../../docs/manifest.md) |
| Ownership, change flow, secret rules | [`../../docs/boundaries.md`](../../docs/boundaries.md) |
| Backup/restore procedure (canonical) | [`../../docs/backup-procedure.md`](../../docs/backup-procedure.md) |
| OpenBao kit, AppRoles, KV layout, import | `selfhosted-deployments` → `.agents/skills/bao-operator/SKILL.md` |
| Pocket-ID clients, rotation, KV staging | `selfhosted-deployments` → `.agents/skills/potatoid-operator/SKILL.md` |
| Arcane sync + redeploy | `selfhosted-deployments` → `.agents/skills/arcane/SKILL.md` |
| Tunnel/Caddy exposure | `selfhosted-deployments` → `ReverseProxy/TUNNEL.md` |

## The shipped agent skills

The template is born with the base ops skill set the three reference apps
(santa, brick, places) all carry — `app/.agents/skills/`, landed in the new
checkout by `new-app.sh` with the placeholder substituted:

| Skill | Purpose |
|---|---|
| `.agents/skills/ops` | Router: family conventions (secret rules, exit codes, ownership gates) + the index of the runbooks below |
| `.agents/skills/dev-env` | Dev run via the `with-<slug>-dev` launcher — AppRole login → fetch → revoke → exec, no `.env.dev` |
| `.agents/skills/ops-data` | Backup snapshot endpoint + zerobyte volume backups; restore only on explicit owner order |
| `.agents/skills/ops-observe` | RED-signal observability via the LGTM stack, read-only |
| `.agents/skills/ops-preview` | Single preprod slot claim + green verification (agent: verify-only) |
| `.agents/skills/ops-incident` | Prod watch + git-revert rollback (explicit order only) |
| `.agents/skills/ops-runner` | Self-hosted github-runner health watch, read-only |
| `.agents/skills/ops-ship` | Monthly patching inspection + version cut (release PR + tag, human applies; the tag releases and promotes `production`) |

They are **generic operator material**: every app name, host, container and
KV path in them is still the `hello` placeholder. Specializing them is part
of onboarding (step 1). The base set deliberately does not carry the
OpenSpec skill pack (adopted by santa and brick, not places) or the
per-app preprod helper scripts — both are copy-in decisions, recorded as
such when the app needs them.

Decide once, up front (everything else derives from these):

- **slug** (lowercase, e.g. `myapp`) — drives the KV prefixes
  `<slug>/<env>`, role names `<slug>-<env>`, container name, hostname
  `<slug>.patates.club`.
- **repository** (`nyancol/<slug>`), **display name**, **prod PORT**
  (compose default 3000; overriding it means Caddy's upstream and the
  zerobyte webhook origin use the same value — the places precedent).
- **Caddy listener port** for prod (and preprod if used) — the next free
  `:80NN` slot in `ReverseProxy/Caddyfile`, agreed with the owner.
- **backup cron slot** — nightly like the other apps, at an offset that
  avoids their slots; the concrete choice is the owner's.

## 1. Instantiate and validate

- [ ] `bash templates/node-hello/new-app.sh <slug> [target-dir] [display-name]`
      — creates the app checkout (git-initialized) and
      `apps/<slug>/app.json` in this repository.
- [ ] `python3 tools/validate.py apps/<slug>/app.json` — must pass.
- [ ] In the app checkout: `node --test` (smoke suite: healthz, backup
      401/403/200, fail-closed cases) and `npm start` +
      `curl -s localhost:3000/api/healthz`.
- [ ] Adapt the app: real routes replace the demo notes store (`lib/db.mjs`
      and the route table in `server.mjs` are the seams). Keep the
      structure: health endpoint, backup webhook, loader, OIDC skeleton,
      JSON logs, graceful shutdown. `.env.example` stays the env contract
      (field names only).
- [ ] Specialize the shipped skills in `.agents/skills/` — replace the
      `hello` placeholder with the app's names, hosts, containers and KV
      paths, and delete or mark what is not yet true (a runbook that lies
      is worse than a gap).

## 2. Application repository

- [ ] Create the GitHub repository `nyancol/<slug>`, push the checkout
      (the template ships a minimal `ci.yml` — smoke + Docker build — and
      the tag-driven `release.yml` that publishes the GitHub Release and
      promotes `production`, actions pinned by SHA).
- [ ] CI green on main. When the app gains dependencies, adopt the
      santa-grade gates (typecheck, lint, audit at high or worse,
      betterleaks secret scan, Semgrep SAST — copy from `secret-santa`).
- [ ] If the app needs the preprod CI slot: copy the preprod machinery
      (compose overlay, `preprod-preview.yml`, preprod-secrets fetcher)
      from santa/places — the template deliberately ships none of it.

## 3. Identity and secrets (bao-operator)

Follow the **App Factory section of the bao-operator skill**
(`selfhosted-deployments/.agents/skills/bao-operator/SKILL.md`) — it is the
runbook. The template-shaped shape for `<slug>`:

- [ ] Scaffold the kit at
      `OpenBao/openbao/apps/<slug>/` (`bootstrap.sh`, `policies/`,
      `roles/`, `jwt-roles/`, `import-secrets.sh`) from the skill's kit
      templates; PR it into `selfhosted-deployments` (canonical desired
      state) — policies `<slug>-<env>-policy.hcl`, AppRoles
      `<slug>-dev`/`<slug>-prod` (30-day `secret_id_ttl`), JWT role
      `<slug>-preprod` (skip if the app has no preprod tier).
- [ ] Stage the KV sub-secrets — one per source system under
      `secret/<slug>/<env>/` with `custom_metadata`:
  - `app` — fields `app_origin`, `session_secret`
  - `pocketid/client_u2m` — fields `issuer`, `client_id`, `client_secret`
    (staged by the Pocket-ID step below)
  - `backup` — field `hook_secret` (the SNAPSHOT_HOOK_TOKEN; generate a
    fresh random value per env; staged when the backup rollout reaches it)
- [ ] Apply the kit (root-token bootstrap, owner-approved), verify live
      (roles, policies, TTLs).
- [ ] Provision credentials to their standard locations: dev pair →
      `~/.config/openbao/<slug>-dev/`, prod pair → the Arcane-managed
      `<App>/.env` (created in step 6), preprod → nothing stored (OIDC
      federation).
- [ ] Import secret values via `import-secrets.sh` (owner-ordered), verify
      by field inventory only.

## 4. OIDC clients (potatoid-operator)

Follow the **App Factory section of the potatoid-operator skill**
(`selfhosted-deployments/.agents/skills/potatoid-operator/SKILL.md`):

- [ ] One client per consumer per environment — the standard set is
      **test and prod** (display names `<Display> [Test]` / `<Display>`),
      callback URL `https://<slug>.patates.club/api/auth/callback` (and the
      staging callback when the preprod tier exists). Get callbacks from
      the owner before creating.
- [ ] Right after creating each client, create a policy-compliant secret
      (30-day `expiresAt`) and stage it — the auto-created initial secret
      has no expiry and stays as fallback.
- [ ] Stage into KV at `secret/<slug>/<env>/pocketid/client_u2m` (fields
      `client_id`, `client_secret`, `issuer`, `expires_at`).
- [ ] Update the manifest's `identity_providers.pocketid` blocks to the
      verified reality (names/callbacks only — never client secret values).

## 5. Manifest registration (app-factory)

- [ ] Review `apps/<slug>/app.json`: repository/origins/callbacks correct,
      every still-unverified fact `planned` or `gap` with a note, no
      embedded content, no secret-like values (`tools/validate.py` enforces
      all of it).
- [ ] PR into `nyancol/app-factory`, owner review, merge. Statuses flip to
      `current` only later, with dated evidence (step 6+).

## 6. Deploy (Arcane gitops)

Follow the arcane skill for API mechanics
(`selfhosted-deployments/.agents/skills/arcane/SKILL.md`; the live instance
is v3.3.1 — use the `/api/agents/0/...` paths of the live spec):

- [ ] Create the initial `production` branch at the desired baseline —
      current `main` HEAD or the latest release (`git branch production
      <commit> && git push origin production`). It is the branch Arcane
      deploys; `main` merges do not deploy prod.
- [ ] Owner/operator creates the Arcane gitops sync + project for
      `nyancol/<slug>` with branch `production`, autoSync every 5 minutes
      (`syncInterval` 5), `redeployPolicy` `running` built from source,
      `redeployAfterSync` false (composePath `compose.yaml`).
- [ ] Arcane-managed prod env holds only the bootstrap pair
      (`BAO_ROLE_ID`, `BAO_SECRET_ID`) plus structural overrides —
      notably `PORT` if the owner chose a non-default port. No other
      secret value, ever.
- [ ] Sync + redeploy; verify: container running/healthy, boot logs show
      the OpenBao fetch-and-revoke, `GET /api/healthz` → 200 with
      `status ok`, `db ok`.
- [ ] Verify release-gating: the release workflow promotes a pushed `v*`
      tag to `production` (fast-forward only), the `production` branch HEAD
      equals the tag commit, and Arcane redeploys prod past the sync window.
      A `main` merge alone advances nothing in Arcane — it syncs
      `production`, so no deploy happens until a release tag promotes it.
- [ ] Read the sync/project facts from the live Arcane API and fill the
      manifest's `application.platform.arcane` block (the santa block is
      the shape reference; ids/names are read, never guessed).

## 7. Exposure (Caddy route + cloudflared route)

- [ ] PR into `selfhosted-deployments` `ReverseProxy/`: a Caddy site block
      for the agreed listener port (`reverse_proxy <slug>:<PORT>`) —
      including the **exact-path public block** for
      `/api/v1/backup/snapshot` (respond 404 before reverse_proxy, the
      merged santa/brick/places pattern; the approved caller is direct
      zerobyte → container traffic on `caddy_public`) — and the matching
      ingress line in `ReverseProxy/cloudflared/config.yml`
      (`<slug>.patates.club` → `http://caddy:<port>`, catch-all stays
      last).
- [ ] Applied by the standard Arcane ReverseProxy sync + redeploy. Watch
      the gotcha: the tunnel credentials JSON lives outside the synced
      tree (the state dir) and must stay readable by the cloudflared
      container user — the image's non-root uid is 65532, so if the
      container is ever hardened to run non-root, the state-dir JSON needs
      matching ownership/perms (it currently runs as root, reading the
      owner-mode file fine). `TUNNEL.md` owns the details.
- [ ] Verify: the public hostname answers (healthz through the tunnel),
      the public hook path answers 404. Record the route in the manifest's
      `operations.exposure` — `current` only with dated evidence, per
      `docs/manifest.md`.

## 8. Backup rollout (zerobyte)

`docs/backup-procedure.md` is the canonical procedure; the app-side part is
already built (the snapshot endpoint ships in the template). The remaining
stages, in the proven order:

- [ ] **Endpoint precheck** — from a container on `caddy_public`:
      `POST http://<slug>:<PORT>/api/v1/backup/snapshot` with the staged
      bearer token → 200, integrity ok; without it → 401/403; publicly →
      404 (step 7's block must be live first).
- [ ] **Desired-state PR** (`Backups/compose.yaml` +
      `Backups/provisioning.json`): the `<slug>` volume external and
      mounted read-only into zerobyte, the repository and volume entries,
      and the webhook origin appended to `WEBHOOK_ALLOWED_ORIGINS`
      (`http://<slug>:<PORT>`; `WEBHOOK_TIMEOUT=60` stays). Merging only
      file-syncs (the Backup sync's redeployPolicy is `never`) — the apply
      is the separate owner-approved manual sync + redeploy/recreate.
- [ ] **Job settings** (owner-managed — provisioning does not cover jobs):
      enabled cron at the agreed slot (Europe/Paris), keepLast 10 (or the
      owner's choice), **include `/app-backup.db`** (plus any real app
      media dirs), **exclude the live `app.db`/`-wal`/`-shm`**, retries,
      and the pre-backup webhook `http://<slug>:<PORT>/api/v1/backup/
      snapshot` with bearer auth (token from `secret/<slug>/prod/backup`,
      field `hook_secret`).
- [ ] **Verify** — trigger a manual task; the snapshot must contain the
      include set and nothing excluded; then record `coverage`/`schedule`/
      `retention` evidence in the manifest (the block flips to `current`
      only per the procedure's rules).
- [ ] **Alerting** — the Discord destination's warning/failure assignment
      for the new schedule (start/success intentionally silent).
- [ ] **Rehearsal before trust** — scratch restore into an empty temp
      volume, integrity check, health check, teardown; only then does
      `restore.rehearsed` become true, with evidence.

## 9. Day-2 duties (the ones that keep this honest)

- [ ] **Rotation calendar entries**: Pocket-ID client secrets (30-day
      expiry, overlap-safe rotation via the potatoid-operator procedure),
      AppRole SecretIDs (30-day TTL, value-based rotation via the
      bao-operator procedure), the backup webhook token (per env).
- [ ] **Freshness reporting**: newest snapshot age + last schedule status
      at the app runbook's cadence (counts and verdicts, never row
      contents). The separate freshness probe is deferred platform-wide by
      owner decision — run-failure alerting is the live channel.
- [ ] **Restore rehearsal**: yearly after the first, on owner order.
- [ ] **Keep the skills honest**: the `.agents/skills/` runbooks are the
      day-2 contract — when reality changes (ports, thresholds, scripts),
      update them in the same change.
- [ ] **Keep the manifest current**: statuses flip with fresh dated
      evidence, gaps stay visible until closed, and `operations.build`/
      `release`/`observability` follow the app as it grows (the template's
      honest gaps are a starting point, not a license to look away).
- [ ] **Offboarding** (when the day comes): currently a platform gap —
      reverse step 3/4/6 explicitly (revoke identities, remove KV
      sub-secrets, remove clients, remove the Arcane project) and retire
      the manifest; app-factory owns designing that runbook.

## Definition of done

The app is "onboarded" when all of these hold:

- [ ] `python3 tools/validate.py apps/` green with the new manifest;
- [ ] CI green in the app repository; the release workflow runs green and a
      release tag advances `production` with Arcane redeploying;
- [ ] prod container healthy with `platform.arcane` facts recorded from a
      live read (branch `production`, redeployPolicy `running`);
- [ ] `healthz` verified through the public route; hook path publicly 404;
- [ ] a fresh verified zerobyte snapshot with the full include set, alert
      assignment live, scratch rehearsal passed and recorded;
- [ ] rotation calendar entries exist; the manifest's statuses match
      reality, with evidence.
