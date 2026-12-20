// The backup snapshot endpoint: POST /api/v1/backup/snapshot.
//
// This is the App Factory backup contract (app-factory docs/
// backup-procedure.md; santa PR #66, brick PR #23 and places PR #78 are the
// live precedents):
//
//   - zerobyte's pre-backup webhook POSTs here with
//     `Authorization: Bearer <token>` right before restic runs.
//   - The token is the app-scoped SNAPSHOT_HOOK_TOKEN, staged in OpenBao at
//     secret/<app>/<env>/backup (field hook_secret) — never in a repo, a
//     manifest or a log.
//   - Fail closed: with the token unset the endpoint answers 404 (the
//     endpoint hides itself instead of running unauthenticated — the brick
//     precedent); a missing header is 401, a wrong token is 403.
//   - The snapshot itself is app-consistent (lib/db.mjs writeSnapshot:
//     VACUUM INTO, fsync, integrity_check gate, atomic rename) and lands on
//     a known path so the zerobyte job can include exactly that file while
//     the live db/wal/shm stay excluded.
//   - The endpoint is internal-only by contract: reachable from the zerobyte
//     container network, never routed through the reverse proxy — the
//     Caddy site blocks 404 the exact public path (see the onboarding
//     checklist before activating the endpoint).
import { timingSafeEqual } from "node:crypto";
import { writeSnapshot, BackupError } from "./db.mjs";

export function createBackupHandler(config, db, log) {
  return function backupHandler(req, res) {
    if (req.method !== "POST") {
      reply(res, 405, { error: "method_not_allowed", allow: "POST" });
      return;
    }

    // Fail closed when no token is configured: the endpoint answers 404 so
    // it neither runs unauthenticated nor discloses that the path exists.
    if (!config.snapshotToken) {
      log.warn("backup_endpoint_fail_closed", { reason: "SNAPSHOT_HOOK_TOKEN is not set" });
      reply(res, 404, { error: "not_found" });
      return;
    }

    const header = req.headers.authorization ?? "";
    const [scheme, token] = header.split(" ", 2);
    if (!token || scheme.toLowerCase() !== "bearer") {
      reply(res, 401, { error: "unauthorized" });
      return;
    }
    if (!safeEqual(token, config.snapshotToken)) {
      log.warn("backup_endpoint_rejected", { reason: "bearer token mismatch" });
      reply(res, 403, { error: "forbidden" });
      return;
    }

    const startedAt = Date.now();
    try {
      const snapshot = writeSnapshot(db, config.snapshotPath);
      log.info("backup_snapshot_written", {
        path: snapshot.path,
        bytes: snapshot.bytes,
        integrity: snapshot.integrity,
        took_ms: Date.now() - startedAt,
      });
      reply(res, 200, {
        status: "ok",
        integrity: snapshot.integrity,
        path: snapshot.path,
        bytes: snapshot.bytes,
        took_ms: Date.now() - startedAt,
      });
    } catch (err) {
      log.error("backup_snapshot_failed", {
        error: err instanceof BackupError ? err.message : "snapshot failed",
      });
      reply(res, 500, { error: "snapshot_failed" });
    }
  };
}

function safeEqual(provided, expected) {
  const a = Buffer.from(provided);
  const b = Buffer.from(expected);
  if (a.length !== b.length) return false;
  return timingSafeEqual(a, b);
}

function reply(res, status, body) {
  const payload = JSON.stringify(body);
  res.writeHead(status, { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(payload) });
  res.end(payload);
}
