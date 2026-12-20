#!/usr/bin/env python3
"""Self-tests for the app-factory manifest validator.

Run with the documented command:

    python3 tests/run_tests.py

Everything is standard library only. If the optional `jsonschema` package is
installed (e.g. via `uv run --with jsonschema tests/run_tests.py`), the suite
additionally cross-checks tools/validate.py against the reference JSON Schema
2020-12 implementation; otherwise those checks are skipped. Repeatable from a
clean checkout: no network, no dependencies, no state.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import validate as validator  # noqa: E402

SCHEMA = REPO_ROOT / "schemas" / "app-manifest.schema.json"
REAL_MANIFEST = REPO_ROOT / "apps" / "santa" / "app.json"
BRICK_MANIFEST = REPO_ROOT / "apps" / "brick" / "app.json"
PLACES_MANIFEST = REPO_ROOT / "apps" / "places" / "app.json"
REAL_MANIFESTS = [REAL_MANIFEST, BRICK_MANIFEST, PLACES_MANIFEST]
APPS_DIR = REPO_ROOT / "apps"
TEMPLATE_DIR = REPO_ROOT / "templates" / "node-hello"
TEMPLATE_MANIFEST = TEMPLATE_DIR / "app.json"
TEMPLATE_PAYLOAD = TEMPLATE_DIR / "app"
SCAFFOLDER = TEMPLATE_DIR / "new-app.sh"
FIXTURES_VALID = REPO_ROOT / "tests" / "fixtures" / "valid"
FIXTURES_INVALID = REPO_ROOT / "tests" / "fixtures" / "invalid"

# Fixture -> substrings that must all appear in the combined error output.
EXPECTED_FAILURES = {
    "unknown-environment.json": [
        "unknown property 'test'",
        "unknown environment 'test' (canonical: dev, preprod, prod)",
    ],
    "bad-owner.json": [
        "malformed github owner reference",
        "malformed email owner reference",
    ],
    "compose-embedded.json": [
        "embedded application compose content",
    ],
    "openbao-policy-embedded.json": [
        "embedded OpenBao policy HCL content",
    ],
    "role-json-embedded.json": [
        "embedded OpenBao role JSON content",
    ],
    "secret-value.json": [
        "secret-like value detected",
    ],
    "assignment-embedded.json": [
        "secret-like value detected (credential assignment)",
        "embedded .env file content",
    ],
    "private-key-embedded.json": [
        "secret-like value detected (private key block)",
        "embedded PEM key material content",
    ],
    "gap-without-note.json": [
        "status 'gap' requires a 'note'",
    ],
    "callback-lookalike.json": [
        "is not on the tier origin",
    ],
    "interval-units.json": [
        "sync_interval_seconds is not a valid field",
        "unknown property 'sync_interval_seconds'",
    ],
    "brick-santa-kv-prefix.json": [
        "expected the per-app/per-env KV prefix 'brick/prod'",
    ],
    "brick-santa-pocketid-path.json": [
        "expected the per-consumer KV path 'brick/preprod/pocketid/client_u2m'",
    ],
    "places-brick-kv-prefix.json": [
        "expected the per-app/per-env KV prefix 'places/prod'",
    ],
    "places-brick-role.json": [
        "role 'brick-prod' does not follow the <app>-<env> naming convention (places-prod)",
        "policy 'brick-prod-policy' does not follow the <app>-<env> naming convention (places-prod)",
    ],
    "backup-schedule-missing-status.json": [
        "missing required property 'status'",
    ],
    "backup-cron-bad.json": [
        "not a five-field cron expression",
    ],
    "backup-coverage-gap-without-note.json": [
        "status 'gap' requires a 'note'",
    ],
    "backup-current-coverage-without-include.json": [
        "a 'current' backup coverage item must record its verified store and include set",
    ],
    "backup-current-schedule-without-name.json": [
        "a 'current' backup schedule must record its verified schedule name",
    ],
    "backup-current-retention-without-policy.json": [
        "a 'current' backup retention must record the verified policy",
    ],
    "backup-current-restore-not-rehearsed.json": [
        "a 'current' restore claim requires rehearsal evidence",
    ],
    "backup-restore-rehearsed-without-evidence.json": [
        "rehearsed: true requires rehearsal evidence references",
    ],
    "backup-current-coverage-without-evidence.json": [
        "a 'current' backup coverage item must record evidence references",
    ],
    "backup-current-schedule-without-evidence.json": [
        "a 'current' backup schedule must record evidence references",
    ],
    "backup-current-retention-without-evidence.json": [
        "a 'current' backup retention must record evidence references",
    ],
    "exposure-unknown-tier.json": [
        "unknown property 'staging'",
        "unknown exposure tier 'staging' (canonical: dev, preprod, prod)",
    ],
    "exposure-hostname-outside-zone.json": [
        "must end with '.patates.club'",
    ],
    "exposure-target-not-caddy.json": [
        "must be http://caddy:<port>",
    ],
    "exposure-target-port-range.json": [
        "is outside the valid range 1-65535",
    ],
    "exposure-current-route-without-evidence.json": [
        "a 'current' exposure route must record evidence references",
    ],
    "exposure-current-evidence-without-verified-date.json": [
        "missing required property 'verified'",
        "must carry a verification date",
    ],
    "exposure-duplicate-hostname.json": [
        "is already recorded in this manifest",
    ],
    "exposure-cross-manifest-duplicate.json": [
        "is already recorded in apps/santa/app.json",
        "unique across all app manifests",
    ],
    "exposure-evidence-without-source.json": [
        "must cite a source",
    ],
    "exposure-evidence-repository-without-path.json": [
        "must carry both 'repository' and 'path'",
    ],
    "exposure-evidence-kind-without-label.json": [
        "must carry a 'label'",
    ],
}


def load_schema():
    with open(SCHEMA, "r", encoding="utf-8") as handle:
        return json.load(handle)


def errors_for(path):
    manifest = validator.load_manifest(path)
    schema = load_schema()
    errors = []
    validator.schema_validate(manifest, schema, schema, "$", errors)
    validator.semantic_checks(manifest, errors)
    validator.cross_manifest_checks(manifest, path, errors)
    return errors


def run_cli(*args):
    return subprocess.run(
        [sys.executable, str(REPO_ROOT / "tools" / "validate.py"), *args],
        capture_output=True,
        text=True,
        check=False,
    )


class ValidatorTests(unittest.TestCase):
    def test_real_manifest_validates(self):
        for manifest_path in REAL_MANIFESTS:
            with self.subTest(manifest=str(manifest_path.relative_to(REPO_ROOT))):
                self.assertEqual(errors_for(manifest_path), [])

    def test_minimal_fixture_validates(self):
        self.assertEqual(errors_for(FIXTURES_VALID / "minimal.json"), [])

    def test_invalid_fixtures_rejected_with_expected_reasons(self):
        for name, expected_substrings in EXPECTED_FAILURES.items():
            with self.subTest(fixture=name):
                errors = errors_for(FIXTURES_INVALID / name)
                self.assertTrue(errors, f"{name} unexpectedly validated")
                combined = " | ".join(f"{pointer}: {message}" for pointer, message in errors)
                for substring in expected_substrings:
                    self.assertIn(substring, combined)

    def test_field_name_inventories_and_paths_stay_allowed(self):
        """The scanner must not flag non-secret references."""
        manifest = validator.load_manifest(REAL_MANIFEST)
        strings = [text for _, text in validator.iter_strings(manifest)]
        allowed_samples = [
            "santa/prod/pocketid/client_u2m",  # KV path
            "secret-santa-data",  # docker volume name
            "client_u2m",  # consumer name
            "package.json version unless an explicit service version is set in the environment",
            "64654a0efd3c39660656a0a124e85cdc64982880",  # 40-hex git commit
        ]
        for sample in allowed_samples:
            self.assertTrue(
                any(sample in text for text in strings),
                f"expected the allowed reference {sample!r} to be present in the manifest",
            )
        errors = []
        validator.semantic_checks(manifest, errors)
        self.assertEqual(errors, [])

    def test_arcane_interval_units_are_minutes(self):
        """Arcane's syncInterval is minutes: the seconds-named field must not
        exist in the schema, the manifest or anywhere in the tree, and the
        validator must reject it."""
        schema_text = SCHEMA.read_text()
        manifest_text = REAL_MANIFEST.read_text()
        self.assertNotIn("sync_interval_seconds", schema_text)
        self.assertNotIn("sync_interval_seconds", manifest_text)
        schema = load_schema()
        self.assertIn("sync_interval_minutes", schema["$defs"]["arcane"]["properties"])
        manifest = validator.load_manifest(REAL_MANIFEST)
        arcane = manifest["application"]["platform"]["arcane"]
        self.assertEqual(arcane["sync_interval_minutes"], 5)
        self.assertNotIn("sync_interval_seconds", arcane)
        fixture = FIXTURES_INVALID / "interval-units.json"
        errors = errors_for(fixture)
        self.assertTrue(any("sync_interval_seconds is not a valid field" in message for _, message in errors))

    def test_callback_within_origin_by_url_parsing(self):
        origin = "https://santa.patates.club"
        self.assertTrue(validator._callback_within_origin(
            "https://santa.patates.club/api/auth/callback", origin))
        self.assertTrue(validator._callback_within_origin(
            "https://santa.patates.club:443/api/auth/callback", origin))  # effective port match
        self.assertTrue(validator._callback_within_origin(
            "http://localhost:3222/api/auth/callback", "http://localhost:3222"))
        # lookalike host: string prefix matches, parsed host does not
        self.assertFalse(validator._callback_within_origin(
            "https://santa.patates.club.evil.example/api/auth/callback", origin))
        self.assertFalse(validator._callback_within_origin(
            "https://evil.example/?next=https://santa.patates.club/api/auth/callback", origin))
        # scheme / port / path mismatches
        self.assertFalse(validator._callback_within_origin(
            "http://santa.patates.club/api/auth/callback", origin))
        self.assertFalse(validator._callback_within_origin(
            "https://santa.patates.club:8443/api/auth/callback", origin))
        self.assertFalse(validator._callback_within_origin(
            "https://santa.patates.club/api/auth/callback", "https://santa.patates.club/app"))

    def test_manifest_schema_reference_resolves(self):
        """Each manifest's $schema must resolve relative to the manifest file."""
        for manifest_path in [*REAL_MANIFESTS, *(FIXTURES_VALID.glob("*.json"))]:
            manifest = json.loads(manifest_path.read_text())
            ref = manifest.get("$schema")
            self.assertTrue(ref, f"{manifest_path} has no $schema reference")
            resolved = (manifest_path.parent / ref).resolve()
            self.assertTrue(
                resolved.is_file(),
                f"{manifest_path}: $schema {ref!r} does not resolve to an existing file ({resolved})",
            )

    def test_cli_accepts_manifest_file(self):
        result = run_cli(str(REAL_MANIFEST))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_cli_accepts_manifest_directory(self):
        result = run_cli(str(REPO_ROOT / "apps"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_cli_rejects_bad_manifest(self):
        result = run_cli(str(FIXTURES_INVALID / "secret-value.json"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("secret-like value detected", result.stdout)

    def test_validator_repeats_from_clean_checkout(self):
        """Copy the repository (no .git) to a temp dir and run the documented command there."""
        with tempfile.TemporaryDirectory(prefix="app-factory-clean-") as tmp:
            target = Path(tmp) / "app-factory"
            shutil.copytree(
                REPO_ROOT,
                target,
                ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"),
            )
            result = subprocess.run(
                [sys.executable, "tools/validate.py", "apps/"],
                cwd=target,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(result.stdout.count("OK  "), 3, result.stdout)
            self.assertIn("3 manifest(s) valid", result.stdout)

    def test_apps_directory_discovers_exactly_the_three_reference_apps(self):
        """The discovered application set is exactly {santa, brick, places} with unique slugs."""
        manifests = sorted(APPS_DIR.glob("*/app.json"))
        self.assertEqual(
            [path.parent.name for path in manifests],
            ["brick", "places", "santa"],
            "apps/ must contain exactly the three reference manifests",
        )
        slugs = [json.loads(path.read_text())["application"]["slug"] for path in manifests]
        self.assertEqual(len(slugs), len(set(slugs)), "application slugs must be unique")
        self.assertEqual(set(slugs), {"santa", "brick", "places"})

    def test_brick_semantics_follow_brick_values(self):
        """Brick's naming, KV paths and callbacks must follow brick values — the
        semantic rules are slug-relative, never hardcoded to the first app."""
        brick = json.loads(BRICK_MANIFEST.read_text())
        santa = json.loads(REAL_MANIFEST.read_text())
        self.assertEqual(brick["application"]["slug"], "brick")
        for env_key, env in brick["environments"].items():
            openbao = (env.get("identity") or {}).get("openbao") or {}
            expected_role = f"brick-{env_key}"
            if openbao:
                self.assertEqual(openbao["role_name"], expected_role)
                self.assertEqual(openbao["policy_name"], f"brick-{env_key}-policy")
            secrets = (env.get("secrets") or {}).get("openbao") or {}
            if secrets:
                self.assertEqual(secrets["kv_prefix"], f"brick/{env_key}")
            clients = (((env.get("identity_providers") or {}).get("pocketid")) or {}).get(
                "clients"
            ) or []
            for client in clients:
                self.assertEqual(
                    client["kv_source"], f"brick/{env_key}/pocketid/{client['consumer']}"
                )
        # No santa-owned value may appear in brick's own coordinates.
        brick_text = BRICK_MANIFEST.read_text()
        self.assertNotIn('"kv_prefix": "santa/', brick_text)
        self.assertNotIn('"kv_source": "santa/', brick_text)
        self.assertNotIn("santa-dev\n", brick_text)
        # The two apps must genuinely differ (a manifest copied verbatim would
        # satisfy nothing): origins, KV prefixes and role names are per-app.
        self.assertNotEqual(
            brick["environments"]["prod"]["deployment"]["origin"],
            santa["environments"]["prod"]["deployment"]["origin"],
        )
        self.assertNotEqual(
            brick["environments"]["prod"]["identity"]["openbao"]["role_name"],
            santa["environments"]["prod"]["identity"]["openbao"]["role_name"],
        )
        # Brick's callback still validates against brick's origin by URL parsing.
        prod_origin = brick["environments"]["prod"]["deployment"]["origin"]
        prod_callback = brick["environments"]["prod"]["deployment"]["callback_url"]
        self.assertTrue(validator._callback_within_origin(prod_callback, prod_origin))

    def test_places_semantics_follow_places_values(self):
        """Places, the third manifest, must follow places values — the semantic
        rules stay slug-relative across all three reference apps."""
        places = json.loads(PLACES_MANIFEST.read_text())
        brick = json.loads(BRICK_MANIFEST.read_text())
        santa = json.loads(REAL_MANIFEST.read_text())
        self.assertEqual(places["application"]["slug"], "places")
        self.assertEqual(places["application"]["repository"], "nyancol/1001-restaurants")
        for env_key, env in places["environments"].items():
            openbao = (env.get("identity") or {}).get("openbao") or {}
            expected_role = f"places-{env_key}"
            if openbao:
                self.assertEqual(openbao["role_name"], expected_role)
                self.assertEqual(openbao["policy_name"], f"places-{env_key}-policy")
            secrets = (env.get("secrets") or {}).get("openbao") or {}
            if secrets:
                self.assertEqual(secrets["kv_prefix"], f"places/{env_key}")
            clients = (((env.get("identity_providers") or {}).get("pocketid")) or {}).get(
                "clients"
            ) or []
            for client in clients:
                self.assertEqual(
                    client["kv_source"], f"places/{env_key}/pocketid/{client['consumer']}"
                )
        # No santa- or brick-owned value may appear in places' own coordinates.
        places_text = PLACES_MANIFEST.read_text()
        self.assertNotIn('"kv_prefix": "santa/', places_text)
        self.assertNotIn('"kv_prefix": "brick/', places_text)
        self.assertNotIn('"kv_source": "santa/', places_text)
        self.assertNotIn('"kv_source": "brick/', places_text)
        self.assertNotIn("santa-dev\n", places_text)
        self.assertNotIn("brick-dev\n", places_text)
        # The three apps must genuinely differ (a manifest copied verbatim would
        # satisfy nothing): origins, KV prefixes and role names are per-app.
        origins = {
            santa["environments"]["prod"]["deployment"]["origin"],
            brick["environments"]["prod"]["deployment"]["origin"],
            places["environments"]["prod"]["deployment"]["origin"],
        }
        self.assertEqual(len(origins), 3, "each app must carry its own prod origin")
        roles = {
            santa["environments"]["prod"]["identity"]["openbao"]["role_name"],
            brick["environments"]["prod"]["identity"]["openbao"]["role_name"],
            places["environments"]["prod"]["identity"]["openbao"]["role_name"],
        }
        self.assertEqual(roles, {"santa-prod", "brick-prod", "places-prod"})
        # Observability attribution differs per app: places uses the
        # deployment.environment resource attribute (its own telemetry code),
        # NOT brick's deployment.environment.name key.
        places_attrs = places["environments"]["prod"]["observability"]["resource_attributes"]
        self.assertIn("deployment.environment", places_attrs)
        self.assertNotIn("deployment.environment.name", places_attrs)
        brick_attrs = brick["environments"]["prod"]["observability"]["resource_attributes"]
        self.assertIn("deployment.environment.name", brick_attrs)
        self.assertNotIn("deployment.environment", brick_attrs)
        # Places' callbacks still validate against places' origins by URL parsing.
        for env_key in ("dev", "preprod", "prod"):
            deployment = places["environments"][env_key]["deployment"]
            self.assertTrue(
                validator._callback_within_origin(
                    deployment["callback_url"], deployment["origin"]
                ),
                f"places {env_key} callback must be on its own origin",
            )

    def test_santa_backup_invariants_and_current_rollout(self):
        """Santa's backup block carries the concrete, coordinator-reviewed
        current state. This pins the 2026-12-20 verified reality: the
        owner-approved Backup apply recreated the zerobyte container
        (10:55:10Z) with the santa mount and WEBHOOK_* env, job 8WfAP7pV is
        enabled with the designed schedule, the manual task produced the
        first real snapshot (7cf9bdde) and the scratch restore rehearsal
        passed — so operations.backup, the snapshot/ads coverage items,
        schedule, retention, restore and the zerobyte-coverage/restore-
        runbook/consistency details are current with the required evidence
        references, while the playlist exposure stays an accepted gap, the
        OpenBao KV and disposable dev/preprod tiers stay gaps, and freshness
        monitoring stays planned/open. The validator's evidence rules keep
        every 'current' claim checkable."""
        santa = json.loads(REAL_MANIFEST.read_text())
        backup = santa["operations"]["backup"]
        self.assertEqual(backup["status"], "current")
        self.assertTrue(backup.get("note"))
        self.assertIn("8b99dac966eb", backup["note"])
        names = [d["name"] for d in backup["detail"]]
        self.assertEqual(len(names), len(set(names)), f"duplicated detail names: {names}")
        self.assertIn("Remaining gaps: the playlist host directory is excluded (accepted exposure)", backup["note"])
        self.assertIn("warning/failure alerting is current (destination id 1 test 200/healthy", backup["note"])
        self.assertIn("the separate 26-hour freshness probe is deferred by owner decision (not approved or planned)", backup["note"])
        self.assertIn("no production restore has run; future restores require owner order", backup["note"])
        # every must-preserve store is recorded, with the app-consistent
        # snapshot set (not a live WAL file copy) and disposable flags
        coverage = {item["name"]: item for item in backup["coverage"]}
        db_item = coverage["prod consistent snapshot"]
        self.assertEqual(db_item["include"], ["/app-backup.db"])
        self.assertFalse(db_item["disposable"])
        self.assertIn("integrity_check", db_item["note"])
        self.assertEqual(coverage["prod ad media"]["include"], ["/ads"])
        self.assertFalse(coverage["prod playlist (host directory)"]["disposable"])
        self.assertTrue(coverage["preprod volume"]["disposable"])
        self.assertTrue(coverage["dev database"]["disposable"])
        for item in backup["coverage"]:
            if item["name"] == "prod consistent snapshot":
                self.assertEqual(item["status"], "current")
                self.assertTrue(item.get("evidence"))
            if item["name"] == "prod ad media":
                self.assertEqual(item["status"], "current")
                self.assertTrue(item.get("evidence"))
            if item["status"] == "gap":
                self.assertTrue(item.get("note"), f"gap coverage {item['name']!r} needs a note")
        # the accepted/open gaps stay exactly as decided: the playlist
        # exposure, the platform-level OpenBao coverage, and the disposable
        # dev/preprod tiers
        self.assertEqual(coverage["prod playlist (host directory)"]["status"], "gap")
        self.assertIn("accepted exposure", coverage["prod playlist (host directory)"]["note"])
        self.assertEqual(coverage["OpenBao KV santa sub-secrets"]["status"], "gap")
        self.assertEqual(coverage["preprod volume"]["status"], "gap")
        self.assertEqual(coverage["dev database"]["status"], "gap")
        # schedule, retention and restore are recorded as current with the
        # coordinator-reviewed evidence; the playlist exposure and the
        # platform/monitoring gaps stay open beside them
        self.assertEqual(backup["schedule"]["status"], "current")
        self.assertTrue(backup["schedule"].get("evidence"))
        self.assertEqual(backup["retention"]["status"], "current")
        self.assertTrue(backup["retention"].get("evidence"))
        self.assertEqual(backup["restore"]["status"], "current")
        self.assertTrue(backup["restore"]["rehearsed"])
        self.assertTrue(backup["restore"].get("runbook"))
        self.assertTrue(backup["restore"].get("evidence"))
        self.assertIn("scratch rehearsal passed", backup["restore"]["note"])
        self.assertIn("no production restore", backup["restore"]["note"])
        # monitoring: warning/failure alerting is current; start/success
        # are intentionally silent; the separate freshness probe is a
        # deferred gap by owner decision (not approved or planned)
        alerting = {i["name"]: i for i in backup["detail"]}["notification alerting"]
        self.assertEqual(alerting["status"], "current")
        self.assertIn("scheduleId 7 / destinationId 1", alerting["note"])
        self.assertIn("notifyOnWarning=true, notifyOnFailure=true", alerting["note"])
        self.assertIn("notifyOnSuccess=false (start/success intentionally silent)", alerting["note"])
        self.assertIn("PR #17 merged 2026-12-20T11:29:17Z", alerting["note"])
        self.assertIn("ec26419eaacd743404d234c2fd483a71508f3636", alerting["note"])
        probe = {i["name"]: i for i in backup["detail"]}["freshness probe"]
        self.assertEqual(probe["status"], "gap")
        self.assertIn("deferred gap by owner decision", probe["note"])
        self.assertIn("not approved or planned implementation", probe["note"])
        self.assertIn("held outside OpenBao", probe["note"])
        # the santa schedule/retention and the playlist exposure are the
        # 2026-12-20 owner decisions, now live and coordinator-reviewed
        schedule = backup["schedule"]
        self.assertEqual(schedule["cron"], "40 03 * * *")
        self.assertEqual(schedule["timezone"], "Europe/Paris")
        self.assertIn("selected by the owner on 2026-12-20", schedule["note"])
        self.assertIn("selected", backup["retention"]["policy"])
        self.assertIn("selected by the owner on 2026-12-20", backup["retention"]["note"])
        self.assertIn("maxRetries 2", backup["retention"]["retries"])
        self.assertIn("live santa job 8WfAP7pV", backup["retention"]["retries"])
        consistency = {i["name"]: i for i in backup["detail"]}["consistency method"]
        self.assertIn("selected by the owner on 2026-12-20", consistency["note"])
        self.assertIn("proven in practice", consistency["note"])
        self.assertIn("7cf9bdde", consistency["note"])
        # the santa-specific webhook contract is recorded with its fixed
        # endpoint, OpenBao path and fail-closed behavior — not the generic
        # hook-secret pattern
        webhook = {i["name"]: i for i in backup["detail"]}["webhook integration contract"]
        self.assertIn("http://santa:3000/api/v1/backup/snapshot", webhook["note"])
        self.assertIn("secret/santa/prod/backup", webhook["note"])
        self.assertIn("fail-closed when unset", webhook["note"])
        self.assertNotIn("X-Zerobyte-Hook-Secret", webhook["note"])
        precondition = {i["name"]: i for i in backup["detail"]}["apply precondition (Backup auto-sync)"]
        self.assertIn("was resolved", precondition["note"])
        self.assertIn("redeployPolicy set to never at 00:42Z", precondition["note"])
        self.assertIn("the owner-approved manual apply then ran 2026-12-20", precondition["note"])
        self.assertIn("Pi santa/config=200 and places/config=200", precondition["note"])
        self.assertIn("22dede6a-b271-4f27-a422-fc5664c7f876", precondition["note"])
        playlist_item = coverage["prod playlist (host directory)"]
        self.assertIn("owner decision 2026-12-20: NO playlist backup", playlist_item["note"])
        self.assertIn("accepted exposure", playlist_item["note"])
        # the honest state satisfies every evidence rule the validator applies
        errors = []
        validator.semantic_checks(santa, errors)
        self.assertEqual(errors, [])

    def test_brick_backup_invariants_and_current_rollout(self):
        """Brick's backup block records the 2026-12-20 rollout as current: the
        owner-ordered bind→volume migration (placement), the live snapshot
        endpoint (PR #23), zerobyte repository brick-in-pi / volume Brick /
        job Q7JB_7F3, restic snapshot c4604f20 with the app-consistent include
        set, the passed scratch restore rehearsal and the Discord
        warning/failure assignment — while the API-key cleanup stays pending,
        the freshness probe stays deferred and preprod/dev stay disposable.
        Every current claim carries its evidence references."""
        brick = json.loads(BRICK_MANIFEST.read_text())
        backup = brick["operations"]["backup"]
        self.assertEqual(backup["status"], "current")
        self.assertTrue(backup.get("note"))
        names = [d["name"] for d in backup["detail"]]
        self.assertEqual(len(names), len(set(names)), f"duplicated detail names: {names}")
        self.assertIn("Q7JB_7F3", backup["note"])
        self.assertIn("c4604f20", backup["note"])
        self.assertIn("Still open (owner actions, not coverage gaps)", backup["note"])
        self.assertIn("no production restore has run", backup["note"])
        # every must-preserve store is recorded, with the app-consistent
        # snapshot set (not a live WAL file copy) and disposable flags
        coverage = {item["name"]: item for item in backup["coverage"]}
        db_item = coverage["prod consistent snapshot"]
        self.assertEqual(db_item["status"], "current")
        self.assertEqual(db_item["include"], ["/brick-snapshot.db"])
        self.assertFalse(db_item["disposable"])
        self.assertIn("integrity_check", db_item["note"])
        self.assertTrue(db_item.get("evidence"))
        self.assertEqual(coverage["prod uploads media"]["status"], "current")
        self.assertEqual(coverage["prod uploads media"]["include"], ["/uploads"])
        self.assertFalse(coverage["prod uploads media"]["disposable"])
        self.assertFalse(coverage["OpenBao KV brick sub-secrets"]["disposable"])
        self.assertEqual(coverage["OpenBao KV brick sub-secrets"]["status"], "gap")
        self.assertTrue(coverage["preprod volume"]["disposable"])
        self.assertEqual(coverage["preprod volume"]["status"], "gap")
        self.assertTrue(coverage["dev database"]["disposable"])
        self.assertEqual(coverage["dev database"]["status"], "gap")
        for item in backup["coverage"]:
            if item["status"] == "gap":
                self.assertTrue(item.get("note"), f"gap coverage {item['name']!r} needs a note")
        # schedule, retention and restore are recorded as current with the
        # coordinator-reviewed evidence
        schedule = backup["schedule"]
        self.assertEqual(schedule["status"], "current")
        self.assertEqual(schedule["name"], "brick-backup-to-pi")
        self.assertEqual(schedule["cron"], "40 03 * * *")
        self.assertEqual(schedule["timezone"], "Europe/Paris")
        self.assertTrue(schedule.get("evidence"))
        self.assertEqual(backup["retention"]["status"], "current")
        self.assertIn("keepLast 10", backup["retention"]["policy"])
        self.assertIn("maxRetries 2", backup["retention"]["retries"])
        self.assertIn("Q7JB_7F3", backup["retention"]["retries"])
        self.assertTrue(backup["retention"].get("evidence"))
        restore = backup["restore"]
        self.assertEqual(restore["status"], "current")
        self.assertTrue(restore["rehearsed"])
        self.assertTrue(restore.get("runbook"))
        self.assertTrue(restore.get("evidence"))
        self.assertIn("c4604f20", restore["note"])
        self.assertIn("scratch rehearsal passed", restore["note"])
        self.assertIn("no production restore has run", restore["note"])
        # detail items: placement, consistency method, public-path block,
        # zerobyte coverage, first snapshot evidence, alerting and the
        # honest still-open gaps
        detail = {d["name"]: d for d in backup["detail"]}
        placement = detail["placement"]
        self.assertEqual(placement["status"], "current")
        self.assertIn("brick-tracker_brick-tracker-data", placement["note"])
        self.assertIn("18:26–18:34 CET", placement["note"])
        self.assertIn("PRAGMA integrity_check ok", placement["note"])
        self.assertIn("PR #22, merged c89178b", placement["note"])
        self.assertIn("Backups/PROVISIONING.md", placement["note"])
        consistency = detail["consistency method"]
        self.assertEqual(consistency["status"], "current")
        self.assertIn("PR #23, merged 47db2ff", consistency["note"])
        self.assertIn("secret/brick/prod/backup", consistency["note"])
        self.assertIn("fail-closed 404 when unset", consistency["note"])
        self.assertIn("bytes 73728", consistency["note"])
        public_block = detail["public-path block (deployments PR #22)"]
        self.assertEqual(public_block["status"], "current")
        self.assertIn("8dac20b", public_block["note"])
        self.assertIn(":8090", public_block["note"])
        self.assertIn(":8089", public_block["note"])
        zerobyte = detail["zerobyte coverage"]
        self.assertEqual(zerobyte["status"], "current")
        self.assertIn("excludePatterns [/brick.db, /brick.db-wal, /brick.db-shm]", zerobyte["note"])
        self.assertIn("http://brick-tracker:5000/api/v1/backup/snapshot", zerobyte["note"])
        self.assertEqual(detail["first snapshot evidence"]["status"], "current")
        self.assertIn("01a29497-158d-77a6-a4cf-7a4388827da5", detail["first snapshot evidence"]["note"])
        alerting = detail["notification alerting"]
        self.assertEqual(alerting["status"], "current")
        self.assertIn("schedule 9", alerting["note"])
        self.assertIn("notifyOnWarning=true, notifyOnFailure=true", alerting["note"])
        self.assertIn("notifyOnSuccess=false", alerting["note"])
        # the still-open items stay open exactly as decided: the freshness
        # probe (deferred), preprod/dev (disposable) and the credential
        # cleanup (owner action, not a coverage gap)
        self.assertEqual(detail["freshness probe"]["status"], "gap")
        self.assertIn("deferred by the owner", detail["freshness probe"]["note"])
        self.assertEqual(detail["credential cleanup"]["status"], "gap")
        self.assertIn("pending owner action", detail["credential cleanup"]["note"])
        self.assertIn("not a backup-coverage gap", detail["credential cleanup"]["note"])
        self.assertEqual(detail["preprod and dev data"]["status"], "gap")
        # the honest state satisfies every evidence rule the validator applies
        errors = []
        validator.semantic_checks(brick, errors)
        self.assertEqual(errors, [])

    def test_places_backup_invariants_and_current_rollout(self):
        """Places' backup block records the 2026-12-20 santa/brick-pattern
        rollout as current (owner item 65): the live snapshot endpoint
        (1001-restaurants PR #78), zerobyte repository places-in-pi / volume
        Places / schedule id 5 places-backup-to-pi (cron 15 03 * * * kept),
        restic snapshot 2332a26e with the app-consistent include set, the
        passed scratch restore rehearsal and the Discord warning/failure
        assignment — while the schedule-reliability gap stays open (updated
        with the 2026-12-20 Pi rest-server outage), the rollout API key's
        revocation stays pending and preprod/dev stay disposable. Every
        current claim carries its evidence references."""
        places = json.loads(PLACES_MANIFEST.read_text())
        backup = places["operations"]["backup"]
        self.assertEqual(backup["status"], "current")
        self.assertTrue(backup.get("note"))
        names = [d["name"] for d in backup["detail"]]
        self.assertEqual(len(names), len(set(names)), f"duplicated detail names: {names}")
        self.assertIn("2332a26e", backup["note"])
        self.assertIn("places-backup-to-pi", backup["note"])
        self.assertIn("Still open:", backup["note"])
        self.assertIn("no production restore has run", backup["note"])
        # the prod store is recorded with the app-consistent snapshot set
        # (not a live WAL file copy) and disposable flags on the gaps
        coverage = {item["name"]: item for item in backup["coverage"]}
        db_item = coverage["prod consistent snapshot"]
        self.assertEqual(db_item["status"], "current")
        self.assertEqual(db_item["include"], ["/app-snapshot.db"])
        self.assertFalse(db_item["disposable"])
        self.assertIn("integrity_check", db_item["note"])
        self.assertTrue(db_item.get("evidence"))
        self.assertIn("places_places-data", db_item["store"])
        self.assertIn("/places-data", db_item["store"])
        self.assertFalse(coverage["OpenBao KV places sub-secrets"]["disposable"])
        self.assertEqual(coverage["OpenBao KV places sub-secrets"]["status"], "gap")
        self.assertTrue(coverage["preprod volume"]["disposable"])
        self.assertEqual(coverage["preprod volume"]["status"], "gap")
        self.assertTrue(coverage["dev database"]["disposable"])
        self.assertEqual(coverage["dev database"]["status"], "gap")
        for item in backup["coverage"]:
            if item["status"] == "gap":
                self.assertTrue(item.get("note"), f"gap coverage {item['name']!r} needs a note")
        # schedule, retention and restore are recorded as current with the
        # coordinator-reviewed evidence; the owner kept 03:15 (no 03:40 move)
        schedule = backup["schedule"]
        self.assertEqual(schedule["status"], "current")
        self.assertEqual(schedule["name"], "places-backup-to-pi")
        self.assertEqual(schedule["cron"], "15 03 * * *")
        self.assertEqual(schedule["timezone"], "Europe/Paris")
        self.assertTrue(schedule.get("evidence"))
        self.assertIn("NOT realigned to the santa 03:40 slot", schedule["note"])
        self.assertIn("zerobyte-admin", schedule["note"])
        self.assertIn("revocation pending", schedule["note"])
        self.assertEqual(backup["retention"]["status"], "current")
        self.assertIn("keepLast 10", backup["retention"]["policy"])
        self.assertIn("maxRetries 2", backup["retention"]["retries"])
        self.assertIn("schedule id 5", backup["retention"]["retries"])
        self.assertTrue(backup["retention"].get("evidence"))
        restore = backup["restore"]
        self.assertEqual(restore["status"], "current")
        self.assertTrue(restore["rehearsed"])
        self.assertTrue(restore.get("runbook"))
        self.assertTrue(restore.get("evidence"))
        self.assertIn("2332a26e", restore["note"])
        self.assertIn("restic/pr-b", restore["note"])
        self.assertIn("scratch rehearsal passed", restore["note"])
        self.assertIn("no production restore has run", restore["note"])
        # detail items: placement (no migration needed), the live endpoint,
        # the webhook origin, the public-path block, zerobyte coverage,
        # first snapshot evidence, alerting, the management model and the
        # honest still-open gaps
        detail = {d["name"]: d for d in backup["detail"]}
        placement = detail["placement"]
        self.assertEqual(placement["status"], "current")
        self.assertIn("places_places-data", placement["note"])
        self.assertIn("no migration was needed", placement["note"])
        consistency = detail["consistency method"]
        self.assertEqual(consistency["status"], "current")
        self.assertIn("PR #78, merged c07cb527c32ee2add495c7806eaa4fa83d17a1e5", consistency["note"])
        self.assertIn("secret/places/prod/backup", consistency["note"])
        self.assertIn("bytes 1253376", consistency["note"])
        origin = detail["webhook origin"]
        self.assertEqual(origin["status"], "current")
        self.assertIn("http://places:5173/api/v1/backup/snapshot", origin["note"])
        self.assertIn("docker inspect", origin["note"])
        public_block = detail["public-path block (deployments PR #24)"]
        self.assertEqual(public_block["status"], "current")
        self.assertIn("7844dc877619f7362965f118fda0a98a8f4b5ef7", public_block["note"])
        self.assertIn(":8092", public_block["note"])
        self.assertIn(":8093", public_block["note"])
        zerobyte = detail["zerobyte coverage"]
        self.assertEqual(zerobyte["status"], "current")
        self.assertIn("excludePatterns [/app.db, /app.db-wal, /app.db-shm]", zerobyte["note"])
        self.assertIn("http://places:5173/api/v1/backup/snapshot", zerobyte["note"])
        self.assertIn("3aK6wQXS", zerobyte["note"])
        self.assertEqual(detail["first snapshot evidence"]["status"], "current")
        self.assertIn("2332a26e", detail["first snapshot evidence"]["note"])
        self.assertIn("1,253,376 bytes", detail["first snapshot evidence"]["note"])
        alerting = detail["notification alerting"]
        self.assertEqual(alerting["status"], "current")
        self.assertIn("schedule 5", alerting["note"])
        self.assertIn("notifyOnWarning=true, notifyOnFailure=true", alerting["note"])
        self.assertIn("notifyOnSuccess=false", alerting["note"])
        self.assertEqual(detail["management model"]["status"], "current")
        self.assertIn("UI/API-managed", detail["management model"]["note"])
        self.assertIn("WEBHOOK_ALLOWED_ORIGINS", detail["management model"]["note"])
        # the still-open items stay open exactly as decided: the schedule
        # reliability gap (updated with the 2026-12-20 Pi rest-server outage),
        # the disposable preprod/dev tiers and the pending key revocation
        reliability = detail["schedule reliability"]
        self.assertEqual(reliability["status"], "gap")
        self.assertIn("five of the previous six nights failed", reliability["note"])
        self.assertIn("192.168.1.121:8000", reliability["note"])
        self.assertIn("shared reliability risk for all 8 schedules", reliability["note"])
        self.assertEqual(detail["preprod and dev data"]["status"], "gap")
        self.assertIn("disposable by design", detail["preprod and dev data"]["note"])
        self.assertEqual(detail["credential cleanup"]["status"], "gap")
        self.assertIn("pending owner action", detail["credential cleanup"]["note"])
        self.assertIn("not a backup-coverage gap", detail["credential cleanup"]["note"])
        # the honest state satisfies every evidence rule the validator applies
        errors = []
        validator.semantic_checks(places, errors)
        self.assertEqual(errors, [])

    def test_backup_current_claims_require_evidence(self):
        """The evidence invariants: a 'current' schedule needs its verified
        cron AND name, a 'current' retention its verified policy, a 'current'
        restore rehearsed=true, a 'current' coverage item its verified store
        and include set, and rehearsed=true requires recorded rehearsal
        evidence. A fully evidenced current block passes."""
        base = json.loads((FIXTURES_VALID / "minimal.json").read_text())

        def with_backup(backup):
            manifest = json.loads(json.dumps(base))
            manifest["operations"] = {"backup": backup}
            errors = []
            validator.semantic_checks(manifest, errors)
            return errors

        def expect_rule(backup, substring):
            errors = with_backup(backup)
            self.assertTrue(
                any(substring in message for _, message in errors),
                f"expected {substring!r} in {[m for _, m in errors]}",
            )

        expect_rule(
            {"status": "gap", "note": "n", "schedule": {"status": "current", "cron": "40 03 * * *"}},
            "a 'current' backup schedule must record its verified schedule name",
        )
        expect_rule(
            {"status": "gap", "note": "n", "retention": {"status": "current"}},
            "a 'current' backup retention must record the verified policy",
        )
        expect_rule(
            {"status": "gap", "note": "n", "restore": {"status": "current", "rehearsed": False}},
            "a 'current' restore claim requires rehearsal evidence",
        )
        expect_rule(
            {"status": "gap", "note": "n", "restore": {"status": "planned", "rehearsed": True}},
            "rehearsed: true requires rehearsal evidence references",
        )
        expect_rule(
            {"status": "current", "note": "n",
             "coverage": [{"name": "db", "status": "current"}]},
            "a 'current' backup coverage item must record its verified store and include set",
        )
        # every current claim also needs its evidence references
        evidence = [{
            "repository": "nyancol/example-app",
            "path": "backup-verification/2026-12-20.md",
            "note": "verification record",
        }]
        expect_rule(
            {"status": "gap", "note": "n",
             "schedule": {"status": "current", "cron": "40 03 * * *", "name": "example-backup-to-pi"}},
            "a 'current' backup schedule must record evidence references",
        )
        expect_rule(
            {"status": "gap", "note": "n",
             "retention": {"status": "current", "policy": "keep last 10"}},
            "a 'current' backup retention must record evidence references",
        )
        expect_rule(
            {"status": "current", "note": "n",
             "coverage": [{
                 "name": "db", "status": "current",
                 "store": "docker volume example-data", "include": ["/app-backup.db"],
             }]},
            "a 'current' backup coverage item must record evidence references",
        )
        # the positive case: a fully evidenced current backup block passes
        evidenced = json.loads((FIXTURES_VALID / "backup-evidenced.json").read_text())
        self.assertEqual(errors_for(FIXTURES_VALID / "backup-evidenced.json"), [])
        self.assertEqual(with_backup(evidenced["operations"]["backup"]), [])

    def test_backup_cron_values_are_five_field_expressions(self):
        """Recorded cron values must be five-field cron expressions (shape
        only), and the real manifests' proposed santa schedule passes."""
        cron = json.loads(REAL_MANIFEST.read_text())["operations"]["backup"]["schedule"]["cron"]
        self.assertEqual(len(cron.split()), 5)
        for good in ("40 03 * * *", "0 2 * * 0", "*/15 * * * *", "15 03 1,15 * *", "30 4 * * 1-5"):
            self.assertEqual(len(good.split()), 5)
            for field in good.split():
                self.assertTrue(
                    validator._CRON_FULL.fullmatch(field),
                    f"{field!r} should match the cron field pattern",
                )
        for bad in ("nightly at 03:40", "15 03 * *", "0 0 0 0 0 0", "40 03 * * * extra"):
            manifest = json.loads(
                (FIXTURES_INVALID / "backup-cron-bad.json").read_text()
            )
            manifest["operations"]["backup"]["schedule"]["cron"] = bad
            errors = []
            validator.semantic_checks(manifest, errors)
            self.assertTrue(
                any("not a five-field cron expression" in message for _, message in errors),
                f"{bad!r} should be rejected",
            )

    def test_exposure_route_rules(self):
        """The exposure rules: hostnames end with .patates.club, targets are
        http://caddy:<port> (port 1-65535), unknown tiers are rejected, gap
        routes explain themselves, and a 'current' route requires evidence
        references that each record their verification date. Planned routes
        need no evidence; fully evidenced current routes pass."""
        base = json.loads((FIXTURES_VALID / "minimal.json").read_text())

        def with_exposure(exposure):
            manifest = json.loads(json.dumps(base))
            manifest["operations"] = {"exposure": exposure}
            errors = []
            validator.semantic_checks(manifest, errors)
            return errors

        def expect_rule(exposure, substring):
            errors = with_exposure(exposure)
            self.assertTrue(
                any(substring in message for _, message in errors),
                f"expected {substring!r} in {[m for _, m in errors]}",
            )

        def route(**overrides):
            item = {
                "hostname": "example-app.patates.club",
                "target": "http://caddy:8080",
                "status": "planned",
            }
            item.update(overrides)
            return item

        # a planned route carries no evidence and passes
        self.assertEqual(with_exposure({"prod": {"status": "planned", "routes": [route()]}}), [])
        # canonical tiers only (preprod is the test tier, staging is not one)
        expect_rule(
            {"staging": {"status": "planned", "routes": [route()]}},
            "unknown exposure tier 'staging' (canonical: dev, preprod, prod)",
        )
        # the hostname zone
        expect_rule(
            {"prod": {"status": "planned", "routes": [route(hostname="example-app.example.com")]}},
            "must end with '.patates.club'",
        )
        # the target is the ReverseProxy Caddy listener
        expect_rule(
            {"prod": {"status": "planned", "routes": [route(target="http://example-app:3000")]}},
            "must be http://caddy:<port>",
        )
        expect_rule(
            {"prod": {"status": "planned", "routes": [route(target="https://caddy:8080")]}},
            "must be http://caddy:<port>",
        )
        # the port is checked for range, not only shape
        expect_rule(
            {"prod": {"status": "planned", "routes": [route(target="http://caddy:99999")]}},
            "is outside the valid range 1-65535",
        )
        expect_rule(
            {"prod": {"status": "planned", "routes": [route(target="http://caddy:0")]}},
            "is outside the valid range 1-65535",
        )
        # a current route carries dated evidence references
        expect_rule(
            {"prod": {"status": "current", "routes": [route(status="current")]}},
            "a 'current' exposure route must record evidence references",
        )
        expect_rule(
            {"prod": {"status": "current", "routes": [route(
                status="current",
                evidence=[{"repository": "nyancol/example-app", "path": "docs/route-verification.md"}],
            )]}},
            "must carry a verification date",
        )
        # every evidence entry cites a source: a repository record or a
        # live read (the verification.sources vocabulary)
        expect_rule(
            {"prod": {"status": "planned", "routes": [route(
                evidence=[{"verified": "2026-12-20", "note": "undated promise"}],
            )]}},
            "must cite a source",
        )
        expect_rule(
            {"prod": {"status": "planned", "routes": [route(
                evidence=[{"repository": "nyancol/example-app", "verified": "2026-12-20"}],
            )]}},
            "must carry both 'repository' and 'path'",
        )
        expect_rule(
            {"prod": {"status": "planned", "routes": [route(
                evidence=[{"kind": "endpoint", "verified": "2026-12-20"}],
            )]}},
            "must carry a 'label'",
        )
        # the generic gap rule reaches into exposure routes
        expect_rule(
            {"prod": {"status": "planned", "routes": [route(status="gap")]}},
            "status 'gap' requires a 'note'",
        )
        # the positive cases: the planned and the evidenced-current fixtures
        self.assertEqual(errors_for(FIXTURES_VALID / "exposure-planned.json"), [])
        self.assertEqual(errors_for(FIXTURES_VALID / "exposure-current-evidenced.json"), [])

    def test_exposure_hostname_uniqueness(self):
        """A public hostname must be unique within the manifest and across
        ALL app manifests in the repository — a hostname points at exactly
        one target."""
        base = json.loads((FIXTURES_VALID / "minimal.json").read_text())

        def with_exposure(exposure, path=None):
            manifest = json.loads(json.dumps(base))
            manifest["operations"] = {"exposure": exposure}
            errors = []
            validator.semantic_checks(manifest, errors)
            validator.cross_manifest_checks(
                manifest, path or (FIXTURES_VALID / "minimal.json"), errors
            )
            return errors

        def route():
            return {
                "hostname": "example-app.patates.club",
                "target": "http://caddy:8080",
                "status": "planned",
            }

        # the same hostname twice in one manifest (across tiers) is rejected
        errors = with_exposure({
            "prod": {"status": "planned", "routes": [route()]},
            "preprod": {"status": "planned", "routes": [route()]},
        })
        self.assertTrue(
            any("is already recorded in this manifest" in message for _, message in errors),
            errors,
        )
        # the real manifests' hostnames are mutually unique
        for manifest_path in REAL_MANIFESTS:
            with self.subTest(manifest=str(manifest_path.relative_to(REPO_ROOT))):
                errors = []
                validator.cross_manifest_checks(
                    validator.load_manifest(manifest_path), manifest_path, errors
                )
                self.assertEqual(errors, [])
        # a hostname colliding with a real app manifest is rejected by the
        # cross-manifest rule
        errors = errors_for(FIXTURES_INVALID / "exposure-cross-manifest-duplicate.json")
        self.assertTrue(
            any(
                "is already recorded in apps/santa/app.json" in message
                and "unique across all app manifests" in message
                for _, message in errors
            ),
            errors,
        )

    def test_places_dev_records_boot_gap(self):
        """A non-booting development environment must not be presented as
        current/healthy: the dev tier and its deployment are a gap because the
        with-places-dev launcher exports empty FEEDBACK_GITHUB_* values (the
        github-app sub-secret is absent from the dev KV) while the app config
        hard-requires all four unconditionally — the AppRole's own provisioned
        facts stay separate and current."""
        places = json.loads(PLACES_MANIFEST.read_text())
        dev = places["environments"]["dev"]
        self.assertEqual(dev["status"], "gap", "dev tier must be a gap, not current")
        self.assertTrue(dev.get("note"), "a gap environment must carry a note")
        self.assertEqual(
            dev["deployment"]["status"],
            "gap",
            "the dev deployment must be a gap, not current",
        )
        self.assertTrue(dev["deployment"].get("note"))
        self.assertEqual(
            dev["identity"]["openbao"]["status"],
            "current",
            "the places-dev AppRole is provisioned and live-verified; the boot "
            "problem is the app config contract, not the identity",
        )
        self.assertEqual(dev["identity"]["openbao"]["provisioning_state"], "provisioned")
        sources = {s["name"]: s for s in dev["secrets"]["openbao"]["sources"]}
        github_app = sources.get("github-app")
        self.assertIsNotNone(github_app, "the dev github-app source must be recorded")
        self.assertEqual(github_app["status"], "gap")
        self.assertEqual(
            github_app["fields"],
            ["app_id", "private_key", "installation_id", "repo"],
        )
        self.assertTrue(
            github_app.get("note"),
            "the dev github-app gap must explain the missing sub-secret and the boot failure",
        )
        # the same validator that accepted this state must still reject a
        # places manifest whose gap nodes carry no explanation
        errors = []
        validator.semantic_checks(places, errors)
        self.assertEqual(errors, [])


class TemplateTests(unittest.TestCase):
    """The node-hello template ships a worked example manifest and the app
    payload that instantiates into new apps; both must keep satisfying the
    repository's own rules: the example manifest validates with the same
    schema and semantic checks as the real manifests, the payload carries no
    secret-like values, the scaffolder produces a validating manifest, and —
    when Node is available — the template's own smoke suite still passes."""

    def test_template_manifest_validates(self):
        self.assertEqual(errors_for(TEMPLATE_MANIFEST), [])

    def test_template_is_not_a_registered_application(self):
        # apps/ stays pinned to exactly the three reference manifests; the
        # template manifest lives under templates/, not apps/.
        manifests = sorted(APPS_DIR.glob("*/app.json"))
        self.assertEqual(
            [path.parent.name for path in manifests],
            ["brick", "places", "santa"],
        )

    def test_template_payload_files_exist(self):
        required = [
            "package.json",
            "server.mjs",
            "lib/log.mjs",
            "lib/config.mjs",
            "lib/db.mjs",
            "lib/oidc.mjs",
            "lib/backup.mjs",
            "docker/prod-entrypoint.mjs",
            "Dockerfile",
            "compose.yaml",
            ".env.example",
            ".gitignore",
            ".dockerignore",
            ".github/workflows/ci.yml",
            "test/smoke.test.mjs",
            "README.md",
            ".agents/skills/ops/SKILL.md",
            ".agents/skills/dev-env/SKILL.md",
            ".agents/skills/ops-data/SKILL.md",
            ".agents/skills/ops-observe/SKILL.md",
            ".agents/skills/ops-preview/SKILL.md",
            ".agents/skills/ops-incident/SKILL.md",
            ".agents/skills/ops-runner/SKILL.md",
            ".agents/skills/ops-ship/SKILL.md",
        ]
        for relative in required:
            self.assertTrue((TEMPLATE_PAYLOAD / relative).is_file(), f"missing: {relative}")

    def test_template_payload_carries_no_secret_like_values(self):
        """The validator's own secret scan, applied to every payload file
        except the test suite: test code carries obviously-dummy values by
        design (the same posture as tests/fixtures in this repository), and
        the manifest-oriented credential regex cannot distinguish a dummy
        literal from an identifier in code."""
        offenders = []
        for path in sorted(TEMPLATE_PAYLOAD.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(REPO_ROOT)
            if "test" in relative.parts and path.suffix == ".mjs":
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            for label, pattern in validator.SECRET_PATTERNS:
                if pattern.search(text):
                    offenders.append(
                        f"{relative}: secret-like value detected ({label})"
                    )
        self.assertEqual(offenders, [])

    def test_env_example_carries_placeholders_only(self):
        """Secret-bearing variables must stay empty in the committed contract;
        only structural (non-secret) values may be filled in."""
        secret_key = re.compile(r"SECRET|TOKEN|PASSWORD|PASSWD|PRIVATE_KEY|API_KEY|SECRET_ID", re.IGNORECASE)
        seen_secret_vars = 0
        for line in (TEMPLATE_PAYLOAD / ".env.example").read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            match = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)=(.*)", stripped)
            self.assertIsNotNone(match, f"not a KEY=VALUE line: {stripped!r}")
            name, value = match.group(1), match.group(2)
            if secret_key.search(name):
                seen_secret_vars += 1
                self.assertEqual(value, "", f"secret-bearing {name} must stay empty in .env.example")
        self.assertGreaterEqual(seen_secret_vars, 3, "the contract should list its secret-bearing variables")

    def test_scaffolder_produces_a_valid_manifest(self):
        with tempfile.TemporaryDirectory(prefix="app-factory-scaffold-") as tmp:
            factory = Path(tmp) / "factory"
            (factory / "apps").mkdir(parents=True)
            shutil.copytree(REPO_ROOT / "schemas", factory / "schemas")
            target = Path(tmp) / "newapp"
            env = dict(os.environ)
            env["APP_FACTORY_ROOT"] = str(factory)
            result = subprocess.run(
                ["bash", str(SCAFFOLDER), "demo-app", str(target)],
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue((target / "server.mjs").is_file(), "payload copied")
            self.assertTrue((target / ".github" / "workflows" / "ci.yml").is_file())
            manifest_path = factory / "apps" / "demo-app" / "app.json"
            self.assertTrue(manifest_path.is_file(), "manifest written into the factory checkout")
            generated = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(generated["application"]["slug"], "demo-app")
            self.assertEqual(
                generated["$schema"], "../../../schemas/app-manifest.schema.json"
            )
            self.assertEqual(errors_for(manifest_path), [])
            # the placeholder must not leak into the instantiated app — every
            # 'hello' outside the protected template name is replaced
            for path in sorted(target.rglob("*")):
                if not path.is_file():
                    continue
                text = path.read_text(encoding="utf-8", errors="replace").replace(
                    "node-hello", ""
                )
                self.assertNotIn(
                    "hello",
                    text.lower(),
                    f"placeholder leaked into {path.relative_to(target)}",
                )

    def test_template_smoke_suite_passes(self):
        """The smoke contract the onboarding checklist relies on: healthz
        200, backup endpoint 401/403 without a token and 200 with one."""
        if shutil.which("node") is None:
            self.skipTest("node not installed (the template suite needs Node)")
        result = subprocess.run(
            ["node", "--test"],
            cwd=TEMPLATE_PAYLOAD,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        self.assertEqual(
            result.returncode, 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
        # healthz and the full 401/403/200 backup contract must be exercised
        for marker in ("healthz answers 200", "no auth is 401", "wrong bearer token is 403"):
            self.assertIn(marker, result.stdout, f"smoke suite must cover: {marker}")


class SchemaTests(unittest.TestCase):
    def test_schema_shape(self):
        schema = load_schema()
        self.assertEqual(schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
        self.assertIn("$defs", schema)
        self.assertEqual(schema["properties"]["manifest_version"]["const"], 1)
        environments = schema["$defs"]["environments"]
        self.assertEqual(set(environments["properties"].keys()), {"dev", "preprod", "prod"})
        self.assertFalse(environments["additionalProperties"])

    def test_every_local_ref_resolves(self):
        schema = load_schema()

        def walk(node):
            if isinstance(node, dict):
                if "$ref" in node:
                    ref = node["$ref"]
                    self.assertTrue(ref.startswith("#/$defs/"), f"non-local ref {ref}")
                    target = schema
                    for part in ref[2:].split("/"):
                        self.assertIn(part, target, f"broken $ref {ref}")
                        target = target[part]
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)

        walk(schema)

    def test_status_vocabulary(self):
        schema = load_schema()
        self.assertEqual(schema["$defs"]["status"]["enum"], ["current", "planned", "gap"])

    def test_exposure_schema_shape(self):
        schema = load_schema()
        self.assertIn("exposure", schema["$defs"]["operations"]["properties"])
        exposure = schema["$defs"]["exposure"]
        self.assertEqual(set(exposure["properties"].keys()), {"dev", "preprod", "prod"})
        self.assertFalse(exposure["additionalProperties"])
        tier = schema["$defs"]["exposure_tier"]
        self.assertEqual(tier["required"], ["status"])
        route = schema["$defs"]["exposure_route"]
        self.assertEqual(route["required"], ["hostname", "target", "status"])
        self.assertEqual(route["properties"]["target"]["pattern"], "^http://caddy:[0-9]{1,5}$")
        evidence = schema["$defs"]["exposure_evidence"]
        self.assertEqual(evidence["required"], ["verified"])
        self.assertEqual(
            evidence["properties"]["verified"]["pattern"], "^[0-9]{4}-[0-9]{2}-[0-9]{2}$"
        )
        self.assertEqual(
            evidence["properties"]["kind"]["enum"],
            schema["$defs"]["verification"]["properties"]["sources"]["items"]["properties"]["kind"]["enum"],
        )


class ReferenceImplementationCrossCheck(unittest.TestCase):
    """Active only when the optional jsonschema package is available."""

    def setUp(self):
        try:
            import jsonschema  # noqa: F401
        except ImportError:
            self.skipTest("jsonschema not installed (optional cross-check)")

    def test_schema_is_valid_draft_2020_12(self):
        from jsonschema import Draft202012Validator

        Draft202012Validator.check_schema(load_schema())

    def test_manifests_match_reference_validator(self):
        from jsonschema import Draft202012Validator

        validator_ref = Draft202012Validator(load_schema())
        self.assertTrue(validator_ref.is_valid(json.loads(REAL_MANIFEST.read_text())))
        self.assertTrue(validator_ref.is_valid(json.loads((FIXTURES_VALID / "minimal.json").read_text())))
        for name in EXPECTED_FAILURES:
            instance = json.loads((FIXTURES_INVALID / name).read_text())
            schema_errors = [e.message for e in validator_ref.iter_errors(instance)]
            self.assertTrue(schema_errors or _semantic_only_failure(instance, name))


def _semantic_only_failure(instance, name):
    """Fixtures that only violate app-factory semantic rules pass pure schema validation."""
    errors = []
    validator.semantic_checks(instance, errors)
    validator.cross_manifest_checks(instance, FIXTURES_INVALID / name, errors)
    return bool(errors)


if __name__ == "__main__":
    unittest.main(verbosity=2)
