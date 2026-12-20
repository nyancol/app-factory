# Backup and restore procedure (reusable template)

This is app-factory's reusable procedure for one application's backup and
restore: what data must be preserved, who owns each part, how a snapshot
becomes consistent, what the backup schedule and retention are, how a restore
is verified, and what may honestly be claimed at each point. Each application
instantiates it as the `operations.backup` block of its manifest — the first
instantiation is Santa's, in [`apps/santa/app.json`](../apps/santa/app.json).
The procedure follows the charter in [`docs/boundaries.md`](boundaries.md):
app-factory proposes and records; owning repositories and the owner's
approved operators act. Nothing here is applied by app-factory itself.

The procedure was written against the platform's live practice and verified
zerobyte capabilities (read-only, 2026-12-19/20): **zerobyte** (restic)
snapshots volumes nightly to Pi-side REST repositories, restores run only on
explicit owner order with a rehearsal first, and app manifests record backup
as a `gap` until a fresh snapshot proves coverage. A backup a runbook
mentions but zerobyte does not have does not exist.

## 1. Inventory the data stores

Walk the application's reality read-only and list every store separately:

- **Volumes and bind mounts.** Read the live container's mounts, not just the
  compose file. For each mount record: docker volume name (or host path),
  container path, read/write mode, and what the files actually are (inspect
  the live volume read-only). Watch for bind mounts *inside* a volume mount —
  a snapshot of the volume never sees the overlaid files — but do not write
  the overlaid path off: host-directory bind mounts are zerobyte's standard
  source (its directory volume backend reads any mounted host path), so
  mounting the same host path read-only into zerobyte as its own directory
  volume is a legitimate coverage option.
- **Application-written files next to the database.** Media directories
  referenced by database rows belong to the backup include set; a database
  restore without them strands the references.
- **Secrets.** Where the app's secret values live (OpenBao KV
  `secret/<app>/<env>/`), and whether that backing service itself is covered
  by the platform backup inventory. Note which values are re-obtainable from
  their source systems and which are not.
- **Disposable tiers.** Dev databases and preview-slot volumes are disposable
  by design; record them as not backed up (with `disposable: true`) so the
  absence is explicit, and mark them **never** a restore source or target for
  prod.

Every store becomes one `coverage` item in the manifest's
`operations.backup.coverage`, each with an honest `status`
(`gap`/`planned`/`current`), its `include` set, and `disposable`.

## 2. Decide how a snapshot becomes consistent

