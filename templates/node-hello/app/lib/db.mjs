// The app's store: a tiny SQLite database via node:sqlite (built into Node —
// zero npm dependencies). It exists so the whole App Factory backup pattern
// is demonstrable end to end: a live WAL database plus an app-consistent
// snapshot file that zerobyte includes, while the live db/wal/shm stay
// excluded from the backup include set.
//
// Consistency method (the santa/brick/places standard, see app-factory
// docs/backup-procedure.md): the app produces the snapshot file itself —
// `VACUUM INTO` a fresh temp path, fsync, PRAGMA integrity_check on the
// finished file, then an atomic rename onto the final name. restic never
// sees a half-written snapshot, and a failed integrity check fails the
// endpoint (which fails the zerobyte run via its fail-closed pre-backup
// webhook) instead of shipping an unusable file.
import { DatabaseSync } from "node:sqlite";
import { closeSync, fsyncSync, mkdirSync, openSync, renameSync, statSync, unlinkSync } from "node:fs";
import { dirname } from "node:path";

export class BackupError extends Error {}

export function openDb(path) {
  const dir = dirname(path);
  if (dir && dir !== "." && dir !== "/") mkdirSync(dir, { recursive: true });
  const db = new DatabaseSync(path);
  db.exec("PRAGMA journal_mode = WAL");
  db.exec("PRAGMA foreign_keys = ON");
  migrate(db);
  return db;
}

export function closeDb(db) {
  try {
    db.close();
  } catch (err) {
    // already closed or mid-transaction — shutdown proceeds regardless
  }
}

function migrate(db) {
  db.exec(`
    CREATE TABLE IF NOT EXISTS notes (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      text TEXT NOT NULL,
      created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
    );
  `);
  // One seed row so a fresh snapshot carries real content, not just schema.
  const count = db.prepare("SELECT COUNT(*) AS c FROM notes").get().c;
  if (count === 0) {
    db.prepare("INSERT INTO notes (text) VALUES (?)").run("hello, factory");
  }
}

export function listNotes(db) {
  return db.prepare("SELECT id, text, created_at FROM notes ORDER BY id DESC").all();
}

export function addNote(db, text) {
  const result = db.prepare("INSERT INTO notes (text) VALUES (?)").run(text);
  return db
    .prepare("SELECT id, text, created_at FROM notes WHERE id = ?")
    .get(result.lastInsertRowid);
}

/**
 * Write an app-consistent snapshot of the database to `destPath`.
 * Returns { path, bytes, integrity }. Throws BackupError on any failure —
 * the backup endpoint turns that into a 500, and zerobyte's pre-backup
 * webhook stops the run before restic starts.
 */
export function writeSnapshot(db, destPath) {
  if (!db) throw new BackupError("no database handle");
  // VACUUM INTO refuses to overwrite an existing file, and a leftover temp
  // file would let restic pick up a stale artifact — use a fresh temp path
  // per call and clean it up on failure.
  const tempPath = `${destPath}.tmp-${process.pid}-${Date.now()}`;
  try {
    db.exec(`VACUUM INTO '${tempPath.replaceAll("'", "''")}'`);
    fsyncPath(tempPath);

    const check = new DatabaseSync(tempPath, { readOnly: true });
    let integrity;
    try {
      integrity = check.prepare("PRAGMA integrity_check").get();
    } finally {
      check.close();
    }
    const verdict = integrity?.integrity_check;
    if (verdict !== "ok") {
      throw new BackupError(`integrity_check failed on the fresh snapshot: ${verdict}`);
    }

    renameSync(tempPath, destPath);
    fsyncPath(destPath);
    return { path: destPath, bytes: statSync(destPath).size, integrity: verdict };
  } catch (err) {
    try {
      unlinkSync(tempPath);
    } catch {
      // the temp file may never have been created — nothing to clean up
    }
    throw err instanceof BackupError ? err : new BackupError(err.message);
  }
}

// fsync the file's data before the rename publishes the name restic reads.
function fsyncPath(path) {
  const fd = openSync(path, "r+");
  try {
    fsyncSync(fd);
  } finally {
    closeSync(fd);
  }
}
