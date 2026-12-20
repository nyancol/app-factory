// The environment contract: every variable the app reads, parsed once at
// boot. Fail closed in production — a missing or invalid required value
// aborts the boot with a structured error log and exit code 1, never a
// half-configured app (the same rule the santa/places/brick apps follow).
//
// Where values come from:
//   - prod:   OpenBao at boot, via docker/prod-entrypoint.mjs (the Arcane
//             env holds only the BAO_ROLE_ID/BAO_SECRET_ID bootstrap pair
//             plus structural values). No secret value lives in any file.
//   - dev:    the local environment (copy .env.example and fill in what you
//             need) — the entrypoint passes through untouched without the
//             bootstrap pair, and OIDC_MODE auto means unauthenticated dev.
import { randomBytes } from "node:crypto";

const PROD_MIN_SESSION_SECRET_LENGTH = 32;

function parsePort(value, fallback) {
  const port = Number.parseInt(value ?? "", 10);
  if (!Number.isInteger(port) || port < 1 || port > 65535) return fallback;
  return port;
}

function parseOidcMode(value) {
  const mode = (value ?? "auto").trim().toLowerCase();
  if (mode === "auto" || mode === "required" || mode === "off") return mode;
  throw new ConfigError(`OIDC_MODE must be one of auto | required | off (got ${JSON.stringify(value)})`);
}

export class ConfigError extends Error {}

export function readConfig(env) {
  const production = (env.NODE_ENV ?? "").trim() === "production";
  const port = parsePort(env.PORT, 3000);
  const host = (env.HOST ?? "0.0.0.0").trim() || "0.0.0.0";
  const databasePath = (env.DATABASE_PATH ?? "./data/app.db").trim();
  const snapshotPath = (env.SNAPSHOT_PATH ?? "./data/app-backup.db").trim();
  const appOrigin = (env.APP_ORIGIN ?? "").trim().replace(/\/+$/, "");
  const cookieSecure = (env.COOKIE_SECURE ?? "").trim()
    ? ["1", "true", "yes"].includes((env.COOKIE_SECURE ?? "").trim().toLowerCase())
    : production;

  const config = {
    production,
    port,
    host,
    databasePath,
    snapshotPath,
    appOrigin,
    cookieSecure,
    oidcMode: parseOidcMode(env.OIDC_MODE),
    oidcIssuer: (env.OIDC_ISSUER ?? "").trim().replace(/\/+$/, ""),
    oidcClientId: (env.OIDC_CLIENT_ID ?? "").trim(),
    oidcClientSecret: (env.OIDC_CLIENT_SECRET ?? "").trim(),
    oidcRedirectUri: (env.OIDC_REDIRECT_URI ?? "").trim(),
    snapshotToken: (env.SNAPSHOT_HOOK_TOKEN ?? "").trim(),
    service: "hello",
  };

  // Session secret: required in production (fail closed), ephemeral in dev.
  const sessionSecret = (env.SESSION_SECRET ?? "").trim();
  if (sessionSecret) {
    if (sessionSecret.length < PROD_MIN_SESSION_SECRET_LENGTH && production) {
      throw new ConfigError(
        `SESSION_SECRET must be at least ${PROD_MIN_SESSION_SECRET_LENGTH} characters in production.`,
      );
    }
    config.sessionSecret = sessionSecret;
  } else if (production) {
    throw new ConfigError("SESSION_SECRET is required in production (32+ characters).");
  } else {
    config.sessionSecret = randomBytes(32).toString("base64url");
    config.ephemeralSessionSecret = true;
  }

  // OIDC fail-closed rule: `required` always needs the full credential trio;
  // `auto` needs it only in production. `off` is the explicit unauthenticated
  // mode (the dev-only escape hatch — logged loudly at boot).
  const oidcWanted =
    config.oidcMode === "required" || (config.oidcMode === "auto" && production);
  if (oidcWanted) {
    const missing = ["oidcIssuer", "oidcClientId", "oidcClientSecret"].filter(
      (key) => !config[key],
    );
    if (missing.length > 0) {
      throw new ConfigError(
        `OIDC is required in this environment but OIDC_ISSUER/OIDC_CLIENT_ID/OIDC_CLIENT_SECRET are missing (prod reads them from OpenBao at boot). Missing: ${missing.join(", ")}.`,
      );
    }
    config.oidcEnabled = true;
  } else {
    config.oidcEnabled = false;
  }

  // The public origin matters for OIDC callback URLs and hardening; require
  // it whenever OIDC is on.
  if (config.oidcEnabled && !config.appOrigin) {
    throw new ConfigError("APP_ORIGIN is required when OIDC is enabled (the provider-registered callback derives from it).");
  }
  return config;
}
