// The hello service — a complete, minimal App Factory Node app on the bare
// standard library (zero npm dependencies; the value is the structure, not
// the features):
//
//   GET  /                          public app banner (JSON)
//   GET  /api/healthz               health endpoint for operators and the
//                                   container healthcheck (status + db)
//   GET  /api/notes                 demo store reads   (OIDC-protected)
//   POST /api/notes                 demo store writes   (OIDC-protected)
//   *    /api/auth/*                OIDC login/callback/logout (skeleton)
//   POST /api/v1/backup/snapshot    backup webhook (bearer-token gated)
//
// Ops hygiene the standard expects, wired here: structured JSON logs
// (lib/log.mjs), per-request logging, JSON error handling that never leaks
// stack traces to callers, graceful shutdown on SIGTERM/SIGINT (compose
// stop_grace_period must exceed the drain), and a health endpoint the
// Dockerfile/compose healthcheck probes on the PORT env — ports are never
// hardcoded.
import { createServer as createHttpServer } from "node:http";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { log } from "./lib/log.mjs";
import { readConfig, ConfigError } from "./lib/config.mjs";
import { openDb, closeDb, listNotes, addNote } from "./lib/db.mjs";
import { createBackupHandler } from "./lib/backup.mjs";
import { createOidc } from "./lib/oidc.mjs";

const here = dirname(fileURLToPath(import.meta.url));

export function createServer(config, db, { log: appLog = log } = {}) {
  const backupHandler = createBackupHandler(config, db, appLog);
  const oidc = createOidc(config, appLog);

  const server = createHttpServer((req, res) => {
    const startedAt = Date.now();
    const url = new URL(req.url ?? "/", `http://${req.headers.host ?? "localhost"}`);
    const path = url.pathname;

    res.on("finish", () => {
      appLog.info("http_request", {
        method: req.method,
        path,
        status: res.statusCode,
        duration_ms: Date.now() - startedAt,
      });
    });

    handle(req, res, path, url).catch((err) => {
      appLog.error("unhandled_error", {
        method: req.method,
        path,
        error: err instanceof Error ? err.message : String(err),
      });
      if (!res.headersSent) {
        const payload = JSON.stringify({ error: "internal_error" });
        res.writeHead(500, {
          "Content-Type": "application/json",
          "Content-Length": Buffer.byteLength(payload),
        });
        res.end(payload);
      } else {
        res.end();
      }
    });
  });

  async function handle(req, res, path, url) {
    // The backup webhook must be reachable even while OIDC is enabled: it is
    // a machine-to-machine endpoint with its own bearer-token gate.
    if (path === "/api/v1/backup/snapshot") {
      backupHandler(req, res);
      return;
    }

    const isPublic = path === "/" || path === "/api/healthz" || (oidc?.isPublicPath(path) ?? false);
    if (!isPublic && oidc && !oidc.guard(req, res, path)) return;
    // Without OIDC (dev/auto-off) every route stays reachable — the boot log
    // says so loudly; fail-closed remains a production property.

    if (req.method === "GET" && path === "/") {
      replyJson(res, 200, {
        app: config.service,
        message: "Hello from the App Factory template",
        endpoints: ["/api/healthz", "/api/notes", "/api/auth/login", "/api/v1/backup/snapshot"],
        oidc: oidc ? "enabled" : "disabled",
      });
      return;
    }

    if (req.method === "GET" && path === "/api/healthz") {
      let dbStatus = "ok";
      try {
        db.prepare("SELECT 1").get();
      } catch (err) {
        dbStatus = "error";
        appLog.error("healthz_db_check_failed", { error: err instanceof Error ? err.message : String(err) });
      }
      replyJson(res, dbStatus === "ok" ? 200 : 503, {
        status: dbStatus === "ok" ? "ok" : "degraded",
        db: dbStatus,
        uptime_s: Math.floor(process.uptime()),
      });
      return;
    }

    if (oidc && oidc.routes[path]) {
      await oidc.routes[path](req, res, url);
      return;
    }

    if (path === "/api/notes") {
      if (req.method === "GET") {
        replyJson(res, 200, { notes: listNotes(db) });
        return;
      }
      if (req.method === "POST") {
        const body = await readJsonBody(req);
        if (body.status === "too_large") {
          replyJson(res, 413, { error: "payload_too_large" });
          return;
        }
        if (body.status !== "ok") {
          replyJson(res, 400, { error: "invalid_json" });
          return;
        }
        const text = typeof body.value?.text === "string" ? body.value.text.trim() : "";
        if (!text || text.length > 500) {
          replyJson(res, 400, { error: "invalid_body", detail: "text must be a non-empty string of at most 500 characters" });
          return;
        }
        replyJson(res, 201, { note: addNote(db, text) });
        return;
      }
      replyJson(res, 405, { error: "method_not_allowed", allow: "GET, POST" });
      return;
    }

    replyJson(res, 404, { error: "not_found" });
  }

  return server;
}

