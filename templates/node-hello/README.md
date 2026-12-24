# node-hello — the App Factory Node service template

A reusable template for **starting a new Node application with the least
possible effort while already carrying the production qualities the App
Factory standard requires**. The instantiating app begins its life with the
same shape the three reference apps (santa, brick, places) run with — health
endpoint, OpenBao-backed identity, optional OIDC login, the backup snapshot
contract, a compliant container story — instead of growing them later.

Everything here is a template: nothing in it is deployed, registered or
live. The example manifest (`app.json`) is *not* a fourth application under
`apps/` — it validates against the same schema and validator as the real
manifests but stays inside the template as the worked starting point.

## What the template carries

| Standard quality | Where in `app/` |
|---|---|
| `GET /api/healthz` JSON health endpoint (status + db), used by the container healthcheck and post-deploy checks | `server.mjs` |
| Backup snapshot endpoint `POST /api/v1/backup/snapshot` — bearer-token gated (fail-closed 404 when unset, 401 no auth, 403 wrong token, 200 with the staged token), writes an app-consistent SQLite snapshot (`VACUUM INTO` → fsync → `PRAGMA integrity_check` → atomic rename) to a known path; the zerobyte job then includes the snapshot and excludes the live db/wal/shm | `lib/backup.mjs`, `lib/db.mjs` |
| Tiny SQLite store (Node built-in `node:sqlite`, zero npm dependencies) so the whole backup pattern is demonstrable end to end | `lib/db.mjs` |
| OpenBao integration at boot — AppRole auth (`BAO_ROLE_ID`/`BAO_SECRET_ID` env), per-env KV prefix, secrets fetched at startup, token revoked immediately, fail closed with structured logs; pass-through without the pair (dev) | `docker/prod-entrypoint.mjs` |
| Pocket-ID OIDC-ready middleware skeleton — per-env client credentials from OpenBao, callback URLs behind Caddy, optional via `OIDC_MODE` (`auto` = on in prod, unauthenticated dev; `required` = fail closed; `off` = the dev-only escape hatch) | `lib/oidc.mjs` |
| Container story — multi-stage Dockerfile (build stage runs the smoke gate), version-pinned base image, non-root uid, healthcheck; compose.yaml matching the selfhosted-deployments conventions (external `caddy_public`/`openbao_default` networks, named volume, env-driven `PORT`, no host ports, no secret-bearing values referenced) | `Dockerfile`, `compose.yaml` |
| Ops hygiene — structured JSON logs to stdout, request logging, JSON error handling, graceful shutdown exceeding compose's `stop_grace_period` | `lib/log.mjs`, `server.mjs` |
| CI gate — smoke suite + Docker build, third-party actions pinned by commit SHA | `.github/workflows/ci.yml` |
| Release workflow — `v*` tag verifies package version + CHANGELOG entry, runs smoke, builds Docker, attaches an SPDX SBOM, publishes the GitHub Release, then fast-forwards `production` (which Arcane syncs and deploys) | `.github/workflows/release.yml` |
| Base agent-skills set — the eight `.agents/skills/*/SKILL.md` runbooks every factory app is born with (ops router, dev-env, data, observe, preview, incident, runner, ship), generic material that still speaks the `hello` placeholder | `.agents/skills/` |

Design choices follow the strongest existing precedent and are recorded in
the example manifest's notes; the notable ones:

- **`/api/healthz`** (brick's naming — the most recent app) rather than
  santa/places' `/api/health`; the manifest's `health_check` blocks say so.
- **Snapshot file `app-backup.db`** (santa's naming — the reference
  implementation of the backup procedure); brick/places use
  `*-snapshot.db` names, either convention works — pick one and keep it.
- **Zero npm dependencies**: `node:sqlite` (Node 24+/26) instead of
  better-sqlite3, `node:http` instead of a framework. The value is the
  structure, not the features; an instantiating app may swap in its real
  stack but should keep the seams (`lib/db.mjs`, the route table).

## Layout

```
templates/node-hello/
├── README.md        this file
├── ONBOARDING.md    the full factory checklist for a new app (start here)
├── app.json         example manifest, placeholder slug 'hello' (validates)
├── new-app.sh       the scaffolder: copy + placeholder substitution
└── app/             the application payload (becomes the new app's repository)
    └── .agents/skills/  the base ops skill set (specialize during onboarding)
```

## Instantiate a new app

```bash
# from an app-factory checkout
bash templates/node-hello/new-app.sh <slug> [target-dir] [display-name]
```

The scaffolder copies `app/` to the target (default `~/Documents/<slug>`,
refusing to overwrite), substitutes the placeholder name, writes the
substituted manifest to `apps/<slug>/app.json` in the app-factory checkout,
and initializes the target as a git repository. Then:

1. `python3 tools/validate.py apps/<slug>/app.json` — the manifest must
   pass before anything else happens.
2. `cd <target> && node --test && npm start` — the smoke suite and the
   local server.
3. Open `ONBOARDING.md` and walk the factory flow.

For a manual instantiation (no script), copy `app/` and `app.json` by hand
and replace every `hello`/`Hello` occurrence — the checklist in
`ONBOARDING.md` is identical.

## Deliberately not in the template

Recorded honestly rather than half-shipped; each has a canonical reference
to copy when the app needs it:

- **Preprod preview-slot machinery** (compose overlay, preview workflow,
  preprod-secrets fetcher) — the santa/places shape is the reference; the
  example manifest keeps the `preprod` tier `planned` with the standard
  kit coordinates.
- **OpenTelemetry export** — the zero-dependency template ships structured
  JSON logs only; the LGTM/OTLP setup is an instantiation decision, and the
  manifest records the honest `gap` until then.
- **Santa-grade CI gates** (typecheck, lint, audit, secret scan, SAST) —
  the template ships only the dependency-free smoke + Docker CI and the
  tag-driven release workflow; copy the santa shape when the app gains
  dependencies.
- **Real data model/routes** — the demo store exists to make the backup
  pattern end-to-end demonstrable, not to be kept.
- **Per-app skill helper scripts and the OpenSpec pack** — the shipped
  skills are runbooks only; the preprod/observe helper scripts and the
  OpenSpec workflow (santa/brick, not places) are copied from the
  reference apps when the app adopts them.
