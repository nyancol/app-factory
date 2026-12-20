---
name: ops-data
description: SQLite backup/restore for "hello" — app-consistent snapshot endpoint + zerobyte volume backups (restores run ONLY on explicit order). Use when checking backup freshness, wiring the backup webhook, or restoring prod data after an explicit order.
---

# Hello Data Skill

> Guardrail: the stop / restore-into-volume / start + integrity-check
> sequence is the SOLE exception to the router's "never restart/exec prod"
> rule, and runs ONLY on explicit owner order. Without one: assess + prepare
> the exact steps, do not execute.

Two-layer SQLite backup for prod (volume `hello-data`, WAL mode):

1. **App-consistent snapshot** — `POST /api/v1/backup/snapshot` with the
   bearer token (KV `secret/hello/prod/backup`, field `hook_secret`): the
   app writes an app-consistent snapshot (`VACUUM INTO` → fsync →
   `PRAGMA integrity_check` → atomic rename) to the snapshot path
   (`app-backup.db` next to the live db). Fail-closed contract: token unset
   → 404, no auth → 401, wrong token → 403, staged token → 200 with
   integrity ok. The public Caddy route answers 404 for this exact path —
   the approved caller is zerobyte → container traffic on `caddy_public`.
2. **zerobyte volume backups** — the nightly cron includes the snapshot
   file and excludes the live `app.db`/`-wal`/`-shm`; `keepLast` retention
   per the owner's choice; start/success intentionally silent,
   warning/failure assigned to the Discord destination.

## Freshness check

Report the newest snapshot age and last schedule status — counts and
verdicts, never row contents. A schedule that silently stops producing
snapshots is the failure mode to watch (run-failure alerting is the live
channel; the freshness probe is a platform decision, not an app one).

## Restore (explicit owner order ONLY)

- Target a scratch temp volume first (rehearsal); the prod volume only on
  the owner's explicit order.
- Sequence: stop the container → quarantine the live db and sidecars
  (`app.db`, `-wal`, `-shm`) → place the restored snapshot at
  `DATABASE_PATH` → `PRAGMA integrity_check` on a read-only handle →
  start → `/api/healthz` answers 200 with `db ok` → teardown the scratch
  volume.
- A restore is trustworthy only if the rehearsal path has passed; record
  the rehearsal with evidence.
