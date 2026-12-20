---
name: dev-env
description: >-
  Run hello in dev mode with secrets delivered in memory by the
  with-hello-dev launcher (AppRole login, fetch, immediate token revoke).
  Use when a worktree needs to run the dev server or tests — no .env.dev is
  needed or wanted.
---

# Hello Dev Env Skill

Secrets for dev live in OpenBao and are injected into process memory at
launch time. There is **no `.env.dev`** in worktrees — the app reads
`process.env` directly and the boot loader passes through without a
bootstrap pair, so launcher-injected env flows through untouched.

## Where the secrets are

Read by the `hello-dev` AppRole, fetched per launch:

```
secret/hello/dev/app                  { app_origin, session_secret }
secret/hello/dev/pocketid/client_u2m  { issuer, client_id, client_secret }
```

- Dev with `OIDC_MODE=auto` runs unauthenticated; the OIDC sub-secret only
  matters once the app is switched to `required` (or a dev client is
  provisioned deliberately).
- The backup hook token (`secret/hello/dev/backup`, field `hook_secret`)
  is fetched only by the command exercising the snapshot endpoint — it is
  not part of the base dev env.

## How to run

```bash
with-hello-dev npm start
# or any other command:
with-hello-dev node --test
```

The launcher (`~/.local/bin/with-hello-dev`):

1. logs in with the `hello-dev` AppRole (credentials live outside every
   repo at `~/.config/openbao/hello-dev/`),
2. fetches the values above,
3. **revokes the token immediately** — values are already in RAM, so the
   process never holds a live OpenBao token,
4. `exec`s the command with the secrets as environment.

## Rules

- Never create `.env*` files in worktrees; never `cat` secrets into
  terminals, logs, or commits.
- Rotation in OpenBao? The next `with-hello-dev` launch picks it up — no
  files to update anywhere.
- The launcher needs the local OpenBao server reachable on
  `127.0.0.1:8200`. If login fails with a 403 and re-running doesn't help,
  the AppRole SecretID may have been rotated — report; don't improvise.
- Ad-hoc secret reads outside the launcher (debugging) belong in an admin
  shell with an explicit short-lived token — the `hello-dev` identity is
  not for interactive poking.