A restic snapshot of a live SQLite database directory is a **file-level
copy, not an application-consistent backup**: restic reads pages while the
application may be writing, and a WAL sidecar pair is no guarantee the set
replays. Consistency must be produced by the application or by a quiet
window — never assumed. (The places schedule's three-file live copy carries
this same limitation; reviewing and migrating it is a separate, owner-owned
follow-up, out of scope for an app's first instantiation.)

- **App-consistent snapshot (recommended).** The application produces a
  standalone, verifiable snapshot file inside its own volume before restic
  runs. For santa's stack (better-sqlite3 13, WAL mode) that is the online
  backup API (`db.backup(destination)` — safe while the database is in use)
  or SQLite's `VACUUM INTO`, written to a temp name and atomically renamed
  onto its final name so restic never sees a half-written file.
  `PRAGMA integrity_check` runs on the finished snapshot file as the success
  criterion. zerobyte wires this as the job's **pre-backup webhook**
  (documented capability: hooks call an HTTP endpoint before restic; a
  non-2xx response — which includes a failed integrity check — stops the
  backup before restic starts, so an unusable snapshot can never become a
  green run; the post-backup hook cleans up). The include list then carries
  the snapshot file plus app-written media; the live database file and its
  WAL/SHM sidecars stay out of the include set entirely — under this method
  they are not backup inputs, and `-shm` is rebuildable in every case.
  The snapshot step itself is application code: an endpoint or script in the
  application repository, proposed by PR (santa's is merged and live:
  secret-santa PR #66 — head `48133aeb4d11c2e52d7253e97a786f638be5ec54`,
  branch `feat/backup-snapshot-endpoint`, CI/SAST green with the coordinator
  reproducing its 43 focused tests — merged 2026-12-20T10:44:21Z as
  `56e0d82ec87a323de28d1c50ccffa9b0c3de057b`, and the automatic Arcane
  redeploy at 10:44:59Z put it in the running container, where
  `SNAPSHOT_HOOK_TOKEN` is staged (version 1, expiry 2027-01-19T10:48:25Z)
  and the enabled endpoint passed its internal tests — a 450560-byte test
  snapshot with `integrity_check` ok; verified by reading the repository and
  the PR).
- **Approved cold-copy window (fallback).** Stop the application container,
  snapshot the quiescent database files, start it again. No application
  change, and genuinely consistent — but it trades prod downtime for
  consistency, and zerobyte's own docs call container-stopping a blunt
  strategy. Requires an explicit owner-approved outage window and, until the
  snapshot step exists, is the only consistent option available to an app
  without one. With hooks (pre: stop, post: start), a **failed post-backup
  hook leaves the app stopped** — zerobyte records that as a warning on the
  run, so the run's warning/failure notification routing is the recovery
  signal; the operator on-call verifies the container is running again before
  closing the alert (the health-endpoint probe doubles as the backstop for a
  silently missed warning).

**Webhook rollout requirements** (for the app-consistent method; each belongs
in the owning repositories' follow-up work):

- The snapshot endpoint's origin must be listed in zerobyte's
  `WEBHOOK_ALLOWED_ORIGINS` (an environment change plus a zerobyte restart),
  and the zerobyte container must be able to reach it — on the same compose
  network, or via the host with `host.docker.internal:host-gateway` on Linux.
- `WEBHOOK_TIMEOUT` (default 60 s) must sit comfortably above the measured
  snapshot-plus-integrity-check duration; measured for santa at rollout:
  the endpoint snapshot plus integrity check completed in 25 ms, and
  `WEBHOOK_TIMEOUT=60` is live in the running container — comfortably above
  the measurement, and the successful manual job run exercised it.
- The hook secret is a scoped, app-specific credential, not a reusable
  account credential: the pre-backup request authenticates with an
  `Authorization: Bearer <token>` header (the zerobyte-side header injection
  is owner/operator work), and the token lives in the app's own OpenBao path
  — santa's instantiation: `secret/santa/prod/backup`, field `hook_secret`,
  delivered to the app as `SNAPSHOT_HOOK_TOKEN`, **fail-closed when unset**.
  Staging it is a pre-apply owner/operator action; the value never appears in
  a repository, a manifest, or a log — note zerobyte stores hook header
  values as plain text in its own configuration, which is exactly why the
  secret must stay scoped and rotated.
- The snapshot endpoint itself must be **authenticated** (it verifies the
  bearer token) and **non-public**: reachable only from the zerobyte
  container/network, never routed through the reverse proxy (santa's
  instantiation: internal `POST http://santa:3000/api/v1/backup/snapshot`
  over a shared Docker network, with `WEBHOOK_ALLOWED_ORIGINS=http://santa:3000`).
  On 2026-12-20 the owner chose to **block the public Caddy path first**: a
  ReverseProxy PR returning 404 for `/api/v1/backup/snapshot` on the public
  santa prod and staging sites (whose Caddyfile upstreams `:8094`/`:8095`
  had passed every path through) while the direct internal zerobyte → santa
  traffic stays allowed. The block is **merged and live**: deployments
  PR #12 merged at 2026-12-20T10:20:52Z as merge commit
  `100703564d03158919a1c4799800e6a562c3b34c` (approved head
  `7b3a5e00b82ee028e4d85e08d0a0413e6010b53b`); a default redeploy left the
  container unchanged, and the owner-approved forceRecreate redeploy then
  created `reverse_proxy_caddy`
  `dfdf45a2b4a8abec73a3cea140ce8f5a71b242ecf7d845676a26f2f921b540e9` at
  2026-12-20T10:42:44Z — Arcane back to running with all three services
  running at 10:43Z (the HTTP/2 error did not prevent recreation). Verified
  live: public prod and staging return empty 404s for
  `/api/v1/backup/snapshot` and its query variant, while prod `/` and
  `/api/health` return 200 and `/api/v1/backup/snapshotX` still reaches the
  app (401, 24 bytes) — only the exact hook path is blocked; staging's other
  routes return 502 because santa-staging is absent, with the hook path
  blocked first. The public Caddy fallback (PR #66's alternative of calling
  the webhook through the public site) is not approved.

Which method an app uses is an owner decision recorded in its manifest.
Credentials are real and permanent parts of this design — repository
passwords, webhook secrets, and any API keys — and they must live only in
OpenBao or in zerobyte's supported secret references (`env://`, `file://`
under `/run/secrets/`), never in a Git repository, a manifest, or a log.

## 3. Desired state: mounts and provisioned resources (deployments PR, manual Arcane apply)

Everything file-backed lands as desired state in `nyancol/selfhosted-deployments`
and is applied through the platform's manual Arcane flow — no zerobyte API key
is involved at any point:

1. **Compose mount PR** (`Backups/compose.yaml`): declare the application
   volume `external: true` (zerobyte never creates or writes it) and mount it
   `:ro` into the zerobyte container — same shape as `places_places-data` and
   `lgtm_lgtm-data`. The exact mount point is the owner's choice; include
   paths are store-relative, so they do not depend on it.
2. **Provisioning PR** (`Backups/provisioning.json`): zerobyte v0.46.0's
   provisioning schema supports **repositories, volumes and secret
   references** — that is the whole managed scope (verified against the
   upstream docs and the deployed file's own documentation). The santa
   entries are **merged and applied**: deployments PR #10 merged at
   2026-12-20T00:47:49Z (merge commit
   `3246959f0fd6b447988ae209736902f074791946`, approved head
   `3dd2442e67008a4547e9afa0569d659ca9a48350`), so `Backups/compose.yaml`
   and `Backups/provisioning.json` on main carry the mount and the entries,
   and the owner-approved apply of 2026-12-20 (gitops sync plus
   redeploy/recreate, zerobyte container recreated 10:55:10Z) put them in
   the running zerobyte: the santa repository (`secret-santa-in-pi`, rest
   backend `http://192.168.1.121:8000`, path `secret-santa`) and the volume
   (directory backend at the mount) are live and healthy, Pi
   `santa/config=200` and `places/config=200`, and the existing nine
   UI-managed resources stayed untouched (no adoption, no duplicates, no
   deletions). The merge itself had changed nothing that runs — the
   automatic main-merge apply was canceled — so application came only
   through this explicit owner-approved flow. Adding *new* entries is safe:
   only resources carrying a `provisioning_id` are matched by the startup
   sync, and a file-created resource gets one — the existing nine
   UI-managed resources must stay
   untouched (no adoption, no duplicates, no deletions).
3. **Manual apply (separate owner approval) — done (2026-12-20):** the
   deployments PR is merged (PR #10, 2026-12-20T00:47:49Z) and the
   owner-approved apply has run: the approved operator ran the Arcane gitops
   sync for the zerobyte stack followed by the project redeploy/recreate,
   and the zerobyte container was recreated (8b99dac966eb…, 10:55:10Z) with
   the new compose and provisioning file — `/santa-data` mounted read-only,
   `WEBHOOK_ALLOWED_ORIGINS=http://santa:3000` and `WEBHOOK_TIMEOUT=60` in
   the running container, the santa repository (`secret-santa-in-pi`) and
   volume live, Pi `santa/config=200` and `places/config=200`, and the nine
   pre-existing UI-managed resources untouched. The provisioning file was
   applied once at container startup; production application of the santa
   entries was the explicit owner approval through this manual flow — an
   automatic apply-on-merge pipeline was explicitly dropped and is not
   proposed.
   **Merge precondition — resolved, then exercised (2026-12-20):** the
   earlier read (00:40Z, Arcane v3.3.1, sync id
   `22dede6a-b271-4f27-a422-fc5664c7f876`) had shown the Backup sync as
   autoSync=true, syncInterval=5 minutes, redeployPolicy=running — a merge
   could then apply the santa entries (including restic init) on its own.
   The owner chose disable-auto-redeploy-first, and the coordinator changed
   only the Backup sync's redeployPolicy to `never` at 00:42Z, verified
   live with all core settings unchanged and the project running. The merge
   then ran under that policy with no container redeploy and no provisioning
   apply (the automatic file sync, by design, did run and updated the
   project files): both PRs merged at
   00:47:49Z — app-factory PR #4 (head
   `df8bf6e62c5af9f8d8d9331b33d9941b97b013a573e07e9a175d43f4213568db`) as
   merge commit
   `cc967de7c8914508bbc42e92ecfb45250dbbbc115849a046b2d2c0849259f696`,
   deployments PR #10 as merge commit
   `3246959f0fd6b447988ae209736902f074791946` — and the
   post-merge re-read at 00:49Z found redeployPolicy still `never`, the
   project running, no sync or redeploy triggered, and the zerobyte
   container untouched — the same container created 2026-12-19T18:51:26Z
   still running (no merge-time recreate). The Backup sync's
   lastSyncCommit was still the pre-merge `462863c1b4be94c22665c18f5c95a1e71ecf1279`
   at that read; the automatic file sync then completed at 00:52:34Z
   (lastSyncCommit advanced to the merged
   `3246959f0fd6b447988ae209736902f074791946`, status success) with no
   redeploy — the container stayed the same one, so the merged files now
   sit in the live project directory while the zerobyte provisioning
   remains unapplied until a separate explicit owner manual redeploy, and
   the precondition stays resolved exactly as long as the policy stays
   `never`. Re-read 2026-12-20T10:10Z (read-only): the policy still holds
   (autoSync true, syncInterval 5, project running) and the automatic file
   sync has since advanced lastSyncCommit again to
   `d57773914ce21bb5cdb7ad6dddaedcf2ae70921f` — the deployments main as of
   the 2026-12-20T08:03:52Z revert commit, which includes the post-merge
   docs update PR #11 (merged 2026-12-20T00:55:05Z as
   `69111a24ee9aff0bd1ee9f92fc8098d0c9ee3616`) — with no redeploy and the
   zerobyte container unchanged: the file sync keeps landing merged
   commits while the provisioning stays unapplied.
   Arcane API facts are taken from
   the live OpenAPI spec of the running instance (v3.3.1, `/api/agents/0/...`
   paths — the deployments repo's canonical arcane skill still documents
   v2.17.3 `environments/0` paths, a drift already recorded in app-factory's
   boundaries doc; use live-spec facts, not the stale paths).
4. **Verify** — read back the runtime (status/health), confirm zerobyte's
   startup provisioning log, and check the exact resource delta: the new
   repository and volume rows exist and are healthy, the pre-existing
   resources are unchanged, and nothing was duplicated or deleted.

## 4. Settings provisioning does not support (owner-managed)

Backup jobs, schedules, retention policies, backup webhooks and notification
destinations are **not** file-supported in provisioning v0.46.0 (verified
against the upstream docs and the deployed file's own documentation) — they
stay API/UI-managed, and provisioning changes require the zerobyte restart
from step 3 to take effect. The owner's approved operator automates these
settings through zerobyte's API with a short-lived key; the browser UI
remains a valid manual owner option for this tier: the job's cron, include
and exclude paths, retention, the pre/post webhooks and the notification
routing are owner-managed settings under an explicit owner decision
(schedule/retention candidates in step 5).
**Done for santa (2026-12-20) via the API-key flow:** the approved operator
created job `8WfAP7pV` (`secret-santa-backup-to-pi`) and triggered the
manual task `01a2931b-0f86-7162-bc6f-a1554e151cc1` through the zerobyte API
using the `X-API-Key` header with the short-lived OpenBao-held
`secret/tooling/zerobyte-admin` key — the job is enabled with cron
`40 03 * * *` Europe/Paris, keepLast 10, include `/app-backup.db` and
`/ads`, live `app.db`/`-wal`/`-shm` and the playlist excluded,
maxRetries 2/retryDelay 15, and the pre-webhook
`http://santa:3000/api/v1/backup/snapshot` with bearer auth. The Arcane
provisioning apply itself used no zerobyte API key. Cleanup is still
pending owner confirmation: revoking the API key in zerobyte Settings,
deleting the `secret/tooling/zerobyte-admin` entry, and withdrawing the
temporary super-operator read grant have not been confirmed as done.

Only if the owner asks the approved operator to automate these unsupported
settings through zerobyte's API does the credential flow engage:

1. A **short-lived zerobyte API key** is created for the operation and stored
   in OpenBao at `secret/tooling/zerobyte-admin` (owner-specified path). The
   key's value lives only in OpenBao and the operator's process memory —
   never in a repository, a manifest or a log. (zerobyte supports API keys
   with expiry, permissions and rate limits — verified in this instance's
   schema; santa's rollout used this flow on 2026-12-20, so the endpoint
   shapes are confirmed in practice.)
2. The operator identity receives a **temporary single-path read grant** on
   exactly that KV path (nothing broader), fetches the key, and performs the
   calls, then reads everything back to verify it matches the approved values.
3. **Cleanup closes the loop:** revoke the API key, remove the
   `secret/tooling/zerobyte-admin` entry, and withdraw the temporary grant.
   A short-lived key that outlives the operation is a finding to report.

No zerobyte API key is needed for the provisioned resources (step 3), for the
owner's UI setup, or for anything else in this procedure by default.

## 5. Decide schedule and retention (explicit owner decision)

Neither value is a platform default to copy — each is an explicit owner
decision, balancing recovery depth against Pi-side repository storage. The
zerobyte retention rules (verified capability) are keepLast, keepDaily,
keepWeekly, keepMonthly, keepYearly and keepWithin, additive.

| Candidate | Values | Trade-offs |
|---|---|---|
| A — platform standard | nightly cron, `keepLast: 10` | matches all five live schedules; ten daily restore points, no long tail — an older corruption may surface after the window closes |
| B — operator recommendation | nightly cron, roughly 30 dailies plus weekly and monthly long tail (e.g. `keepDaily: 30`, `keepWeekly: 8`, `keepMonthly: 6`) | a month of daily restore points plus a longer tail; costs more Pi-side storage for the deduplicated history |
| C — peak-season add-on | optional second cadence for the December peak (cron `0 */6 * * *` with a short `keepWithin`, e.g. `2d`) | fine-grained recovery during the season when santa data changes fastest; quadruples run frequency and raises storage while active, and the freshness threshold must shrink with it (see step 6) |

The chosen slot, cadence and retention are recorded in the manifest with
their decision status (`planned` until live); a manifest never presents a
candidate as a standard.

## 6. Verify a fresh snapshot before claiming anything

Fresh = the newest snapshot for the app is younger than the freshness
threshold and contains the full include set. The threshold is cadence-aware,
not a constant: 26 hours fits a nightly schedule (24 + slack), while the
optional 6-hour peak-season cadence needs a correspondingly shorter one
(roughly 7 hours). Only then may the manifest's `coverage` items, and the
`schedule`/`retention` blocks read from the live scheduler, flip to
`current` — with the verification date and evidence recorded. Until that
happens the whole `operations.backup` block stays `gap`, whatever the
runbooks say.

**Alerting and freshness automation (the alert channel is live; the
separate probe is deferred by owner decision).**

- *Run failures:* zerobyte routes per-schedule `failure` and `warning` events
  to a notification destination. Santa's destination is the kept Discord
  webhook (id 1): its 2026-12-18 DNS failure recovered, the approved test
  returned HTTP 200 with read-back `status=healthy`, and the santa schedule
  is assigned for warning+failure only — the live alert channel for run
  outcomes.
- *Silence (the freshness threshold):* run-failure alerts do not catch a
  stopped zerobyte or a paused schedule — no run, no failure event. The
  separate Santa freshness probe is **deferred by owner decision**, so no
  external probe runs; if the owner revives it, the no-zerobyte-API option
  comes first: **read-only restic access** (restic `snapshots`/`check`
  inside the zerobyte container, with the repository password held outside
  OpenBao — the append-only posture of the REST server is the owner's to
  confirm); this needs no zerobyte API key at all. A **dedicated zerobyte
  API read-only key with an expiry, stored via the `secret/tooling/` pattern
  and rotated** on the owner's cadence applies
  only if the owner chooses API-based probing (it is not the step-4 setup
  key, which is revoked and removed when the rollout ends). The concrete
  probe design is on record but **nothing runs**: the homelab's
  JobScheduler Arcane project is stopped and no ofelia container exists, so
  there is no running Santa freshness probe and no JobScheduler/ofelia
  dependency — the owner deferred the separate 26-hour probe, and the live
  part today is only the Discord warning/failure assignment.

**Keep it fresh: recurring reporting.** The freshness rule is a standing
check, not a one-time gate. The app's runbook defines the cadence (santa's
ops-data skill: check before any rollback, in the weekly reliability report,
or whenever asked); the report states the newest snapshot's age, the
schedule's last status and any error — counts and verdicts only, never row
contents. The reporting itself only starts once coverage exists — for
santa that condition is met (coverage is current); the notification
test and assignment are live, and the freshness probe remains deferred by
owner decision.

## 7. Verify restores, not just backups

A restore runs only on explicit owner order, rehearsal first:

1. **Rehearsal** (before trusting a new repository, yearly after): restore
   the newest green snapshot into an *empty temp volume*, run the
   application's integrity check on the restored snapshot file (SQLite:
   `PRAGMA integrity_check` through a read-only handle) and the app's own
   health check with a scratch container. Only after a verified rehearsal may
   `restore.rehearsed` become `true` — and the rehearsal evidence (where and
   when it ran) is recorded as references on the restore block; the validator
   rejects a rehearsed flag without evidence.
