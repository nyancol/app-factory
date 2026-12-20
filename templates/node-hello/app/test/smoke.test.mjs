// The template smoke test — the local, runnable proof the onboarding
// checklist relies on:
//
//   node --test test/
//
// Covers exactly the App Factory contract:
//   - /api/healthz answers 200 with status ok and db ok;
//   - the backup snapshot endpoint rejects unauthenticated calls (401),
//     rejects a wrong bearer token (403), and succeeds with the staged
//     token (200) writing an integrity-checked snapshot file;
//   - with the token unset the endpoint fails closed (404) instead of
//     running unauthenticated;
//   - the demo store round-trips (POST + GET);
//   - production config fails closed (no session secret, OIDC required
//     without credentials, half an OpenBao bootstrap pair).
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, rmSync, existsSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createServer } from "../server.mjs";
import { readConfig, ConfigError } from "../lib/config.mjs";
import { openDb, closeDb } from "../lib/db.mjs";
import { bootstrapState, VaultError } from "../docker/prod-entrypoint.mjs";

// Dummy credential values for the smoke run only — obviously fake, never a
// real credential (the same posture as the repository's test fixtures).
const DUMMY_SESSION_SECRET = "smoke-test-session-secret-not-a-real-credential";
const DUMMY_HOOK_TOKEN = "smoke-test-hook-token-not-a-real-credential";

const WORK = mkdtempSync(join(tmpdir(), "hello-smoke-"));
const BASE_CONFIG = {
  NODE_ENV: "test",
  PORT: "0",
  HOST: "127.0.0.1",
  DATABASE_PATH: join(WORK, "data", "app.db"),
  SNAPSHOT_PATH: join(WORK, "data", "app-backup.db"),
  SESSION_SECRET: DUMMY_SESSION_SECRET,
  APP_ORIGIN: "http://localhost:3000",
  OIDC_MODE: "off",
  SNAPSHOT_HOOK_TOKEN: DUMMY_HOOK_TOKEN,
};

function startServer(extraEnv = {}) {
  const config = readConfig({ ...BASE_CONFIG, ...extraEnv });
  const db = openDb(config.databasePath);
  const server = createServer(config, db);
  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => {
      const port = server.address().port;
      resolve({
        config,
        server,
        base: `http://127.0.0.1:${port}`,
        close: () =>
          new Promise((done) => {
            closeDb(db);
            server.close(done);
          }),
      });
    });
  });
}

let app;
before(async () => {
  app = await startServer();
});
after(async () => {
  await app.close();
  rmSync(WORK, { recursive: true, force: true });
});

test("healthz answers 200 with status ok and db ok", async () => {
  const res = await fetch(`${app.base}/api/healthz`);
  assert.equal(res.status, 200);
  const body = await res.json();
  assert.equal(body.status, "ok");
  assert.equal(body.db, "ok");
});

test("root banner is public and names the endpoints", async () => {
  const res = await fetch(`${app.base}/`);
  assert.equal(res.status, 200);
  const body = await res.json();
  assert.equal(body.app, "hello");
});

test("backup endpoint: no auth is 401", async () => {
  const res = await fetch(`${app.base}/api/v1/backup/snapshot`, { method: "POST" });
  assert.equal(res.status, 401);
  assert.deepEqual(await res.json(), { error: "unauthorized" });
});

test("backup endpoint: wrong bearer token is 403", async () => {
  const res = await fetch(`${app.base}/api/v1/backup/snapshot`, {
    method: "POST",
    headers: { Authorization: "Bearer wrong-token-entirely" },
  });
  assert.equal(res.status, 403);
  assert.deepEqual(await res.json(), { error: "forbidden" });
});

test("backup endpoint: staged token writes an integrity-checked snapshot (200)", async () => {
  const res = await fetch(`${app.base}/api/v1/backup/snapshot`, {
    method: "POST",
    headers: { Authorization: `Bearer ${BASE_CONFIG.SNAPSHOT_HOOK_TOKEN}` },
  });
  assert.equal(res.status, 200);
  const body = await res.json();
  assert.equal(body.status, "ok");
  assert.equal(body.integrity, "ok");
  assert.ok(body.bytes > 0);
  assert.ok(existsSync(app.config.snapshotPath), "the snapshot file must exist at the known path");
  assert.equal(statSync(app.config.snapshotPath).size, body.bytes);
});

test("backup endpoint: non-POST is 405", async () => {
  const res = await fetch(`${app.base}/api/v1/backup/snapshot`);
  assert.equal(res.status, 405);
});

test("fail closed: without a configured token the endpoint answers 404", async () => {
  const app2 = await startServer({ SNAPSHOT_HOOK_TOKEN: "" });
  try {
    const res = await fetch(`${app2.base}/api/v1/backup/snapshot`, { method: "POST" });
    assert.equal(res.status, 404);
  } finally {
    await app2.close();
  }
});

test("demo store round-trips (POST then GET)", async () => {
  const post = await fetch(`${app.base}/api/notes`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text: "smoke note" }),
  });
  assert.equal(post.status, 201);
  const created = await post.json();
  assert.equal(created.note.text, "smoke note");

  const get = await fetch(`${app.base}/api/notes`);
  assert.equal(get.status, 200);
  const body = await get.json();
  assert.ok(body.notes.some((note) => note.text === "smoke note"));
});

test("invalid JSON body is a 400, not a hang", async () => {
  const res = await fetch(`${app.base}/api/notes`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: "{not json",
  });
  assert.equal(res.status, 400);
});

test("unknown paths answer 404 JSON", async () => {
  const res = await fetch(`${app.base}/api/nope`);
  assert.equal(res.status, 404);
  assert.deepEqual(await res.json(), { error: "not_found" });
});

test("production config fails closed without a session secret", () => {
  assert.throws(
    () =>
      readConfig({
        NODE_ENV: "production",
        SESSION_SECRET: "",
        APP_ORIGIN: "https://hello.patates.club",
        OIDC_MODE: "off",
      }),
    ConfigError,
  );
});

test("production config fails closed when OIDC is required without credentials", () => {
  assert.throws(
    () =>
      readConfig({
        NODE_ENV: "production",
        SESSION_SECRET: "x".repeat(32),
        APP_ORIGIN: "https://hello.patates.club",
        OIDC_MODE: "required",
      }),
    ConfigError,
  );
});

test("production config fails closed on a short session secret", () => {
  assert.throws(
    () =>
      readConfig({
        NODE_ENV: "production",
        SESSION_SECRET: "too-short",
        APP_ORIGIN: "https://hello.patates.club",
        OIDC_MODE: "off",
      }),
    ConfigError,
  );
});

test("openbao loader: half a bootstrap pair fails closed", () => {
  assert.throws(() => bootstrapState({ BAO_ROLE_ID: "some-role-id" }), VaultError);
  assert.throws(() => bootstrapState({ BAO_SECRET_ID: "some-secret-id" }), VaultError);
  assert.equal(bootstrapState({}).enabled, false);
  assert.equal(bootstrapState({ BAO_ROLE_ID: "r", BAO_SECRET_ID: "s" }).enabled, true);
});
