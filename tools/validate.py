#!/usr/bin/env python3
"""app-factory manifest validator.

Validates application manifests (see docs/manifest.md) against
schemas/app-manifest.schema.json plus app-factory semantic rules:

  1. JSON Schema conformance (a self-contained interpreter of the schema
     subset this repository uses -- no external validator dependency).
  2. No embedded canonical content: OpenBao policy/role bodies, application
     compose bodies, .env lines and PEM blocks must never appear inside a
     manifest. Canonical content is *referenced* (repository + path), not
     copied.
  3. No secret-like values: manifests carry references, paths and field-NAME
     inventories only. obvious credential formats and key=value assignments
     are rejected; non-secret path/field-name references stay allowed.
  4. Owner references are syntactically checked per kind.
  5. "gap" status entries must explain themselves with a note.
  6. Cross-field consistency: KV prefix vs application slug/environment,
     OIDC callback vs origin, Pocket-ID client KV source vs the per-consumer
     path convention, AppRole/policy naming.
   7. Backup evidence rules: a recorded cron must be a five-field cron
      expression; every 'current' backup claim (schedule, retention,
      restore, coverage) must carry the fact that makes it verifiable AND
      its evidence references; a rehearsed restore flag requires recorded
      rehearsal evidence.
   8. Exposure rules: public hostnames must end with .patates.club, be
      unique within the manifest and across ALL app manifests in the
      repository, and their targets must be http://caddy:<port> (the
      ReverseProxy Caddy listener, port 1-65535); a 'current' route must
      carry evidence references that each record their verification date
      and cite a source -- a repository record (repository + path) or a
      live read (kind + label, the verification.sources vocabulary).

Environment model: dev / preprod / prod only. preprod is the single test
tier; the existing name is canonical and must not be renamed to "test"
(an unknown environment key is rejected by the schema).

Usage:
    python3 tools/validate.py apps/santa/app.json
    python3 tools/validate.py apps/            # every *.json under apps/

Exit codes: 0 = all valid, 1 = validation errors, 2 = usage/IO error.

Python 3.9+ standard library only. No network, no third-party packages:
repeatable from any clean checkout of this repository.
"""

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SCHEMA = REPO_ROOT / "schemas" / "app-manifest.schema.json"

CANONICAL_ENVIRONMENTS = ("dev", "preprod", "prod")


class ValidationError(Exception):
    """A manifest cannot even be parsed as JSON."""


# --------------------------------------------------------------------------
# JSON Schema subset interpreter
# --------------------------------------------------------------------------

_TYPE_NAMES = {
    str: "string",
    bool: "boolean",
    int: "integer",
    float: "number",
    list: "array",
    dict: "object",
    type(None): "null",
}


def _type_name(value):
    for pytype, name in _TYPE_NAMES.items():
        if pytype is bool and isinstance(value, bool):
            return name
        if pytype is int and isinstance(value, bool):
            continue
        if isinstance(value, pytype):
            return name
    return "unknown"


def _type_ok(value, expected):
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "null":
        return value is None
    return False


def _resolve_ref(ref, root):
    if not ref.startswith("#/"):
        raise ValidationError(f"unsupported non-local $ref: {ref}")
    target = root
    for part in ref[2:].split("/"):
        try:
            target = target[part]
        except (KeyError, TypeError):
            raise ValidationError(f"broken $ref: {ref}")
    return target