2. **Real restore** (prod), in this order:
   1. **Stop** the application container (the restore replaces its data —
      never while the app is running).
   2. **Quarantine the old data:** move the old database file and its WAL/SHM
      sidecars (`app.db`, `app.db-wal`, `app.db-shm`) out of the volume (or
      delete them once the restored copy verifies). An old WAL left in place
      can replay into the restored snapshot and corrupt it; a restored
      application builds fresh sidecars only when none are present.
   3. **Place the restored snapshot** at the application's database path
      (`app-backup.db` → `app.db`; cold-copy restores place the quiesced
      database file set instead).
   4. **Run the integrity check** on the placed file (`PRAGMA
      integrity_check`, read-only handle) *before* starting anything.
   5. **Start** the container and run the health check (santa:
      `/api/health` must answer 200 with status ok and db ok).
   Never restore a snapshot that failed its integrity check without flagging
   it and proposing the previous one.
3. **Cross-tier rule:** a disposable tier's volume (dev, preview) is never a
   restore source or target for prod.

The canonical runbook lives in the application repository (santa:
`.agents/skills/ops-data/SKILL.md`); the manifest references it and mirrors
the sequence in the abstract. A stale runbook (one that documents coverage
that does not exist, or the old live-file method) is a PR to the application
repository, not an excuse to lower the manifest's status.

