# Application manifests

An **application manifest** is app-factory's declarative, reference-only
description of one application: what it is, where its canonical files live,
which identities and secrets each tier uses, and what is verified, planned
or missing. It is *not* infrastructure-as-code: nothing in a manifest is
applied anywhere. It is a reviewed, validated, dated snapshot of agreements
and verified state that makes onboarding, drift conversations and offboarding
mechanical instead of tribal.

- Format: JSON (see "Format" below), schema
  [`schemas/app-manifest.schema.json`](../schemas/app-manifest.schema.json),
  one file per application at `apps/<slug>/app.json`.
- Validated by [`tools/validate.py`](../tools/validate.py); see
  [Validation](#validation).
- Semantics defined here; ownership rules in
  [`docs/boundaries.md`](boundaries.md).

## Format: JSON, and why not YAML

Manifests are named `apps/<slug>/app.json` rather than `app.yaml` on purpose.
The validator is standard-library-only (Python 3.9+, no third-party packages)
so that validation is repeatable offline from any clean checkout — and the
Python standard library has no YAML parser. Introducing a YAML dependency
(PyYAML via pip/uv, or js-yaml via a package.json app-factory does not
otherwise need) would trade repeatability for syntax. The schema itself is
format-agnostic: if the owner later approves a YAML dependency, adding a YAML
loader behind the same checks is a contained change and the manifest can move
to `app.yaml` without semantic changes.

## Reference manifests

Three manifests currently exercise the format:

- [`apps/santa/app.json`](../apps/santa/app.json) — Secret Santa, the first
  application onboarded (the reference for the format itself). Its
  `operations.backup` is the first instantiation of the structured backup
  procedure ([`docs/backup-procedure.md`](backup-procedure.md)): designed
  coverage, schedule, retention and restore recorded honestly as
  gap/planned — no live coverage is claimed.
- [`apps/brick/app.json`](../apps/brick/app.json) — Brick Master Tracker, the
  second application. It has a different slug, repository, deployment
  channel facts, identity names, KV prefixes, Pocket-ID consumers and origins,
  and it validates with the same schema and the same semantic rules — which is
  the point of having a second manifest: nothing in the format, the validator
  or the tests may assume the first application's values.
- [`apps/places/app.json`](../apps/places/app.json) — In my Belly
  (repository `1001-restaurants`, deployment identity `places`), the third
  application. A third slug, repository, origin set, identity family and KV
  prefix tree under the same schema and the same semantic rules, plus the
  first positive backup case; it also shows that per-app observability
  attribution (the exact resource-attribute keys) is recorded per app, not
  copied between apps.

A worked **example manifest** also ships inside the reusable template:
[`templates/node-hello/app.json`](../templates/node-hello/app.json) — the
placeholder `hello` instantiation of the Node service template. It carries
every standard section with honest planned/gap statuses, validates with the
same schema and the same semantic rules, and is deliberately **not** a
registered application under `apps/` (the test suite pins that directory to
exactly the three reference manifests).

## Multiple applications

- One manifest per application at `apps/<slug>/app.json`; `slug` is the
  lowercase identifier every convention derives from (KV prefixes
  `<slug>/<env>`, OpenBao roles `<slug>-<env>`, per-consumer Pocket-ID KV
  paths `<slug>/<env>/pocketid/<consumer>`).
- `python3 tools/validate.py apps/` validates every manifest in the directory;
  the self-test additionally pins the discovered set to exactly the expected
  applications with unique slugs, so an accidental copy is caught, not just a
  semantic mismatch inside one file.
- Per-app facts are recorded per app: apps may share platform components
  (the same LGTM stack, the same Caddy file, the same OpenBao mount) while
  keeping their own prefixes, roles and clients. Shared platform facts belong
  to the owning repository's definition, which each manifest references.

## What a manifest is and is not

| A manifest | A manifest is not |
|---|---|
| describes identity, environments and operations of one app | executable configuration |
| references canonical files in their owning repositories | a copy of those files |
| records verified state with dates and evidence | a promise that the state is still true later |
| carries field-name inventories | a carrier of secret values |

## Environment model

Canonical environments are `dev`, `preprod`, `prod`:

- **dev** — local development on a workstation (host-run), secrets fetched
  per launch from OpenBao by a developer-side loader.
- **preprod** — *the test tier*: the single staging slot on the homelab
  deployed from a PR head by CI. The name `preprod` is canonical; existing
  paths (KV prefixes, the OpenBao JWT bound claim, the GitHub environment)
  say `preprod` and are not renamed to `test`. Display names such as the
  Pocket-ID `[Test]` client suffix are labels, not environments.
- **prod** — live, deployed by Arcane GitOps from the app repository's
  `production` branch, which is fast-forwarded only by the app's tag-driven
  release workflow after the GitHub Release is published.

The schema accepts only these three keys under `environments` (at least one
required); anything else — including a `test` or `staging` key — is rejected
as an unknown environment.

## References versus embedded content

Canonical content (OpenBao policies/roles, application compose, entrypoints,
workflows) lives in the owning repositories. A manifest points at it:

```json
{
  "repository": "nyancol/selfhosted-deployments",
  "path": "OpenBao/openbao/apps/santa/roles/santa-prod.json",
  "ref": "origin/main",
  "note": "optional, short"
}
```

Embedded content is rejected by the validator. A manifest string must never
contain OpenBao policy HCL, role JSON bodies, compose file bodies, `.env`
lines or PEM blocks — not in notes, not "for review convenience", not
anywhere. This is enforced by pattern matching over every string in the
document (see `EMBEDDED_MARKERS` in `tools/validate.py`) and is tested with
fixtures.

## Status vocabulary

Every significant block carries a `status`:

- `current` — verified against the live system or the owning repository on
  the manifest's `verification.date`. The evidence lives in the block (or in
  `verification.sources`).
