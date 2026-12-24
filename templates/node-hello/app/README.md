# hello

A complete, minimal Node service instantiated from the **app-factory
node-hello template** (`nyancol/app-factory` → `templates/node-hello/`).
Zero npm dependencies — Node's standard library, `node:http` and
`node:sqlite` — so the value is the production structure, not the features.

## What is already wired

- `GET /api/healthz` — JSON health endpoint (`status` + `db`), used by the
  container healthcheck and the operator's post-deploy check.
- `POST /api/v1/backup/snapshot` — the App Factory backup webhook contract:
  bearer-token gated (fail-closed 404 when unset, 401 without a token, 403
  with a wrong token), writes an app-consistent SQLite snapshot
  (`VACUUM INTO` → fsync → `PRAGMA integrity_check` → atomic rename) to a
  known path; the zerobyte job includes the snapshot and excludes the live
  db/wal/shm.
- OpenBao at boot (`docker/prod-entrypoint.mjs`) — AppRole login, fetch the
  per-env KV sub-secrets, revoke the token, exec; fail closed on an invalid
  pair or missing required values; pass-through without the pair (dev).
- Pocket-ID OIDC skeleton (`lib/oidc.mjs`) — optional via `OIDC_MODE`
  (`auto` = on in production, unauthenticated dev; `required` = fail closed;
  `off` = the explicit dev-only mode).
- Ops hygiene — structured JSON logs to stdout, per-request logs, JSON error
  handling, graceful shutdown (SIGTERM/SIGINT), multi-stage non-root
  Dockerfile with a healthcheck, compose with the shared external networks
  and an env-driven `PORT`.
- Release workflow (`.github/workflows/release.yml`) — a `v*` tag verifies
  package version and `CHANGELOG.md` entry, runs the smoke suite, builds the
  Docker image, attaches an SPDX SBOM, publishes the GitHub Release, then
  fast-forwards the `production` branch. Arcane syncs `production` and
  redeploys prod; `main` merges do not deploy prod.
- `.agents/skills/` — the base ops runbooks every App Factory app is born
  with (router, dev-env, data, observe, preview, incident, runner, ship),
  still speaking the template placeholder — specialize them to the app
  during onboarding.

## Local development

```bash
node --test          # the smoke suite: healthz, backup 401/403/200, fail-closed
npm start            # http://localhost:3000 (unauthenticated dev mode)
curl -s localhost:3000/api/healthz
```

The full variable contract lives in `.env.example` (field names only).
For the OpenBao-backed dev flow use the `with-<app>-dev` launcher the
bao-operator kit provisions instead of an env file.

## Deployment contract

- Production Arcane GitOps syncs the `production` branch (every 5 minutes,
  redeployPolicy `running`, built from source); that branch is advanced only
  by the tag-driven release workflow after the GitHub Release is published.
- `compose.yaml` attaches `caddy_public` (proxy + zerobyte reach the
  container as `http://hello:<PORT>`) and `openbao_default` (the boot loader
  reaches OpenBao as `http://openbao:8200`), keeps data in the `hello-data`
  named volume at `/data`, and publishes no host port.
- The backup snapshot endpoint is internal-only by contract: zerobyte calls
  it directly on the shared network; the public Caddy route for the exact
  path must be blocked before the endpoint is activated (the santa/brick/
  places pattern — see the onboarding checklist).
- Restore sequence (matches `docs/backup-procedure.md`): stop the container →
  quarantine the old db and sidecars (`app.db`, `-wal`, `-shm`) → place the
  restored snapshot at `DATABASE_PATH` → `PRAGMA integrity_check` on a
  read-only handle → start → `/api/healthz` must answer 200 with db ok.
  Restores run only on explicit owner order, rehearsal first.

## Adapting the template

Replace the demo store and routes with the real app (the seams are
`lib/db.mjs` and the route table in `server.mjs`), keep the structure:
health endpoint, backup webhook, OpenBao loader, OIDC skeleton, JSON logs,
graceful shutdown. The onboarding checklist that turns this checkout into a
fully wired App Factory app lives in the app-factory repository:
`templates/node-hello/ONBOARDING.md`.