## 8. Record honestly, flip only with evidence

| Claim | Flips to `current` only when |
|---|---|
| `coverage` item | a fresh snapshot (younger than the cadence-aware threshold) contains its include set; the item records the verified store, include list **and evidence references** |
| `schedule` | read from the live scheduler: verified `cron`, schedule `name` **and evidence references** recorded |
| `retention` | read from the live scheduler: the verified `policy` **and evidence references** recorded |
| `restore` | a verified rehearsal against a real snapshot exists (`rehearsed: true` plus evidence references) |
| `operations.backup` (block) | the coverage, schedule, retention and restore facts above are verified on one pass |

Every `gap` carries a note explaining what is missing or unverified, and every
`current` backup claim carries the fact that makes it verifiable plus its
evidence references — mechanically enforced by `tools/validate.py` (a
`current` schedule without its cron, name or evidence, a `current` retention
without its policy or evidence, a `current` restore without `rehearsed`, a
`rehearsed: true` or `current` block without evidence references, and a
`current` coverage item without its store, include set or evidence are all
rejected). Designed-but-unimplemented values are recorded as `planned`, which
makes them reviewable without implying they exist.

## Ownership matrix

| Part | Owner | Where |
|---|---|---|
| Application data (volumes, files, data store contract) | the application repository | its compose files and data store; the store facts live in the app manifest |
| Snapshot consistency method (snapshot endpoint/script, integrity check) | the application repository | proposed by PR in the app repository |
| Read-only mounts + provisioned repository/volume (desired state) | `nyancol/selfhosted-deployments` | `Backups/compose.yaml` + `Backups/provisioning.json` (via PRs), applied by the manual Arcane sync + project redeploy/recreate |
| Backup job: schedule, retention, webhooks, notification routing | the owner, in live zerobyte | zerobyte API via a short-lived OpenBao-held key (used for santa; the browser UI remains a valid manual option) — provisioning is file-unsupported for these |
| Freshness probe and alert channel | the owner | the kept Discord destination (id 1, warning/failure assigned); the separate freshness probe is deferred by owner decision — no ofelia job scheduled |
| Restore runbook | the application repository | `.agents/skills/ops-data/SKILL.md` (santa) |
| Procedure template and manifest record | `nyancol/app-factory` (this repository) | `docs/backup-procedure.md`, `apps/<slug>/app.json` |