- `planned` — agreed or designed, not yet implemented. Appears in manifests
  so plans are reviewable.
- `gap` — missing or unverified. A capability the charter expects but that
  does not exist (or could not be verified) is recorded as a gap, never as
  invented coverage. A `gap` entry **must** carry a `note` explaining what is
  missing or unverified (enforced).

`current` claims decay: a manifest only states what was true at
`verification.date`. Anything with a stale date is a prompt to re-verify,
not a statement about today.

## Public exposure

`operations.exposure` records how an application is published to the
internet: one block per environment tier (`dev`, `preprod`, `prod`), each
carrying `status`, `note`, optional `evidence` and a `routes` list. A route
pairs a public `hostname` with the tunnel ingress `target`:

- the `hostname` is a public name under the `patates.club` zone. The
  validator rejects any other zone and requires hostnames to be unique
  within the manifest and across every app manifest in the repository — a
  public hostname must point at exactly one target.
- the `target` is `http://caddy:<port>`: the Caddy listener port in the
  `selfhosted-deployments` ReverseProxy stack (checked 1-65535). The
  locally-managed cloudflared tunnel's ingress points there.

The ingress itself lives in git in `nyancol/selfhosted-deployments` and is
applied by the standard Arcane sync + ReverseProxy redeploy; app-factory
only records the agreed routes and never applies anything (see
[`docs/boundaries.md`](boundaries.md)).

Routes follow the shared status vocabulary with the discipline of
`operations.backup`: `current` means the live route was verified — the
hostname resolves and the tunnel serves it — and then the route must carry
evidence references that each record their verification date (`verified`)
and cite a source; `planned` means the agreed route is not live yet (no
evidence, no live claim); `gap` means missing or unverified and must
explain itself with a note. Routes are never recorded ahead of verified
reality: a planned route stays planned until a fresh verification passes
and its dated evidence is recorded.

Evidence comes in two shapes, mirroring the repository's conventions: a
repository record (`repository` + `path`, the usual pointer) or a direct
live read (`kind` + `label` + `location`, the `verification.sources`
vocabulary — for evidence that lives in a dashboard or a probe rather than
in a file, such as an owner-provided tunnel ingress list or a baseline
HTTP check). The validator rejects entries that cite neither.

## Secret handling

- `secrets.openbao.sources[]` is a **field-name inventory**: `name` is the KV
  sub-path under the prefix, `fields` lists field names only. Values never
  appear.
- `credential_location` describes *where* bootstrap credentials live (a
  path, a store), never a value.
- The validator rejects credential-shaped values (API-key formats, private
  key blocks, JWTs, credential assignments) while allowing field names, KV
  paths and other non-secret references. Test fixtures use obvious dummy
  values only.
- Pocket-ID client entries reference the KV path that holds their credential
  fields; the client credential values are never read or copied.

## Field reference (by top-level block)

- `manifest_version` — `1`.
- `application` — `slug` (lowercase, used in KV prefixes and role names),
  `name`, `repository` (`owner/repo`), `owners` (kind `github`/`team`/`email`
  with kind-specific syntax checks), optional `platform.arcane` with the
  live Arcane sync/project facts (names, ids, policies — read from the API,
  never guessed).
- `environments.<env>` — `status`, and optional blocks:
  - `deployment` — `channel` (`arcane_gitops`, `github_actions_slot`,
    `local_host`), non-secret `origin`/`callback_url` (only when verified),
    `health_check`, `compose_files`/`entrypoint`/`workflow`/`runbook`
    references, `reverse_proxy` site facts, `networks`, `data_store`,
    observed `runtime` (status/health/sync commit + evidence).
  - `identity.openbao` — `auth_type` (`approle`, `github_oidc`, `none`),
    `role_name`, `policy_name`, references to the canonical role/policy
    definitions and provisioning script, `provisioning_state`, TTL facts,
    non-secret `bound_audiences`/`bound_claims`, `credential_location`, and
    the `loader` (definition/location/behavior/fail_closed).
  - `secrets.openbao` — `kv_mount`, `kv_prefix` (must equal
    `<slug>/<env>`), `sources[]` (per-source field inventories),
    `import_tooling` reference.
  - `identity_providers.pocketid` — provider origin and `clients[]` (name,
    `consumer` = the KV sub-path under `pocketid/`, callbacks, `kv_source`,
    status).
  - `observability` — stack, canonical definition reference, OTLP endpoint
    (`unset` when the tier deliberately stays dark), network,
    `service_name`, `resource_attributes`, version source.
