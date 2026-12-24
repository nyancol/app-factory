---
name: ops
description: Router/index for operating the production "hello" app ("Hello"). Use to find the right ops skill for observability, preprod deploys, prod incidents, data ops, runner health, or releases — then load only that one.
---

# Hello Ops Skill (router)

Operate the production `hello` app ("Hello").
This skill is an index — the runbooks live in dedicated skills.
Load the one you need; do not load all seven.

## Family conventions (every ops-* skill inherits these)

- **Ownership:** the agent verifies and prepares — it never applies. Deploys
  are Arcane's (gitops sync of the `production` branch + redeploy); the
  `production` branch is advanced only by the tag-driven release workflow,
  and merging to `main` does not deploy prod. Merging PRs, claiming the
  preprod slot and pushing `v*` tags are human actions. The two
  prod-mutating exceptions (incident rollback, zerobyte restore) run ONLY on
  explicit owner order.
- **Secrets:** values live in OpenBao and never in a repository, compose
  file, log or terminal output. The KV records per env (`dev`/`prod`,
  preprod when the tier exists) are:
  - `secret/hello/<env>/app` — fields `app_origin`, `session_secret`
  - `secret/hello/<env>/pocketid/client_u2m` — fields `issuer`, `client_id`,
    `client_secret` (staged by the Pocket-ID client step)
  - `secret/hello/<env>/backup` — field `hook_secret` (the snapshot
    webhook bearer token, one fresh value per env)
  - Identities: `hello-dev` (dev launcher) and `hello-prod` (prod boot
    loader; its bootstrap pair in the Arcane-managed prod env is the only
    credential at rest there). SecretID TTL is 30 days — a rotated SecretID
    shows up as 403 on login: report, don't improvise.
- **Check convention:** every check script exits `0` = green, `1` =
  red/attention, `2` = indeterminate (tooling missing, auth failed).

## Sources of truth

`compose.yaml` (ports, volumes, networks), the per-env env (the
Arcane-managed prod env holds only the OpenBao bootstrap pair plus
structural overrides), `.github/` (workflows, dependabot when adopted) and
the `Dockerfile`. The zerobyte schedule lives in zerobyte itself;
thresholds live in this family's leaf skills.

| Need | Skill |
|---|---|
| Observability (RED signals via the LGTM stack; read-only) | `.agents/skills/ops-observe/SKILL.md` |
| Preprod preview deploy (single slot) + green verification | `.agents/skills/ops-preview/SKILL.md` |
| Prod watch + git-revert rollback | `.agents/skills/ops-incident/SKILL.md` |
| SQLite backup & restore (snapshot endpoint + zerobyte) | `.agents/skills/ops-data/SKILL.md` |
| Runner health watch (self-hosted `github-runner`) | `.agents/skills/ops-runner/SKILL.md` |
| Patching inspection + version cut (release PR + tag) | `.agents/skills/ops-ship/SKILL.md` |
| Dev run with in-memory AppRole secrets | `.agents/skills/dev-env/SKILL.md` |

## What not to do

Never merge a PR, never claim the preprod slot, never push a `v*` tag,
never restart or `docker exec` into prod for reads, and never mutate app
data outside the two explicit-order exceptions above. Without an explicit
owner order: assess, prepare the exact commands, do not execute.
