# app-factory

Reusable onboarding, CI/CD, identity, release and operating workflows for a
self-hosted homelab — expressed as **application manifests**, schemas and
validation instead of a second copy of anyone's configuration.

app-factory is a coordination layer: each application repository owns its
code and compose files, `selfhosted-deployments` owns the Arcane and OpenBao
desired state, and app-factory owns the *rules and reusable tooling* that
connect them. It never duplicates canonical content and never holds secret
values. See [`docs/boundaries.md`](docs/boundaries.md) for the full charter.

## Charter in one screen

- **Canonical environments:** `dev`, `preprod`, `prod`. preprod *is* the test
  tier; existing `preprod` paths, role names and bound claims are not
  renamed to `test` (display labels like Pocket-ID `[Test]` are names, not
  environments).
- **Identity per tier:** dev AppRole + credential loader (fetch, revoke,
  exec); preprod GitHub OIDC/JWT federation with no stored long-lived
  credential; prod AppRole + workload loader with fail-closed boot.
- **Secrets:** OpenBao KV v2, one sub-secret per source system under
  `secret/<app>/<env>/`, field-name inventories in manifests, values in no
  repository ever. Owner practice: 30-day secret expiry with overlap-safe
  rotation (verified, not assumed universal).
- **Delivery:** reusable build/test/release workflows, immutable artifact
  promotion (currently source-promotion via Arcane), Arcane sync + deploy +
  runtime verification.
- **Operations:** LGTM observability, health checks, backup/restore,
  rotation/expiry, drift detection, audit, offboarding, least privilege —
  each recorded per app with an explicit `current` / `planned` / `gap` status
  so missing or unverified coverage is visible, never invented.
- **Onboarding lifecycle:** inventory → manifest → validate/plan → owner
  review → apply in owning systems → verify → operate/offboard. app-factory
  proposes changes through the owning repository's PR; it does not silently
  apply anything, and live provisioning/deployment/destructive actions need
  owner approval.

## Repository map

```
README.md                          charter + quick start (this file)
LICENSE                            MIT (preserved)
docs/
  boundaries.md                    ownership contract, non-goals, change flow,
                                   secret rules, verified platform practices
  manifest.md                      manifest semantics, environment model,
                                   references vs embedded content, statuses,
                                   onboarding lifecycle
  backup-procedure.md              reusable backup/restore procedure
                                   (inventory, consistency method, API-based
                                   creation, schedule/retention decision,
                                   restore verification) — santa instantiates
                                   it first
schemas/
  app-manifest.schema.json         the manifest JSON Schema (draft 2020-12)
apps/
  santa/app.json                   first application manifest: Secret Santa
  brick/app.json                   second application manifest: Brick Master
                                   Tracker — proves the format generalizes
  places/app.json                  third application manifest: In my Belly
                                   (1001-restaurants) — same schema, third
                                   naming/KV/identity family
tools/
  validate.py                      validator (Python 3.9+ stdlib only)
tests/
  run_tests.py                     self-test suite
  fixtures/valid/                  manifests that must pass
  fixtures/invalid/                manifests that must fail (one violation each)
```

## Quick start

```bash
# validate one manifest (or all of them with `apps/`)
python3 tools/validate.py apps/santa/app.json
python3 tools/validate.py apps/brick/app.json
python3 tools/validate.py apps/places/app.json

# full self-test: all three real manifests, the minimal fixture, rejection
# fixtures, clean-checkout repeatability (stdlib only, no network)
python3 tests/run_tests.py
```

Both commands are repeatable from a clean checkout of this repository with
nothing but Python 3.9+. The optional `jsonschema` package, when present,
makes the self-test cross-check the schema against the reference draft
2020-12 implementation.

## What the validator enforces

- JSON Schema conformance (self-contained interpreter of the schema subset
  used here; cross-checked against the reference implementation in tests).
- No embedded canonical content — OpenBao policy/role bodies, application
  compose bodies, `.env` lines and PEM blocks are rejected anywhere in a
  manifest.
- No secret-like values — credential formats and credential assignments are
  rejected; non-secret paths, field names and references stay allowed.
- Canonical environments only — unknown environment keys are rejected.
- Well-formed owner references per kind (`github`, `team`, `email`).
- Cross-field consistency — KV prefix vs slug/environment, Pocket-ID client
  KV paths, role/policy naming, OIDC callback under origin.
- `gap` entries must explain themselves with a note.
- Backup evidence rules — a recorded cron must be a five-field cron
  expression; every `current` backup claim (schedule, retention, restore,
  coverage) must carry the fact that makes it verifiable **and its evidence
  references**; a rehearsed restore flag requires recorded rehearsal
  evidence.

All of these rules are slug-relative: the second (`brick`) and third
(`places`) manifests pass the same schema and the same semantic checks as the
first (`santa`) while carrying entirely different names, paths and origins,
and the test suite rejects copy-paste mistakes (a brick manifest carrying
santa's KV prefix or Pocket-ID path is rejected, and so is a places manifest
carrying brick's KV prefix or role names).

## Status of this repository

The repository carries the charter plus three application manifests:

- `santa` (Secret Santa) — the first manifest, verified read-only on
  2026-12-19/20 against the application repository, the deployment desired
  state, the live Arcane API, OpenBao metadata (paths only), Pocket-ID client
  metadata (names/callbacks only), the live prod health endpoint, the zerobyte
  backup inventory and the container mount lists. Its `operations.backup` is
  the first instantiation of the reusable backup procedure
  ([`docs/backup-procedure.md`](docs/backup-procedure.md)): the concrete
  santa coverage/schedule/retention/restore design, recorded honestly as
  gap/planned because no santa snapshot exists yet.
- `brick` (Brick Master Tracker) — the second manifest, verified read-only on
  2026-12-20 with the same method (plus the zerobyte backup inventory). It is
  the proof that the format generalizes: different slug, repository, origins,
  identity names, KV prefixes and Pocket-ID consumers, same schema, same
  validator, same tests.
- `places` (In my Belly, repository `1001-restaurants`) — the third manifest,
  verified read-only on 2026-12-20 with the same method. It adds a third
  naming/KV/identity family and the first positive backup case (an enabled
  zerobyte schedule with a fresh snapshot), while keeping the same schema, the
  same validator and the same tests — including its own observability
  attribution key (`deployment.environment`, not brick's
  `deployment.environment.name`).

Gaps are recorded in the manifests rather than papered over; see their
`operations` and `verification` blocks.
