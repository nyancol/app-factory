// Pocket-ID OIDC middleware skeleton — the App Factory standard for user
// login (u2m: a browser user authenticates against Pocket-ID and the app
// gets a verified identity). Zero npm dependencies: node:crypto + fetch.
//
// SKELETON, on purpose. It wires the standard authorization-code flow with
// discovery, state (double-submit cookie) and RS256 id_token verification,
// so a new app starts from something real and optional:
//
//   - OIDC_MODE=auto      on in production (needs the credential trio),
//                         unauthenticated locally — the dev default.
//   - OIDC_MODE=required  always on; a missing credential aborts the boot
//                         (fail closed, see lib/config.mjs).
//   - OIDC_MODE=off       the explicit dev-only unauthenticated mode; the
//                         boot logs it loudly.
//
// Credentials come from OpenBao at boot in production
// (secret/<app>/<env>/pocketid/client_u2m — see docker/prod-entrypoint.mjs
// and the onboarding checklist). Nothing here reads or stores secret values
// in files or logs.
//
// Deliberately left out (the instantiating app's responsibility, driven by
// its real requirements): token refresh and back-channel logout, PKCE,
// authorization-policy/role mapping, rate limiting, persistent sessions.
// Verify the whole flow against the live provider before trusting it.
import { createHmac, createVerify, randomBytes, timingSafeEqual } from "node:crypto";

const SESSION_COOKIE = "hello_session";
const STATE_COOKIE = "hello_oidc_state";
const SESSION_TTL_SECONDS = 8 * 60 * 60;
const STATE_TTL_SECONDS = 10 * 60;
const DISCOVERY_CACHE_TTL_MS = 15 * 60 * 1000;
const JWKS_CACHE_TTL_MS = 15 * 60 * 1000;
const CLOCK_SKEW_SECONDS = 60;

export class OidcError extends Error {
  constructor(message, { status = 502 } = {}) {
    super(message);
    this.status = status;
  }
}