function replyJson(res, status, body) {
  const payload = JSON.stringify(body);
  res.writeHead(status, { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(payload) });
  res.end(payload);
}

// Resolves { status: "ok", value } or { status: "too_large" | "invalid" | "empty" }.
// The caller replies — this helper never writes a response.
function readJsonBody(req, limitBytes = 64 * 1024) {
  return new Promise((resolve) => {
    let size = 0;
    const chunks = [];
    let tooLarge = false;
    req.on("data", (chunk) => {
      size += chunk.length;
      if (size > limitBytes) tooLarge = true;
      else chunks.push(chunk);
    });
    req.on("end", () => {
      if (tooLarge) {
        resolve({ status: "too_large" });
        return;
      }
      if (chunks.length === 0) {
        resolve({ status: "empty" });
        return;
      }
      try {
        resolve({ status: "ok", value: JSON.parse(Buffer.concat(chunks).toString("utf8")) });
      } catch {
        resolve({ status: "invalid" });
      }
    });
    req.on("error", () => resolve({ status: "invalid" }));
  });
}

/** Boot: config → db → listen, with the structured startup logs. */
export function main(env = process.env) {
  let config;
  try {
    config = readConfig(env);
  } catch (err) {
    if (err instanceof ConfigError) {
      log.error("config_invalid", { error: err.message });
      process.exit(1);
    }
    throw err;
  }

  const appVersion = (() => {
    try {
      return JSON.parse(readFileSync(join(here, "package.json"), "utf8")).version ?? "unknown";
    } catch {
      return "unknown";
    }
  })();

  log.info("boot", {
    service: config.service,
    version: appVersion,
    production: config.production,
    port: config.port,
    database_path: config.databasePath,
    snapshot_path: config.snapshotPath,
  });
  if (config.ephemeralSessionSecret) {
    log.warn("dev_session_secret_ephemeral", {
      detail: "no SESSION_SECRET in a non-production environment — sessions reset on every boot",
    });
  }
  if (!config.oidcEnabled) {
    log.warn("oidc_disabled", {
      mode: config.oidcMode,
      detail: "the app runs unauthenticated — OIDC_MODE=off or a non-production environment",
    });
  }

  const db = openDb(config.databasePath);
  const server = createServer(config, db);

  // Graceful shutdown: stop accepting, drain in-flight requests, close the
  // database, exit. compose's stop_grace_period must exceed this drain.
  const GRACE_MS = 10_000;
  let shuttingDown = false;
  async function shutdown(signal) {
    if (shuttingDown) return;
    shuttingDown = true;
    log.info("shutdown_started", { signal });
    const force = setTimeout(() => {
      log.error("shutdown_forced", { detail: "connections did not drain in time" });
      process.exit(1);
    }, GRACE_MS);
    server.closeIdleConnections?.();
    server.close(async () => {
      clearTimeout(force);
      closeDb(db);
      log.info("shutdown_complete", { signal });
      process.exit(0);
    });
  }
  process.on("SIGTERM", () => shutdown("SIGTERM"));
  process.on("SIGINT", () => shutdown("SIGINT"));

  server.listen(config.port, config.host, () => {
    log.info("listening", { host: config.host, port: config.port });
  });
  return { server, config, db };
}

const isMain = process.argv[1] && process.argv[1] === fileURLToPath(`${import.meta.url}`);
if (isMain) {
  main();
}
