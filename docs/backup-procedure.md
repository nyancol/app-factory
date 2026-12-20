# Backup and restore procedure (reusable template)

This is app-factory's reusable procedure for one application's backup and
restore: what data must be preserved, who owns each part, what the backup
schedule and retention are, how a restore is verified, and what may honestly
be claimed at each point. Each application instantiates it as the
`operations.backup` block of its manifest — the first instantiation is
Santa's, in [`apps/santa/app.json`](../apps/santa/app.json). The procedure
follows the charter in [`docs/boundaries.md`](boundaries.md): app-factory
proposes and records; owning repositories and the owner's approved operators
act. Nothing here is applied by app-factory itself.

The procedure was written against the platform's live practice (verified
read-only 2026-12-19/20): **zerobyte** (restic) snapshots volumes nightly to
Pi-side REST repositories, restores run only on explicit owner order with a
rehearsal first, and app manifests record backup as a `gap` until a fresh
snapshot proves coverage. A backup a runbook mentions but zerobyte does not
have does not exist.

## 1. Inventory the data stores

Walk the application's reality read-only and list every store separately:

- **Volumes and bind mounts.** Read the live container's mounts, not just the
  compose file. For each mount record: docker volume name (or host path),
  container path, read/write mode, and what the files actually are (inspect
  the live volume read-only). Watch for bind mounts *inside* a volume mount —
  a snapshot of the volume never sees the overlaid files.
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

## 2. Classify and set the include lists

- SQLite in WAL mode: the crash-consistent three-file set `app.db`,
  `app.db-shm`, `app.db-wal` snapped together (restore replays the WAL; this
  is the live practice — the places schedule uses exactly these paths).
- Application-written media directories referenced by the database join the
  include list *only for apps that have them* (santa's `/ads` is the first
  case; places has none).
- Host-managed material mounted into the container (playlists, media
  libraries) is **not** covered by a volume snapshot; record it as its own
  coverage item and route the owner decision (host-file copy, operator
  procedure, or accepted exposure).

## 3. Mount the store into zerobyte (PR in the deployments repository)

The read-only volume mount is desired state, so it lands as a PR in
`nyancol/selfhosted-deployments` (`Backups/compose.yaml`): declare the
application volume `external: true` (zerobyte never creates or writes it) and
mount it `:ro` into the zerobyte container — same shape as
`places_places-data` and `lgtm_lgtm-data`. The exact mount point is the
owner's choice; include paths are store-relative, so they do not depend on it.
The owner merges and Arcane applies it.

## 4. Create the repository and the schedule (owner order, live zerobyte)

zerobyte provisioning files cover repositories and volumes only — jobs,
schedules, retention and notification destinations stay UI/API-managed
(`Backups/PROVISIONING.md`). So after the mount PR, the owner creates — in the
live zerobyte UI/API, by explicit order — the standard triplet:

| Part | Standard value | Notes |
|---|---|---|
| Repository | `<app>-in-pi`, rest backend `http://192.168.1.121:8000`, path `<app>` | matches the five live repositories; the REST path is the short name, never the volume name (the places `places` vs `places-data` trap) |
| Schedule | `<app>-backup-to-pi`, enabled, nightly cron in `Europe/Paris` | stagger the slot between the existing schedules; record cron + timezone in the manifest |
| Include paths | the step-2 set, store-relative | nothing more, nothing less |
| Retention | `keep last 10` | matches all five live schedules |
| Retries | up to 2, 15 minutes apart | the live places values |

## 5. Verify a fresh snapshot before claiming anything

Fresh = the newest snapshot for the app is younger than 26 hours and contains
the full include set. Only then may the manifest's `coverage` items, and the
`schedule`/`retention` blocks read from the live scheduler, flip to
`current` — with the verification date and evidence recorded. Until that
happens the whole `operations.backup` block stays `gap`, whatever the
runbooks say.

**Keep it fresh: recurring reporting.** The freshness rule is a standing
check, not a one-time gate. The app's runbook defines the cadence (santa's
ops-data skill: check before any rollback, in the weekly reliability report,
or whenever asked); the report states the newest snapshot's age, the
schedule's last status and any error — counts and verdicts only, never row
contents. The reporting itself only starts once coverage exists: with no
snapshot source there is nothing to report on, and the cadence stays
`planned` in the manifest like the schedule it watches.

## 6. Verify restores, not just backups

A restore runs only on explicit owner order, rehearsal first:

1. **Rehearsal** (before trusting a new repository, yearly after): restore the
   newest green snapshot into an *empty temp volume*, serve it with a scratch
   container, run the app's integrity check (SQLite: `PRAGMA integrity_check`
   through a read-only handle) and the app's own health check. Only after a
   verified rehearsal may `restore.rehearsed` become `true` and the restore
   block approach `current`.