## Santa instantiation (summary)

The full record with evidence is
[`apps/santa/app.json`](../apps/santa/app.json) → `operations.backup`; the
state on 2026-12-20:

- **Must preserve:** an application-consistent snapshot of the prod database
  (volume `secret-santa_secret-santa-data`, WAL mode — produced as
  `/data/app-backup.db` by the santa-owned snapshot step, now merged and
  running (secret-santa PR #66, merged 2026-12-20T10:44:21Z, enabled with
  staged tokens)), the app-written `/data/ads` media, and santa's OpenBao KV
  sub-secrets (platform coverage — see the gaps). The playlist host directory
  is the one **decided exclusion**: on 2026-12-20 the owner accepted no
  playlist backup (an accepted exposure, not coverage — no playlist mount or
  include set in any rollout PR, and the live job excludes it). The live
  `app.db` and its WAL/SHM sidecars are not backup inputs under the snapshot
  method (`-shm` is rebuildable in any case).
- **Disposable:** the preprod preview volume and the dev checkout database.
- **Coverage:** the rollout is applied and live — the owner-approved Backup
  apply recreated the zerobyte container (8b99dac966eb…, 10:55:10Z) with
  `/santa-data` read-only and the `WEBHOOK_*` env, the santa repository
  (`secret-santa-in-pi`) and volume went live (Pi config endpoints 200, nine
  pre-existing resources untouched), job `8WfAP7pV` is enabled, and the
  manual task `01a2931b…` produced the first real snapshot `7cf9bdde`
  holding only `app-backup.db` and four ads files — no live DB/WAL/SHM or
  playlist. Both prod coverage items (snapshot + ads media) are **current**
  per the coordinator's evidence review, with the snapshot evidence
  recorded on each item.