export function createOidc(config, log, fetchImpl = fetch) {
  if (!config.oidcEnabled) return null;

  let discovery = null;
  let jwks = null;

  async function fetchDiscovery() {
    if (discovery && Date.now() - discovery.issuedAt < DISCOVERY_CACHE_TTL_MS) {
      return discovery.document;
    }
    const url = `${config.oidcIssuer}/.well-known/openid-configuration`;
    const res = await fetchImpl(url, { signal: AbortSignal.timeout(10_000) });
    if (!res.ok) throw new OidcError(`OIDC discovery failed with status ${res.status}`);
    const document = await res.json();
    if (document.issuer !== config.oidcIssuer) {
      throw new OidcError(
        `OIDC discovery issuer mismatch: configured ${config.oidcIssuer}, provider says ${document.issuer}`,
      );
    }
    discovery = { issuedAt: Date.now(), document };
    return document;
  }

  async function fetchJwks() {
    if (jwks && Date.now() - jwks.issuedAt < JWKS_CACHE_TTL_MS) return jwks.keys;
    const conf = await fetchDiscovery();
    const res = await fetchImpl(conf.jwks_uri, { signal: AbortSignal.timeout(10_000) });
    if (!res.ok) throw new OidcError(`OIDC JWKS fetch failed with status ${res.status}`);
    jwks = { issuedAt: Date.now(), keys: await res.json() };
    return jwks.keys;
  }

  // ---- sessions (signed cookie: payload.signature, HMAC with SESSION_SECRET)

  function sign(payload) {
    const body = Buffer.from(JSON.stringify(payload)).toString("base64url");
    const mac = createHmac("sha256", config.sessionSecret).update(body).digest("base64url");
    return `${body}.${mac}`;
  }

  function verifySession(token) {
    if (!token || !token.includes(".")) return null;
    const [body, mac] = token.split(".");
    const expected = createHmac("sha256", config.sessionSecret).update(body).digest("base64url");
    const a = Buffer.from(mac);
    const b = Buffer.from(expected);
    if (a.length !== b.length || !timingSafeEqual(a, b)) return null;
    try {
      const payload = JSON.parse(Buffer.from(body, "base64url").toString("utf8"));
      if (typeof payload.exp !== "number" || payload.exp <= Date.now() / 1000) return null;
      return payload;
    } catch {
      return null;
    }
  }

  // ---- id_token verification (RS256 via the provider JWKS)

  async function verifyIdToken(idToken) {
    const parts = idToken.split(".");
    if (parts.length !== 3) throw new OidcError("id_token is not a JWT");
    const [headerB64, payloadB64, signatureB64] = parts;
    const header = JSON.parse(Buffer.from(headerB64, "base64url").toString("utf8"));
    if (header.alg !== "RS256") {
      throw new OidcError(`id_token alg ${header.alg} is not accepted (RS256 only)`);
    }
    const keys = await fetchJwks();
    const jwk = keys.find((key) => key.kid === header.kid && key.kty === "RSA" && (key.use ?? "sig") === "sig");
    if (!jwk) throw new OidcError("no matching JWKS key for the id_token");

    const signature = Buffer.from(signatureB64, "base64url");
    const verified = createVerify("RSA-SHA256")
      .update(`${headerB64}.${payloadB64}`)
      .verify({ key: jwkToPem(jwk), padding: 1 /* RSA_PKCS1_PADDING */ }, signature);
    if (!verified) throw new OidcError("id_token signature verification failed");

    const claims = JSON.parse(Buffer.from(payloadB64, "base64url").toString("utf8"));
    const now = Date.now() / 1000;
    if (claims.iss !== config.oidcIssuer) throw new OidcError("id_token iss mismatch");
    const audiences = Array.isArray(claims.aud) ? claims.aud : [claims.aud];
    if (!audiences.includes(config.oidcClientId)) throw new OidcError("id_token aud mismatch");
    if (typeof claims.exp !== "number" || claims.exp + CLOCK_SKEW_SECONDS <= now) {
      throw new OidcError("id_token expired");
    }
    if (typeof claims.iat === "number" && claims.iat - CLOCK_SKEW_SECONDS > now) {
      throw new OidcError("id_token issued in the future");
    }
    return claims;
  }

  // ---- http helpers

  function cookies(req) {
    const jar = new Map();
    for (const part of (req.headers.cookie ?? "").split(";")) {
      const index = part.indexOf("=");
      if (index > 0) jar.set(part.slice(0, index).trim(), part.slice(index + 1).trim());
    }
    return jar;
  }

  function serializeCookie(name, value, { maxAge, clear = false }) {
    const attrs = [`${name}=${value}`, "Path=/", "HttpOnly", "SameSite=Lax"];
    if (config.cookieSecure) attrs.push("Secure");
    attrs.push(`Max-Age=${clear ? 0 : maxAge}`);
    return attrs.join("; ");
  }

  function redirect(res, location, extraHeaders = []) {
    const headers = { Location: location };
    for (const [name, value] of extraHeaders) headers[name] = value;
    res.writeHead(302, headers);
    res.end();
  }

  // ---- request surface (called from server.mjs)

  function isPublicPath(path) {
    return path === "/" || path === "/api/healthz" || path.startsWith("/api/auth/");
  }

  /** Returns the session payload for an authenticated request, else null. */
  function authenticate(req) {
    return verifySession(cookies(req).get(SESSION_COOKIE));
  }

  /** Guard for non-public paths. Returns true when the request may proceed. */
  function guard(req, res, path) {
    const session = authenticate(req);
    if (session) {
      req.user = session;
      return true;
    }
    if (path.startsWith("/api/")) {
      json(res, 401, { error: "unauthorized" });
    } else {
      redirect(res, "/api/auth/login");
    }
    return false;
  }

  async function handleLogin(req, res) {
    const conf = await fetchDiscovery();
    const state = randomBytes(16).toString("base64url");
    const params = new URLSearchParams({
      response_type: "code",
      client_id: config.oidcClientId,
      redirect_uri: config.oidcRedirectUri || `${config.appOrigin}/api/auth/callback`,
      scope: "openid profile email",
      state,
    });
    log.info("oidc_login_redirect", { issuer: config.oidcIssuer });
    redirect(res, `${conf.authorization_endpoint}?${params}`, [
      ["Set-Cookie", serializeCookie(STATE_COOKIE, state, { maxAge: STATE_TTL_SECONDS })],
    ]);
  }

  async function handleCallback(req, res, url) {
    const error = url.searchParams.get("error");
    if (error) {
      // provider-side rejection (e.g. insecure callback URL) — surface it
      // without tokens, then stop
      log.warn("oidc_callback_error", { error, description: url.searchParams.get("error_description") });
      throw new OidcError(`OIDC provider rejected the login: ${error}`, { status: 401 });
    }
    const code = url.searchParams.get("code");
    const state = url.searchParams.get("state") ?? "";
    const expectedState = cookies(req).get(STATE_COOKIE) ?? "";
    const a = Buffer.from(state);
    const b = Buffer.from(expectedState);
    if (!code || a.length !== b.length || !timingSafeEqual(a, b)) {
      throw new OidcError("OIDC callback state mismatch", { status: 401 });
    }

    const conf = await fetchDiscovery();
    const form = new URLSearchParams({
      grant_type: "authorization_code",
      code,
      redirect_uri: config.oidcRedirectUri || `${config.appOrigin}/api/auth/callback`,
    });
    const basic = Buffer.from(`${config.oidcClientId}:${config.oidcClientSecret}`).toString("base64");
    const tokenRes = await fetchImpl(conf.token_endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded", Authorization: `Basic ${basic}` },
      body: form,
      signal: AbortSignal.timeout(10_000),
    });
    if (!tokenRes.ok) {
      throw new OidcError(`OIDC token endpoint failed with status ${tokenRes.status}`);
    }
    const tokens = await tokenRes.json();
    if (!tokens.id_token) throw new OidcError("OIDC token response carried no id_token");

    const claims = await verifyIdToken(tokens.id_token);
    const session = {
      sub: claims.sub,
      name: claims.name ?? claims.preferred_username ?? claims.email ?? claims.sub,
      email: claims.email,
      iat: Math.floor(Date.now() / 1000),
      exp: Math.floor(Date.now() / 1000) + SESSION_TTL_SECONDS,
    };
    log.info("oidc_login_success", { sub: claims.sub });
    redirect(res, "/", [
      ["Set-Cookie", serializeCookie(SESSION_COOKIE, sign(session), { maxAge: SESSION_TTL_SECONDS })],
      ["Set-Cookie", serializeCookie(STATE_COOKIE, "", { clear: true })],
    ]);
  }

  function handleLogout(req, res) {
    log.info("oidc_logout", {});
    redirect(res, "/", [["Set-Cookie", serializeCookie(SESSION_COOKIE, "", { clear: true })]]);
  }

  return {
    isPublicPath,
    guard,
    authenticate,
    routes: {
      "/api/auth/login": handleLogin,
      "/api/auth/callback": handleCallback,
      "/api/auth/logout": handleLogout,
    },
  };
}

function json(res, status, body) {
  const payload = JSON.stringify(body);
  res.writeHead(status, { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(payload) });
  res.end(payload);
}

// Minimal JWK → PEM (RS256 public keys only — modulus + exponent).
import { createPublicKey } from "node:crypto";
function jwkToPem(jwk) {
  return createPublicKey({ key: jwk, format: "jwk" }).export({ type: "spki", format: "pem" });
}
