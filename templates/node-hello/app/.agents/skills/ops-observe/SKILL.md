---
name: ops-observe
description: Observe prod "hello" via the homelab LGTM stack (RED signals). Use when checking prod health, dashboards, or alerts. Read-only — never mutates app data.
---

# Hello Observe Skill

How to observe prod `hello` via the homelab LGTM stack. Read-only: never
mutates app data.

## Access (no `docker exec`)

Query LGTM over HTTP from the host (Grafana on `http://localhost:3001`).
Never `docker exec` into `lgtm` (or into `hello`) for observability — the
backends are reachable without it.

## The RED lens

- **R**ate — requests per second per route.
- **E**rrors — 5xx ratio; a sustained rise is a prod-red signal.
- **D**uration — latency percentiles; watch the tail, not the mean.

Every signal carries `service.name="hello"` and
`deployment.environment="production"`. A signal gap with steady 200s is an
exporter break, not zero users — check the exporter before celebrating.

## Cadence and thresholds

- Thresholds (what counts as watch vs urgent, how many consecutive
  failures make an alert) are app decisions — record them here when the
  app lands on the LGTM stack; the reference apps alert after 3
  consecutive health failures and grant a version-stuck grace window
  after a merge (see `ops-incident`).
- The zero-dependency template ships structured JSON logs only; OTLP
  export is an instantiation decision. Until it lands, the observability
  surface is health checks (`/api/healthz`, see `ops-incident`) and the
  JSON logs on stdout.