- **Consistency method:** selected by the owner on 2026-12-20 — the
  app-consistent snapshot file (better-sqlite3 `db.backup()`/`VACUUM INTO` to
  an atomically renamed snapshot file, integrity check as the gate, wired via
  zerobyte's fail-closed pre-backup webhook). It is proven in practice:
  secret-santa PR #66 merged (2026-12-20T10:44:21Z as `56e0d82e…`), the
  endpoint runs enabled with staged tokens, its internal tests passed, and
  the manual zerobyte task captured the first real snapshot (`7cf9bdde`).
  The method is **current** per the coordinator's evidence review.
- **Schedule / retention:** candidate A (nightly 03:40 Europe/Paris,
  keepLast 10) is live on job `8WfAP7pV` — cron `40 03 * * *`
  Europe/Paris, maxRetries 2/retryDelay 15, next run
  2026-12-21T03:40:00+01:00 — read live with evidence; both are **current**
  per the coordinator's evidence review. Candidates B (long tail)
  and C (peak-season 6-hour add-on) were not taken; the freshness threshold
  stays 26 h under this cadence.
- **Monitoring:** job warning/failure outcome alerting is **current** — the
  approved Discord destination id 1 test returned HTTP 200 at
  2026-12-20T11:24:31Z with read-back status=healthy and lastError=null,
  and the assignment verified Santa scheduleId 7 / destinationId 1 with
  warning+failure on and start/success intentionally silent; the separate
  26-hour freshness probe is a **deferred gap by owner decision** (not
  approved or planned implementation).
- **Restore:** the scratch restore rehearsal passed (2026-12-20) —
  `integrity_check` ok before boot, health HTTP 200 with db ok, 14 users and
  1 event counted only, scratch container/volume/temp dirs removed, prod
  container `e804417d` and DB size/mtime unchanged — the verified rehearsal
  against real snapshot `7cf9bdde`, so `rehearsed` is true with recorded
  evidence and the restore status is **current** per the coordinator's
  evidence review; no production restore was performed and future restores
  still require explicit owner order; runbook documented in the app
  repository.

## Owner decisions and follow-ups for the santa rollout

State after the 2026-12-20 owner decisions, the same-day merges and the
completed rollout — what is decided, what is applied and current, and what
stays open:

**Decided on 2026-12-20 and now current** (the coordinator's evidence review
completed the same day): the **consistency method** — the app-consistent
snapshot file, now
proven in practice (the secret-santa PR landed, the enabled endpoint
produced test and real snapshots with its staged tokens, and the scratch
restore rehearsal passed); the **cadence and retention** — candidate A
(nightly `40 03 * * *` Europe/Paris, keepLast 10), now live on job
`8WfAP7pV` with retries `maxRetries 2`/`retryDelay 15` read from the job;
and the **playlist exposure** — no playlist backup, explicitly accepted (no
playlist mount, no include set, no rollout PR scope; the operator re-sources
the files if they are ever lost).

**Merged and applied on 2026-12-20 (per-item status):**

1. **PR (secret-santa) — merged (PR #66):** the snapshot step — an **authenticated,
   non-public** maintenance endpoint at
   `POST /api/v1/backup/snapshot` (reachable only from the zerobyte network,
   never routed through the reverse proxy) that verifies the
   `Authorization: Bearer <SNAPSHOT_HOOK_TOKEN>` header (token from
   `secret/santa/prod/backup`, field `hook_secret`, delivered as
   `SNAPSHOT_HOOK_TOKEN`, fail-closed when unset) and uses
   `db.backup()`/`VACUUM INTO` to write `/data/app-backup.db` via temp file,
   fsync and atomic rename, gated on `PRAGMA integrity_check`; plus the
   ops-data runbook update to the snapshot method **and the ordered restore
   sequence** (stop → quarantine old db + sidecars → place → integrity
   check → start → health check). Status: merged 2026-12-20T10:44:21Z as
   `56e0d82ec87a323de28d1c50ccffa9b0c3de057b` (branch
   `feat/backup-snapshot-endpoint`, head
   `48133aeb4d11c2e52d7253e97a786f638be5ec54`), CI/SAST green, the
   coordinator reproduced its 43 focused tests; the automatic Arcane
   redeploy at 10:44:59Z put the endpoint in the running santa container —
   tokens staged (version 1, expiry 2027-01-19T10:48:25Z) and the internal
   tests passed: no-auth 401, wrong token 403, staged token 200 (status ok,
   integrity ok), a first 450560-byte test snapshot; the public path still
   404s with zero bytes — the Caddy block holds while the zerobyte side is
   live (see item 4).
2. **PRs (selfhosted-deployments) — merged:** the compose mount
   (`secret-santa_secret-santa-data` external, read-only) **and** the
   `Backups/provisioning.json` entries for the santa repository and volume
   merged on main (PR #10, 2026-12-20T00:47:49Z, merge commit
   `3246959f0fd6b447988ae209736902f074791946`, approved head
   `3dd2442e67008a4547e9afa0569d659ca9a48350`), plus the post-merge docs
   update (PR #11, merged 2026-12-20T00:55:05Z as
   `69111a24ee9aff0bd1ee9f92fc8098d0c9ee3616`) — merged and applied: the
   owner-approved apply of 2026-12-20 (gitops sync plus redeploy/recreate,
   zerobyte container recreated 10:55:10Z) put the santa repository and
   volume live with the nine pre-existing UI-managed resources untouched.
   Also merged and live (a separate ReverseProxy change): the public-path
   block — deployments PR #12, merged 2026-12-20T10:20:52Z as
   `100703564d03158919a1c4799800e6a562c3b34c` (approved head
   `7b3a5e00b82ee028e4d85e08d0a0413e6010b53b`), live in the
   `reverse_proxy_caddy` container the owner-approved forceRecreate
   redeploy created at 10:42:44Z (item 4 has the probe evidence).
   No playlist mount (the playlist
   exposure is accepted, decided above).

**Completed rollout steps (credential cleanup explicitly open — see the still-open list):**

3. **Production apply of the desired state — done (2026-12-20):** the
   desired state was merged on the deployments main and the owner-approved
   widened provisioning scope plus the apply itself have run: the approved
   operator ran the Arcane gitops sync for the zerobyte stack plus a project
   redeploy/recreate, the zerobyte container was recreated
   (8b99dac966eb…, 10:55:10Z), and the resource delta verified — santa
   repository `secret-santa-in-pi` and volume live and healthy, Pi
   `santa/config=200` and `places/config=200`, nine pre-existing resources
   untouched. No zerobyte API key was involved.
   **Precondition resolved; the merge caused no redeploy and no
   provisioning apply (2026-12-20):** the
   Backup sync's redeployPolicy was changed from running to never (owner
   decision, coordinator-applied and live-verified at 00:42Z); PRs #4 and
   #10 then merged at 00:47:49Z and the post-merge read at 00:49Z found the
   policy still `never`, the zerobyte container unchanged (created
   2026-12-19T18:51:26Z, still running — no merge-time recreate) and the
   Backup sync's lastSyncCommit still the pre-merge
   `462863c1b4be94c22665c18f5c95a1e71ecf1279` (automatic file sync
   pending); the file sync then completed at 00:52:34Z (lastSyncCommit
   advanced to the merged `3246959f0fd6b447988ae209736902f074791946`,
   status success, still no redeploy, container unchanged) — a merge may
   sync files automatically, but the provisioning
   applies only on this explicit owner manual redeploy while the policy
   stays `never`. Re-read 10:10Z: the policy still holds, the container is
   unchanged, and lastSyncCommit has advanced again to
   `d57773914ce21bb5cdb7ad6dddaedcf2ae70921f` (the main as of the
   08:03:52Z revert, which includes docs PR #11 of 00:55:05Z) — still no
   redeploy and no provisioning apply.
4. **Webhook configuration (fixed integration contract) — live:** the
   zerobyte pre-backup webhook POSTs internally to
   `http://santa:3000/api/v1/backup/snapshot` over a shared Docker network;
   the allowed origin and the 60-second timeout from `Backups/compose.yaml`
   (`WEBHOOK_ALLOWED_ORIGINS=http://santa:3000`, `WEBHOOK_TIMEOUT=60`;
   declared in the Arcane project env too) are live in the running zerobyte
   container since the 10:55:10Z apply, and the successful manual job run
   exercised them. The request carries
   `Authorization: Bearer <SNAPSHOT_HOOK_TOKEN>`; the app-side token lives
   in the OpenBao path `secret/santa/prod/backup` (field `hook_secret`),
   delivered as `SNAPSHOT_HOOK_TOKEN`, fail-closed when unset — the token
   value and the zerobyte-side header-injection step stay out of every
   repository and PR. The enabled contract is verified: separate
   prod/preprod tokens are staged as version 1 (expiry
   2027-01-19T10:48:25Z), the approved Santa redeploy completed, and the
   internal tests pass — no auth 401, wrong token 403, staged token 200
   (status ok, integrity ok), a first 450560-byte snapshot in 25 ms with
   `integrity_check` ok and no temp files left — while the public path
   still answers 404 with zero bytes (the Caddy block holds). The zerobyte
   side went live with the 10:55:10Z apply: the recreated container mounts
   `/santa-data` read-only and carries the `WEBHOOK_*` env, the job's
   pre-webhook is configured with bearer auth, and the manual task
   exercised the full chain end to end.
   **Public-path block — merged and live (2026-12-20):** the owner chose
   to block the public Caddy path before the endpoint could go live —
   deployments PR #12 merged at 10:20:52Z as
   `100703564d03158919a1c4799800e6a562c3b34c` (approved head
   `7b3a5e00b82ee028e4d85e08d0a0413e6010b53b`); a default redeploy left
   the container unchanged, and the owner-approved forceRecreate redeploy
   then created `reverse_proxy_caddy`
   `dfdf45a2b4a8abec73a3cea140ce8f5a71b242ecf7d845676a26f2f921b540e9` at
   10:42:44Z (all three services running at 10:43Z; the HTTP/2 error did
   not prevent recreation). Probes at block time (before the endpoint went
   live): public prod and staging return empty 404s for
   `/api/v1/backup/snapshot` and its query variant, while prod `/` and
   `/api/health` return 200 and `/api/v1/backup/snapshotX` still reaches
   the app (401, 24 bytes); staging's other routes return 502 because
   santa-staging is absent — the exact hook path is blocked first. The
   direct internal zerobyte → santa traffic stays allowed:
   `http://santa:3000/` returns 200 from zerobyte, and since the
   10:55:10Z apply the running zerobyte mounts `/santa-data` read-only,
   carries the `WEBHOOK_*` env, and its job's pre-webhook calls the
   endpoint with bearer auth; the Backup sync's redeployPolicy remains
   `never`. The public Caddy fallback (PR #66's alternative of calling
   the webhook through the public site) is not approved.
5. **Owner-managed job settings via the zerobyte API — done (2026-12-20):**
   the approved operator created job `8WfAP7pV`
   (`secret-santa-backup-to-pi`) and triggered the manual task
   `01a2931b-0f86-7162-bc6f-a1554e151cc1` through the zerobyte API using
   the `X-API-Key` header with the short-lived OpenBao-held
   `secret/tooling/zerobyte-admin` key — enabled, cron `40 03 * * *`
   Europe/Paris, keepLast 10, include `/app-backup.db` and `/ads`, live
   `app.db`/`-wal`/`-shm` and the playlist excluded, maxRetries 2/retryDelay
   15, pre-webhook `http://santa:3000/api/v1/backup/snapshot` with bearer
   auth; the manual task succeeded (snapshot `7cf9bdde`: only
   `app-backup.db` and four ads files, no live DB/WAL/SHM/playlist); next
   backup 2026-12-21T03:40:00+01:00. Still pending owner confirmation: the
   API-key revocation in zerobyte Settings, the deletion of
   `secret/tooling/zerobyte-admin`, and the withdrawal of the temporary
   super-operator read grant.
   **Evidence review (2026-12-20):** the fresh evidence exists (snapshot
   `7cf9bdde` with the full include set, the live job read, the passed
   rehearsal) and the coordinator reviewed it; the manifest statuses
   flipped to `current` with the required evidence references in that
   review.

6. **Notification test/assignment — done (2026-12-20), alerting current:**
   the approved Discord destination id 1 test returned HTTP 200 at
   11:24:31Z with read-back status=healthy and lastError=null (the
   destination recovered after the 2026-12-18 DNS failure; the owner keeps
   Discord), and the assignment PUT returned 200 with GET verifying Santa
   scheduleId 7 / destinationId 1 — notifyOnStart=false,
   notifyOnSuccess=false (start/success intentionally silent),
   notifyOnWarning=true, notifyOnFailure=true, verified by selfhosted
   PR #17 merged 11:29:17Z as `ec26419eaacd743404d234c2fd483a71508f3636`.
   The job's warning/failure outcomes now alert through this destination.
   For cold-copy hooks, a failed post-backup start hook stays an alert the
   on-call closes only after the container is verified running again.
   **Freshness probe — deferred by owner decision:** the separate 26-hour
   probe was deferred, so it is not running, not approved, and not planned
   implementation; its design would first use a no-zerobyte-API option
   (read-only restic access with the repository password held outside
   OpenBao), separate from the OpenBao platform monitoring decision.


**Still open (explicitly open after the rollout — owner approval/order
required):**

7. **Freshness probe — deferred by owner decision:** the separate 26-hour
   freshness probe was deferred by the owner — not approved and not
   planned implementation; its on-record design would first use a
   no-zerobyte-API option (read-only restic access with the repository
   password held outside OpenBao). This deferral is separate from the OpenBao
   platform monitoring decision.
8. **OpenBao platform backup design — approved, implementation open:** a
   separate OpenBao platform backup design task was approved on
   2026-12-20; OpenBao platform coverage itself remains a **gap** (no
   OpenBao volume in the backup inventory) and no live implementation is
   approved or performed.
9. **Credential cleanup — pending owner confirmation:** revoke the
   short-lived zerobyte API key in zerobyte Settings, delete the
   `secret/tooling/zerobyte-admin` entry, and withdraw the temporary
   super-operator read grant; none of these has been confirmed as done.