2. **Real restore** (prod): stop the app container, restore the chosen
   snapshot into the prod volume, start the container, run the integrity and
   health checks again. Never restore a snapshot that failed its integrity
   check without flagging it and proposing the previous one.
3. **Cross-tier rule:** a disposable tier's volume (dev, preview) is never a
   restore source or target for prod.

The canonical runbook lives in the application repository (santa:
`.agents/skills/ops-data/SKILL.md`); the manifest references it and mirrors
the sequence in the abstract. A stale runbook (one that documents coverage
that does not exist) is a PR to the application repository, not an excuse to
lower the manifest's status.

## 7. Record honestly, flip only with evidence

| Claim | Flips to `current` only when |
|---|---|
| `coverage` item | a fresh snapshot (< 26 h) contains its include set |
| `schedule` | read from the live scheduler (cron, timezone, name) |
| `retention` | read from the live scheduler |
| `restore` | a verified rehearsal against a real snapshot exists |
| `operations.backup` (block) | the coverage, schedule, retention and restore facts above are verified on one pass |

Every `gap` carries a note explaining what is missing or unverified —
mechanically enforced by `tools/validate.py`. Designed-but-unimplemented
values (proposed cron, proposed retention) are recorded as `planned`, which
makes them reviewable without implying they exist.

## Ownership matrix

| Part | Owner | Where |
|---|---|---|
| Application data (volumes, files, data store contract) | the application repository | its compose files and data store; the store facts live in the app manifest |
| Read-only mount into zerobyte | `nyancol/selfhosted-deployments` | `Backups/compose.yaml` (via PR) |
| Repository, schedule, retention, live runs | the owner, in live zerobyte | UI/API on explicit order (provisioning is file-unsupported for jobs/schedules) |
| Restore runbook | the application repository | `.agents/skills/ops-data/SKILL.md` (santa) |
| Procedure template and manifest record | `nyancol/app-factory` (this repository) | `docs/backup-procedure.md`, `apps/<slug>/app.json` |

## Santa instantiation (summary)

The full record with evidence is
[`apps/santa/app.json`](../apps/santa/app.json) → `operations.backup`; the
state on 2026-12-20:

- **Must preserve:** the prod SQLite set (`app.db` + `-shm` + `-wal`,
  volume `secret-santa_secret-santa-data`), the app-written `/data/ads`
  media, the operator-managed playlist host directory, and santa's OpenBao KV
  sub-secrets (platform coverage — see the gaps).
- **Disposable:** the preprod preview volume and the dev checkout database.
- **Coverage:** gap — no santa repository, volume, schedule or task exists in
  zerobyte (fresh read-only inventories 2026-12-20, re-read again at
  00:21Z the same day) and the volume is not mounted into zerobyte. A
  conflicting operator report claiming nightly santa snapshots into
  `secret-santa-in-pi` was checked against this live evidence and does not
  hold: those names exist only in documentation and proposals, not in the
  scheduler.
- **Schedule / retention:** planned — nightly `40 03 * * *` Europe/Paris,
  `keep last 10`, up to 2 retries 15 minutes apart.
- **Restore:** planned, never rehearsed (no snapshot exists to rehearse
  against); runbook documented in the app repository.
- **Stale documentation:** the app's ops-data skill describes a nightly prod
  snapshot that does not exist live — flagged, not believed.

## Owner decisions and follow-ups required for the santa rollout

In order, each explicit:

1. **PR (selfhosted-deployments):** add `secret-santa_secret-santa-data` as an
   external read-only volume in `Backups/compose.yaml` (exact mount point is
   the owner's choice).
2. **Owner order (live zerobyte):** create repository `secret-santa-in-pi`
   (rest `http://192.168.1.121:8000`, path `secret-santa`) and schedule
   `secret-santa-backup-to-pi` with the planned cron, include set and
   retention.
3. **Playlist host directory:** decide whether it is backed up (host-file
   copy or documented operator procedure) or left as an accepted exposure.
4. **Platform decision:** whether OpenBao itself joins the backup inventory
   (no OpenBao volume exists today); santa's own KV recovery is a re-import
   from source systems, but the Resend key and GitHub App private key are only
   re-obtainable from their providers.
5. **PR (secret-santa):** update `.agents/skills/ops-data/SKILL.md` so the
   runbook matches reality once the schedule is live (today it describes
   coverage that does not exist).
6. **Start the freshness reporting:** once a schedule exists, fold the
   freshness check into the owner's weekly reliability report and the
   pre-rollback check.
7. **Re-verify read-only:** fresh snapshot present with the full include set
   → flip coverage/schedule/retention to `current` in the manifest; a
   completed rehearsal → `restore` follows. Nothing flips before that.
