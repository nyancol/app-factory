#!/usr/bin/env node
// Prod boot loader: fetch the app's secrets from OpenBao with the AppRole,
// then exec the app with the values in process memory only.
//
// Same trust model as the dev launcher the bao-operator kit provisions
// (with-<app>-dev): AppRole login, fetch KV sub-secrets, revoke the token
// immediately, exec. The token never outlives the fetch and secret values
// are never logged (names, paths and counts only).
//
// Activation: the vault path runs only when the full bootstrap pair is
// present (BAO_ROLE_ID + BAO_SECRET_ID — in prod those are the ONLY secret
// values the Arcane-managed env holds). Without the pair it execs the
// wrapped command untouched — that is the dev path, where values come from
// the local environment. With half a pair it fails closed.
//
// Vault layout this loader expects (per-env KV prefixes, one sub-secret per
// source system — the standard app-factory/bao-operator layout):
//   secret/<app>/<env>/app                  { app_origin, session_secret }
//   secret/<app>/<env>/pocketid/client_u2m  { issuer, client_id, client_secret }
//   secret/<app>/<env>/backup               { hook_secret }
//
// Env inputs:
//   BAO_ADDR            OpenBao base URL (default http://openbao:8200 — the
//                       container name on the shared openbao_default network)
//   BAO_ROLE_ID / BAO_SECRET_ID  the bootstrap pair (see above)
//   VAULT_KV_MOUNT      KV mount (default secret)
//   VAULT_PREFIX        key prefix under the mount (default hello/prod)
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";

export const DEFAULT_BAO_ADDR = "http://openbao:8200";
export const DEFAULT_KV_MOUNT = "secret";
export const DEFAULT_PREFIX = "hello/prod";

// [kv sub-path, vault field, target env var]
export const SECRET_MAP = [
  ["app", "app_origin", "APP_ORIGIN"],
  ["app", "session_secret", "SESSION_SECRET"],
  ["pocketid/client_u2m", "issuer", "OIDC_ISSUER"],
  ["pocketid/client_u2m", "client_id", "OIDC_CLIENT_ID"],
  ["pocketid/client_u2m", "client_secret", "OIDC_CLIENT_SECRET"],
  ["backup", "hook_secret", "SNAPSHOT_HOOK_TOKEN"],
];

// Missing/empty values for these abort the boot (fail closed). OIDC
// credentials are enforced by the app's own config check whenever OIDC_MODE
// requires them (lib/config.mjs); the backup token fails closed at the
// endpoint itself (404 when unset), not at boot — the santa precedent.
export const REQUIRED_ENVS = ["APP_ORIGIN", "SESSION_SECRET"];

export class VaultError extends Error {}

/** True when a full bootstrap pair is present; throws when only half is. */
export function bootstrapState(env) {
  const roleId = (env.BAO_ROLE_ID ?? "").trim();
  const secretId = (env.BAO_SECRET_ID ?? "").trim();
  if (roleId && secretId) return { enabled: true, roleId, secretId };
  if (roleId || secretId) {
    throw new VaultError(
      "Invalid config: BAO_ROLE_ID and BAO_SECRET_ID must be set together (or neither, for the env-file path).",
    );
  }
  return { enabled: false };
}

function logLine(level, msg, fields = {}) {
  process.stdout.write(
    `${JSON.stringify({ ts: new Date().toISOString(), level, msg, ...fields })}\n`,
  );
}

async function requestJson(addr, path, { method = "GET", token, body } = {}, fetchImpl = fetch) {
  let res;
  try {
    res = await fetchImpl(`${addr.replace(/\/+$/, "")}${path}`, {
      method,
      headers: {
        ...(token ? { "X-Vault-Token": token } : {}),
        ...(body ? { "Content-Type": "application/json" } : {}),
      },
      ...(body ? { body: JSON.stringify(body) } : {}),
    });
  } catch (err) {
    throw new VaultError(`Cannot reach OpenBao at ${addr}${path}: ${err.message}`);
  }
  if (!res.ok) {
    throw new VaultError(`OpenBao ${method} ${path} failed with status ${res.status}.`);
  }
  return res.json();
}

/** AppRole login → client token. */
export async function approleLogin(addr, roleId, secretId, fetchImpl = fetch) {
  const data = await requestJson(
    addr,
    "/v1/auth/approle/login",
    { method: "POST", body: { role_id: roleId, secret_id: secretId } },
    fetchImpl,
  );
  const token = data?.auth?.client_token;
  if (!token) throw new VaultError("OpenBao AppRole login returned no client token.");
  return token;
}