- `operations` — `build`, `release`, `exposure`, `backup`, `rotation`,
  `drift`, `audit`, `offboarding`; each with `status`, optional `evidence`
  references and `detail[]` items that carry their own status. The `backup`
  operation additionally supports structured, optional `coverage[]` (one item
  per data store, with its include set, disposable flag and `evidence`
  references), `schedule` (cron, timezone, name, `evidence`), `retention`
  (policy, `evidence`) and `restore` (runbook reference, abstract sequence,
  rehearsed flag, rehearsal `evidence` references) sub-blocks; the other
  operations and both backup shapes validate side by side. The reusable
  procedure behind the structured blocks is
  [`docs/backup-procedure.md`](backup-procedure.md). The `exposure`
  operation records the public routes per tier through the locally-managed
  cloudflared tunnel (see [Public exposure](#public-exposure)).
- `verification` — `date` and `sources[]` (kind `repo`/`api`/`endpoint`/
  `live_config`/`doc`, label, location, ref, detail).

Cross-field consistency rules enforced beyond the schema:

- `secrets.openbao.kv_prefix` must equal `<slug>/<env>`.
- Pocket-ID `kv_source` must equal `<kv_prefix>/pocketid/<consumer>`.
- `role_name`/`policy_name` must start with `<slug>-`.
- a `bound_claims.environment` claim must match its environment block.
- `callback_url` must be on the tier origin: scheme, hostname and effective
  port must match exactly (compared by URL parsing, not string prefix, so
  lookalike hosts fail) and the callback path must live inside the origin's
  path.
- `gap` entries must have a `note` (the rule reaches into the backup
  sub-blocks: a `gap` coverage item must explain itself too).
- backup evidence rules: a recorded backup `schedule.cron` must be a
  five-field cron expression; every `current` backup claim must carry the
  fact that makes it verifiable (schedule: cron + name; retention: policy;
  restore: `rehearsed: true`; coverage item: store + include set) **and its
  `evidence` references**; and a rehearsed restore requires recorded
  rehearsal `evidence` references.
- exposure rules: a route's `hostname` must end with `.patates.club` and be
  unique within the manifest and across all app manifests in the
  repository; its `target` must be `http://caddy:<port>` (1-65535); and a
  `current` exposure route requires `evidence` references that each record
  a verification date and cite a source — a repository record
  (`repository` + `path`) or a live read (`kind` + `label`).

## Validation

```bash
python3 tools/validate.py apps/santa/app.json   # first reference manifest
python3 tools/validate.py apps/brick/app.json   # second reference manifest
python3 tools/validate.py apps/places/app.json  # third reference manifest
python3 tools/validate.py apps/                 # every manifest
python3 tests/run_tests.py                      # full self-test (fixtures included)
```

The validator is Python 3.9+ standard library only — no dependencies, no
network, repeatable from a clean checkout (the self-test proves it by
copying the repository to a temp directory and running there). If the
optional `jsonschema` package happens to be installed, the self-test
additionally cross-checks the schema and every fixture against the reference
JSON Schema 2020-12 implementation.

Exit codes: `0` all valid, `1` validation errors, `2` usage/IO error.

## Onboarding lifecycle

A new application moves through these stages; the manifest is the artifact
that carries each stage's output:

1. **Inventory** — read-only survey of the app's reality: repository,
   compose files, identity needs (Pocket-ID consumers per environment),
   secret sources and field names, deployment tier, observability.
2. **Manifest** — write `apps/<slug>/app.json` describing the inventory,
   with every unverified fact marked `planned` or `gap`.
3. **Validate / plan** — `python3 tools/validate.py apps/<slug>/app.json`;
   review the gap list; produce the exact PRs the owning repositories need
   (policies/roles in the deployments repository, app changes in the app
   repository, Pocket-ID clients via the identity operator).
4. **Owner review** — the owner approves the PRs *and* any live action they
   imply; nothing is applied by app-factory itself.
5. **Apply in owning systems** — merge the owning-repository PRs; run the
   approved provisioning (bootstrap scripts, client creation, Arcane
   project) through the owner's operators.
6. **Verify** — re-read the live systems read-only, record evidence and the
   verification date in the manifest, flip statuses from `planned` to
   `current` (or document what did not hold).
7. **Operate** — keep the manifest current as releases, rotations and
   incidents change reality; gaps stay visible until closed.
8. **Offboard** — reverse step 5 explicitly (revoke identities, remove KV
   sub-secrets, remove clients, remove the Arcane project), then retire the
   manifest. Offboarding procedures are currently a platform gap; an
   app-factory offboarding runbook is to be designed.