def schema_validate(instance, schema, root, pointer, errors):
    """Validate `instance` against the schema subset used by this repository."""
    if "$ref" in schema:
        try:
            target = _resolve_ref(schema["$ref"], root)
        except ValidationError as err:
            errors.append((pointer, str(err)))
            return
        schema_validate(instance, target, root, pointer, errors)
        return

    expected = schema.get("type")
    if expected and not _type_ok(instance, expected):
        errors.append((pointer, f"expected {expected}, got {_type_name(instance)}"))
        return

    if "const" in schema and instance != schema["const"]:
        errors.append((pointer, f"must be exactly {json.dumps(schema['const'])}"))

    if "enum" in schema and instance not in schema["enum"]:
        errors.append((pointer, f"must be one of {schema['enum']} (got {json.dumps(instance)})"))

    if isinstance(instance, str):
        pattern = schema.get("pattern")
        if pattern and re.search(pattern, instance) is None:
            errors.append((pointer, f"does not match pattern {pattern}"))
        min_len = schema.get("minLength")
        if min_len is not None and len(instance) < min_len:
            errors.append((pointer, f"shorter than minLength {min_len}"))
        max_len = schema.get("maxLength")
        if max_len is not None and len(instance) > max_len:
            errors.append((pointer, f"longer than maxLength {max_len}"))

    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        minimum = schema.get("minimum")
        if minimum is not None and instance < minimum:
            errors.append((pointer, f"smaller than minimum {minimum}"))
        maximum = schema.get("maximum")
        if maximum is not None and instance > maximum:
            errors.append((pointer, f"larger than maximum {maximum}"))

    if isinstance(instance, dict):
        for key in schema.get("required", []):
            if key not in instance:
                errors.append((pointer, f"missing required property {key!r}"))
        if "minProperties" in schema and len(instance) < schema["minProperties"]:
            errors.append((pointer, f"fewer than {schema['minProperties']} properties"))
        if "maxProperties" in schema and len(instance) > schema["maxProperties"]:
            errors.append((pointer, f"more than {schema['maxProperties']} properties"))
        properties = schema.get("properties", {})
        additional = schema.get("additionalProperties", True)
        for key, value in instance.items():
            child = f"{pointer}/{key}"
            if key in properties:
                schema_validate(value, properties[key], root, child, errors)
            elif additional is False:
                errors.append((pointer, f"unknown property {key!r}"))
            elif isinstance(additional, dict):
                schema_validate(value, additional, root, child, errors)

    if isinstance(instance, list):
        min_items = schema.get("minItems")
        if min_items is not None and len(instance) < min_items:
            errors.append((pointer, f"fewer than {min_items} items"))
        max_items = schema.get("maxItems")
        if max_items is not None and len(instance) > max_items:
            errors.append((pointer, f"more than {max_items} items"))
        if schema.get("uniqueItems"):
            seen = [json.dumps(item, sort_keys=True) for item in instance]
            if len(set(seen)) != len(seen):
                errors.append((pointer, "items are not unique"))
        items = schema.get("items")
        if isinstance(items, dict):
            for index, item in enumerate(instance):
                schema_validate(item, items, root, f"{pointer}/{index}", errors)


# --------------------------------------------------------------------------
# Semantic rules
# --------------------------------------------------------------------------

# Markers of canonical configuration content. If any of these appear inside a
# manifest string, the manifest is embedding content that belongs to another
# repository. Field names, paths and notes stay allowed; config bodies do not.
EMBEDDED_MARKERS = (
    ("OpenBao policy HCL", re.compile(r'path\s+"secret/')),
    ("OpenBao policy HCL", re.compile(r"\bcapabilities\s*=")),
    ("OpenBao role JSON", re.compile(r'"?token_policies"?\s*[:=]')),
    ("OpenBao JWT role JSON", re.compile(r'"?bound_audiences"?\s*[:=]')),
    ("OpenBao JWT role JSON", re.compile(r'"?bound_claims"?\s*[:=]')),
    ("OpenBao role config", re.compile(r"\brole_type\s*[=:]")),
    ("application compose", re.compile(r"^\s*services\s*:", re.MULTILINE)),
    ("application compose", re.compile(r"^\s*container_name\s*:", re.MULTILINE)),
    ("application compose", re.compile(r"^\s*image\s*:", re.MULTILINE)),
    ("application compose", re.compile(r"^\s*volumes\s*:\s*$", re.MULTILINE)),
    (".env file", re.compile(r"^[A-Z][A-Z0-9_]{1,63}=\S", re.MULTILINE)),
    ("PEM key material", re.compile(r"^-----BEGIN", re.MULTILINE)),
)