/** Read one KV v2 sub-path → its data map (values coerced to string). */
export async function fetchKvSub(addr, token, mount, prefix, sub, fetchImpl = fetch) {
  const data = await requestJson(addr, `/v1/${mount}/data/${prefix}/${sub}`, { token }, fetchImpl);
  const fields = data?.data?.data;
  if (!fields || typeof fields !== "object") {
    throw new VaultError(`OpenBao has no data at ${mount}/${prefix}/${sub}.`);
  }
  return fields;
}

/** Best-effort self-revoke (values are already in RAM when this runs). */
export async function revokeSelf(addr, token, fetchImpl = fetch) {
  try {
    await requestJson(addr, "/v1/auth/token/revoke-self", { method: "POST", token }, fetchImpl);
  } catch (err) {
    logLine("warn", "OpenBao token revoke failed (ignoring)", { detail: err.message });
  }
}

/**
 * Fetch every mapped secret and return the env overlay (ENV name → value).
 * Throws VaultError when any required value is missing. Never includes
 * secret values in messages — names/paths only.
 */
export async function loadVaultEnv(env, fetchImpl = fetch) {
  const addr = (env.BAO_ADDR ?? "").trim() || DEFAULT_BAO_ADDR;
  const mount = (env.VAULT_KV_MOUNT ?? "").trim() || DEFAULT_KV_MOUNT;
  const prefix = (env.VAULT_PREFIX ?? "").trim() || DEFAULT_PREFIX;
  const { roleId, secretId } = bootstrapState(env);
  if (!roleId || !secretId) {
    throw new VaultError("BAO_ROLE_ID/BAO_SECRET_ID are required for the vault path.");
  }
  const token = await approleLogin(addr, roleId, secretId, fetchImpl);
  try {
    const overlay = {};
    const cache = new Map();
    for (const [sub, field, target] of SECRET_MAP) {
      if (!cache.has(sub)) {
        cache.set(sub, await fetchKvSub(addr, token, mount, prefix, sub, fetchImpl));
      }
      const raw = cache.get(sub)[field];
      const value = raw === undefined || raw === null ? "" : String(raw);
      if (value.trim() !== "") overlay[target] = value;
    }
    const missing = REQUIRED_ENVS.filter((name) => (overlay[name] ?? "").trim() === "");
    if (missing.length > 0) {
      throw new VaultError(
        `OpenBao did not provide required values for the app (${mount}/${prefix}): ${missing.join(", ")}.`,
      );
    }
    logLine("info", "OpenBao secrets loaded", {
      mount,
      prefix,
      values: Object.keys(overlay).length,
      subs: [...cache.keys()],
    });
    return overlay;
  } finally {
    await revokeSelf(addr, token, fetchImpl);
  }
}

/** Exec the wrapped command. Forwards signals, propagates the exit code. */
export function execCommand(command, args, env) {
  const child = spawn(command, args, { stdio: "inherit", env });
  for (const signal of ["SIGTERM", "SIGINT"]) {
    process.on(signal, () => child.kill(signal));
  }
  child.on("error", (err) => {
    logLine("error", "Failed to start the wrapped command", { command, detail: err.message });
    process.exit(1);
  });
  child.on("exit", (code, sig) => {
    if (sig) process.kill(process.pid, sig);
    else process.exit(code ?? 1);
  });
}

export async function run(argv, env) {
  const [command, ...args] = argv;
  if (!command) {
    logLine("error", "Usage: prod-entrypoint.mjs <command> [args...]");
    process.exit(1);
  }
  const bootstrap = bootstrapState(env);
  if (!bootstrap.enabled) {
    logLine("info", "No OpenBao bootstrap credentials — passing through to the wrapped command");
    execCommand(command, args, env);
    return;
  }
  const overlay = await loadVaultEnv(env);
  const childEnv = { ...env, ...overlay };
  // Bootstrap single-use credentials: the token is revoked, the SecretID
  // must not linger in the app's environment (docker inspect surface).
  delete childEnv.BAO_SECRET_ID;
  delete childEnv.BAO_TOKEN;
  execCommand(command, args, childEnv);
}

const isMain = process.argv[1] === fileURLToPath(import.meta.url);
if (isMain) {
  try {
    await run(process.argv.slice(2), process.env);
  } catch (err) {
    logLine("error", err instanceof Error ? err.message : String(err), {
      stage: err instanceof VaultError ? "openbao" : "entrypoint",
    });
    process.exit(1);
  }
}