# Secret-like values. Field names ("client_secret") and paths
# ("secret/santa/prod/app") stay allowed; values that look like credentials
# do not. Test fixtures use obvious dummy values only.
SECRET_PATTERNS = (
    ("Resend-style API key", re.compile(r"\bre_[A-Za-z0-9_-]{20,}\b")),
    ("sk-prefixed API key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36}\b")),
    ("GitHub fine-grained token", re.compile(r"github_pat_[A-Za-z0-9_]{20,}")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Slack token", re.compile(r"\bxox[bpars]-[A-Za-z0-9-]{10,}\b")),
    ("private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.")),
    ("long hex token", re.compile(r"\b[a-fA-F0-9]{64}\b")),
    (
        "credential assignment",
        re.compile(
            r"(?i)\b(?:[a-z0-9]+_)*(?:client_secret|api_key|secret_id|secret|password|passwd|private_key|token)"
            r"\s*[=:]\s*\"?[A-Za-z0-9/+_.=-]{16,}"
        ),
    ),
)


def iter_strings(value, pointer="$"):
    """Yield (json-pointer, string) for every string in a document."""
    if isinstance(value, str):
        yield pointer, value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from iter_strings(item, f"{pointer}/{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from iter_strings(item, f"{pointer}/{index}")


def iter_nodes(value, pointer="$"):
    """Yield (json-pointer, node) for every object node in a document."""
    if isinstance(value, dict):
        yield pointer, value
        for key, item in value.items():
            yield from iter_nodes(item, f"{pointer}/{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from iter_nodes(item, f"{pointer}/{index}")


OWNER_PATTERNS = {
    "github": re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?(?:/[A-Za-z0-9][A-Za-z0-9-]{0,99})?$"),
    "team": re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,126}$"),
    "email": re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$"),
}

# One cron field: '*', '*/n', a number, 'a-b', 'a-b/n' or comma lists of those.
# Shape only (not value ranges) — the live scheduler rejects out-of-range values.
_CRON_FIELD_SRC = (
    r"(?:\*(?:/\d+)?|\d+(?:-\d+)?(?:/\d+)?)"
    r"(?:,(?:\*(?:/\d+)?|\d+(?:-\d+)?(?:/\d+)?))*"
)
_CRON_FULL = re.compile(_CRON_FIELD_SRC + r"$")

# Public exposure (operations.exposure): routes publish a tier under the
# patates.club zone through the locally-managed cloudflared tunnel; the
# tunnel ingress targets the ReverseProxy Caddy listener on its stack port.
EXPOSURE_ZONE = ".patates.club"
_EXPOSURE_TARGET = re.compile(r"^http://caddy:(?P<port>[0-9]{1,5})$")
_ISO_DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")


_DEFAULT_PORTS = {"http": 80, "https": 443}


def _url_components(url):
    """(scheme, hostname, effective port, path) for an http(s) URL, or None."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme not in _DEFAULT_PORTS or not parts.hostname:
        return None
    port = parts.port if parts.port is not None else _DEFAULT_PORTS[parts.scheme]
    path = parts.path or "/"
    return parts.scheme, parts.hostname.lower(), port, path


def _callback_within_origin(callback, origin):
    """Scheme, hostname and effective port must match exactly, then the
    callback path must live inside the origin's path. Parsing (not string
    prefix) so lookalike hosts like https://example.com.evil.test fail."""
    callback_parts = _url_components(callback)
    origin_parts = _url_components(origin)
    if callback_parts is None or origin_parts is None:
        return False
    cb_scheme, cb_host, cb_port, cb_path = callback_parts
    or_scheme, or_host, or_port, or_path = origin_parts
    if (cb_scheme, cb_host, cb_port) != (or_scheme, or_host, or_port):
        return False
    origin_path = or_path.rstrip("/")
    if not origin_path:
        return True
    return cb_path == origin_path or cb_path.startswith(origin_path + "/")


def semantic_checks(manifest, errors):
    """App-factory rules the JSON Schema subset cannot express on its own."""

    # 1. no embedded canonical content / no secret-like values, anywhere.
    for pointer, text in iter_strings(manifest):
        for label, marker in EMBEDDED_MARKERS:
            if marker.search(text):
                errors.append(
                    (pointer, f"embedded {label} content (canonical files are referenced, not embedded)")
                )
        for label, pattern in SECRET_PATTERNS:
            if pattern.search(text):
                errors.append((pointer, f"secret-like value detected ({label}); manifests carry references only"))

    application = manifest.get("application") or {}
    slug = application.get("slug")
    environments = manifest.get("environments") or {}

    # Arcane's syncInterval unit is MINUTES (verified against the live
    # OpenAPI spec). The seconds-named field is a units bug, not a typo.
    arcane = ((application.get("platform") or {}).get("arcane")) or {}
    if "sync_interval_seconds" in arcane:
        errors.append(
            ("$/application/platform/arcane/sync_interval_seconds",
             "sync_interval_seconds is not a valid field: Arcane's syncInterval is minutes — use sync_interval_minutes")
        )

    # 2. gap entries must explain themselves.
    for pointer, node in iter_nodes(manifest):
        if node.get("status") == "gap" and not node.get("note"):
            errors.append((pointer, "status 'gap' requires a 'note' explaining what is missing or unverified"))

    # 3. owner references must be well-formed for their kind.
    for index, owner in enumerate(application.get("owners", []) or []):
        kind, owner_id = owner.get("kind"), owner.get("id", "")
        pattern = OWNER_PATTERNS.get(kind)
        if pattern and pattern.fullmatch(owner_id) is None:
            errors.append(
                (f"$/application/owners/{index}", f"malformed {kind} owner reference: {owner_id!r}")
            )

    for env_key, env in environments.items():
        env_pointer = f"$/environments/{env_key}"
        if env_key not in CANONICAL_ENVIRONMENTS:
            errors.append((env_pointer, f"unknown environment {env_key!r} (canonical: dev, preprod, prod)"))
            continue
        expected_prefix = f"{slug}/{env_key}"

        # 4. OpenBao consistency.
        openbao = ((env.get("identity") or {}).get("openbao")) or {}
        role_name = openbao.get("role_name")
        if role_name and not role_name.startswith(f"{slug}-"):
            errors.append(
                (f"{env_pointer}/identity/openbao/role_name",
                 f"role {role_name!r} does not follow the <app>-<env> naming convention ({slug}-{env_key})")
            )
        policy_name = openbao.get("policy_name")
        if policy_name and not policy_name.startswith(f"{slug}-"):
            errors.append(
                (f"{env_pointer}/identity/openbao/policy_name",
                 f"policy {policy_name!r} does not follow the <app>-<env> naming convention ({slug}-{env_key})")
            )
        for claim, value in (openbao.get("bound_claims") or {}).items():
            if claim == "environment" and value != env_key:
                errors.append(
                    (f"{env_pointer}/identity/openbao/bound_claims/environment",
                     f"JWT bound claim pins environment {value!r} but this is the {env_key!r} block")
                )

        # 5. KV prefix + per-source sub-secrets under it.
        openbao_secrets = ((env.get("secrets") or {}).get("openbao")) or {}
        kv_prefix = openbao_secrets.get("kv_prefix")
        if kv_prefix and kv_prefix != expected_prefix:
            errors.append(
                (f"{env_pointer}/secrets/openbao/kv_prefix",
                 f"expected the per-app/per-env KV prefix {expected_prefix!r}, got {kv_prefix!r}")
            )

        # 6. Pocket-ID clients: one KV sub-secret per consumer under pocketid/.
        clients = (((env.get("identity_providers") or {}).get("pocketid")) or {}).get("clients") or []
        for index, client in enumerate(clients):
            kv_source = client.get("kv_source")
            consumer = client.get("consumer", "")
            expected_source = f"{expected_prefix}/pocketid/{consumer}"
            if kv_source and kv_source != expected_source:
                errors.append(
                    (f"{env_pointer}/identity_providers/pocketid/clients/{index}/kv_source",
                     f"expected the per-consumer KV path {expected_source!r}, got {kv_source!r}")
                )

        # 7. OIDC callback must be on the tier origin itself: scheme, hostname
        # and effective port compared by URL parsing (not string prefix), then
        # the callback path boundary. Rejects lookalike hosts.
        deployment = env.get("deployment") or {}
        origin = deployment.get("origin")
        callback = deployment.get("callback_url")
        if origin and callback and not _callback_within_origin(callback, origin):
            errors.append(
                (f"{env_pointer}/deployment/callback_url",
                 f"callback {callback!r} is not on the tier origin {origin!r} "
                 "(scheme, host, port and path must match)")
            )

    # 8. backup block evidence rules: a 'current' claim must carry the fact
    # that makes it verifiable, and a rehearsed flag requires the evidence
    # that backs it. Without these, a manifest could claim live coverage a
    # fresh read could not confirm.
    backup = (manifest.get("operations") or {}).get("backup") or {}
    schedule = backup.get("schedule") or {}
    cron = schedule.get("cron")
    if cron is not None:
        fields = cron.split()
        if len(fields) != 5 or any(_CRON_FULL.fullmatch(field) is None for field in fields):
            errors.append(
                ("$/operations/backup/schedule/cron",
                 f"not a five-field cron expression: {cron!r}")
            )
    if schedule.get("status") == "current":
        if not cron:
            errors.append(
                ("$/operations/backup/schedule",
                 "a 'current' backup schedule must carry the verified 'cron' expression")
            )
        if not schedule.get("name"):
            errors.append(
                ("$/operations/backup/schedule",
                 "a 'current' backup schedule must record its verified schedule name")
            )
        if not schedule.get("evidence"):
            errors.append(
                ("$/operations/backup/schedule",
                 "a 'current' backup schedule must record evidence references (the live-scheduler read)")
            )
    retention = backup.get("retention") or {}
    if retention.get("status") == "current":
        if not retention.get("policy"):
            errors.append(
                ("$/operations/backup/retention",
                 "a 'current' backup retention must record the verified policy")
            )
        if not retention.get("evidence"):
            errors.append(
                ("$/operations/backup/retention",
                 "a 'current' backup retention must record evidence references (the live-scheduler read)")
            )
    restore = backup.get("restore") or {}
    if restore.get("status") == "current" and restore.get("rehearsed") is not True:
        errors.append(
            ("$/operations/backup/restore",
             "a 'current' restore claim requires rehearsal evidence (rehearsed: true)")
        )
    if restore.get("rehearsed") is True and not restore.get("evidence"):
        errors.append(
            ("$/operations/backup/restore",
             "rehearsed: true requires rehearsal evidence references on the restore block")
        )
    for index, item in enumerate(backup.get("coverage") or []):
        if item.get("status") == "current":
            if not item.get("store") or not item.get("include"):
                errors.append(
                    (f"$/operations/backup/coverage/{index}",
                     "a 'current' backup coverage item must record its verified store and include set")
                )
            if not item.get("evidence"):
                errors.append(
                    (f"$/operations/backup/coverage/{index}",
                     "a 'current' backup coverage item must record evidence references (the fresh-snapshot read)")
                )

    # 9. exposure block rules: public hostnames stay under the patates.club
    # zone and unique within the manifest, targets are the ReverseProxy
    # Caddy listener (http://caddy:<port>), and a 'current' route carries
    # evidence references that each record their verification date. The
    # cross-manifest hostname uniqueness lives in cross_manifest_checks().
    exposure = (manifest.get("operations") or {}).get("exposure")
    if isinstance(exposure, dict):
        seen_hostnames = {}
        for tier, tier_block in exposure.items():
            tier_pointer = f"$/operations/exposure/{tier}"
            if tier not in CANONICAL_ENVIRONMENTS:
                errors.append(
                    (tier_pointer,
                     f"unknown exposure tier {tier!r} (canonical: dev, preprod, prod)")
                )
                continue
            if not isinstance(tier_block, dict):
                continue  # the schema reports the type error
            for index, route in enumerate(tier_block.get("routes") or []):
                route_pointer = f"{tier_pointer}/routes/{index}"
                if not isinstance(route, dict):
                    continue  # the schema reports the type error
                hostname = route.get("hostname") or ""
                if hostname and not hostname.endswith(EXPOSURE_ZONE):
                    errors.append(
                        (f"{route_pointer}/hostname",
                         f"exposure hostname {hostname!r} must end with {EXPOSURE_ZONE!r} "
                         "(routes publish under the patates.club zone)")
                    )
                if hostname:
                    if hostname in seen_hostnames:
                        errors.append(
                            (f"{route_pointer}/hostname",
                             f"exposure hostname {hostname!r} is already recorded in this manifest "
                             f"at {seen_hostnames[hostname]} and must be unique")
                        )
                    else:
                        seen_hostnames[hostname] = route_pointer
                target = route.get("target") or ""
                target_match = _EXPOSURE_TARGET.fullmatch(target) if target else None
                if target and target_match is None:
                    errors.append(
                        (f"{route_pointer}/target",
                         f"exposure target {target!r} must be http://caddy:<port> "
                         "(the ReverseProxy Caddy listener port)")
                    )
                elif target_match is not None:
                    port = int(target_match.group("port"))
                    if not 1 <= port <= 65535:
                        errors.append(
                            (f"{route_pointer}/target",
                             f"exposure target port {port} is outside the valid range 1-65535")
                        )
                if route.get("status") == "current" and not route.get("evidence"):
                    errors.append(
                        (route_pointer,
                         "a 'current' exposure route must record evidence references "
                         "(the verification of the live route)")
                    )
                for evidence_index, entry in enumerate(route.get("evidence") or []):
                    if not isinstance(entry, dict):
                        continue  # the schema reports the type error
                    verified = entry.get("verified")
                    if not verified or _ISO_DATE.fullmatch(str(verified)) is None:
                        errors.append(
                            (f"{route_pointer}/evidence/{evidence_index}",
                             "exposure evidence must carry a verification date ('verified': YYYY-MM-DD)")
                        )
                    has_repository = bool(entry.get("repository"))
                    has_path = bool(entry.get("path"))
                    has_kind = bool(entry.get("kind"))
                    if has_repository and not has_path:
                        errors.append(
                            (f"{route_pointer}/evidence/{evidence_index}",
                             "a repository evidence reference must carry both 'repository' and 'path'")
                        )
                    elif not has_repository and not has_kind:
                        errors.append(
                            (f"{route_pointer}/evidence/{evidence_index}",
                             "exposure evidence must cite a source: a repository record "
                             "('repository' + 'path') or a live read ('kind' + 'label')")
                        )
                    elif has_kind and not entry.get("label"):
                        errors.append(
                            (f"{route_pointer}/evidence/{evidence_index}",
                             "a live-read exposure evidence entry must carry a 'label' "
                             "(the verification.sources vocabulary)")
                        )


# --------------------------------------------------------------------------
# Cross-manifest rules (need the repository's other manifests)
# --------------------------------------------------------------------------


def _repo_relative(path):
    """Path relative to the repository root when possible, else as given."""
    try:
        return str(Path(path).resolve().relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def _exposure_hostnames(manifest):
    """Every recorded exposure hostname in one manifest, in record order."""
    hostnames = []
    exposure = (manifest.get("operations") or {}).get("exposure")
    if not isinstance(exposure, dict):
        return hostnames
    for tier_block in exposure.values():
        if not isinstance(tier_block, dict):
            continue
        for route in tier_block.get("routes") or []:
            if isinstance(route, dict) and route.get("hostname"):
                hostnames.append(route["hostname"])
    return hostnames


def repo_exposure_hostname_owners(exclude_path=None):
    """Map each exposure hostname recorded under apps/*/app.json to the
    manifest paths that record it, excluding the manifest under validation.
    Unreadable manifests are skipped: their own validation pass reports them."""
    owners = {}
    apps_dir = REPO_ROOT / "apps"
    if not apps_dir.is_dir():
        return owners
    exclude = Path(exclude_path).resolve() if exclude_path is not None else None
    for manifest_path in sorted(apps_dir.glob("*/app.json")):
        manifest_path = manifest_path.resolve()
        if exclude is not None and manifest_path == exclude:
            continue
        try:
            other = load_manifest(manifest_path)
        except (ValidationError, OSError):
            continue
        for hostname in _exposure_hostnames(other):
            owners.setdefault(hostname, []).append(_repo_relative(manifest_path))
    return owners


def cross_manifest_checks(manifest, path, errors):
    """Rules one manifest cannot check alone: a public exposure hostname is
    unique across ALL app manifests in the repository (a hostname must point
    at exactly one target)."""
    if not isinstance((manifest.get("operations") or {}).get("exposure"), dict):
        return
    owners = repo_exposure_hostname_owners(exclude_path=path)
    if not owners:
        return
    for tier, tier_block in (manifest["operations"]["exposure"]).items():
        if not isinstance(tier_block, dict):
            continue
        for index, route in enumerate(tier_block.get("routes") or []):
            if not isinstance(route, dict):
                continue
            hostname = route.get("hostname") or ""
            if hostname and hostname in owners:
                errors.append(
                    (f"$/operations/exposure/{tier}/routes/{index}/hostname",
                     f"exposure hostname {hostname!r} is already recorded in "
                     f"{owners[hostname][0]} and must be unique across all app manifests "
                     "in the repository")
                )


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def load_manifest(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except json.JSONDecodeError as err:
        raise ValidationError(f"not valid JSON: {err}")


def validate_file(path, schema_root, quiet=False):
    errors = []
    try:
        manifest = load_manifest(path)
    except ValidationError as err:
        return [("$", str(err))]
    if not isinstance(manifest, dict):
        return [("$", "manifest root must be a JSON object")]
    schema_validate(manifest, schema_root, schema_root, "$", errors)
    semantic_checks(manifest, errors)
    cross_manifest_checks(manifest, path, errors)
    if not quiet:
        if errors:
            print(f"FAIL {path}")
            for pointer, message in errors:
                print(f"  {pointer}: {message}")
        else:
            print(f"OK   {path}")
    return errors


def collect_manifest_paths(inputs):
    paths = []
    for raw in inputs:
        path = Path(raw)
        if path.is_dir():
            paths.extend(sorted(path.rglob("*.json")))
        elif path.is_file():
            paths.append(path)
        else:
            raise ValidationError(f"no such file or directory: {raw}")
    return paths


def main(argv=None):
    parser = argparse.ArgumentParser(description="Validate app-factory application manifests.")
    parser.add_argument("inputs", nargs="+", help="manifest files or directories containing manifests")
    parser.add_argument(
        "--schema",
        default=str(DEFAULT_SCHEMA),
        help=f"schema to validate against (default: {DEFAULT_SCHEMA})",
    )
    parser.add_argument("--quiet", action="store_true", help="only print failures")
    args = parser.parse_args(argv)

    try:
        schema_root = load_manifest(args.schema)
    except (ValidationError, OSError) as err:
        print(f"error: cannot load schema {args.schema}: {err}", file=sys.stderr)
        return 2

    try:
        paths = collect_manifest_paths(args.inputs)
    except ValidationError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    if not paths:
        print("error: no manifests found", file=sys.stderr)
        return 2

    total_errors = 0
    for path in paths:
        total_errors += len(validate_file(path, schema_root, quiet=args.quiet))

    if total_errors:
        print(f"{total_errors} error(s) in {len(paths)} manifest(s)")
        return 1
    if not args.quiet:
        print(f"{len(paths)} manifest(s) valid")
    return 0


if __name__ == "__main__":
    sys.exit(main())
