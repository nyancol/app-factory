#!/usr/bin/env bash
# new-app.sh — instantiate the app-factory node-hello template.
#
#   bash templates/node-hello/new-app.sh <slug> [target-dir] [display-name]
#
# What it does (least effort, two artifacts):
#   1. Copies the app payload (templates/node-hello/app/) to the target
#      directory — a fresh application repository checkout — substituting
#      the placeholder name: `hello` -> <slug>, `Hello` -> <display-name>.
#      The payload includes the base agent-skills set
#      (.agents/skills/*/SKILL.md — the ops runbooks every factory app is
#      born with), which land in the new repo with the placeholder
#      substituted and must be specialized to the app during onboarding.
#      Default target: ~/Documents/<slug>; refuses to overwrite.
#   2. Writes the app-factory manifest for the new app to
#      apps/<slug>/app.json in the app-factory checkout that contains this
#      template (auto-detected; override the destination checkout with
#      APP_FACTORY_ROOT=<path>). Refuses to overwrite an existing manifest.
#   3. Initializes the target as a git repository (main) with an initial
#      commit, and prints the exact next steps.
#
# Then follow templates/node-hello/ONBOARDING.md — the full factory flow
# (identity, secrets, backup job, exposure, deploy, day-2 duties).
set -euo pipefail

SLUG="${1:-}"
TARGET="${2:-}"
DISPLAY="${3:-}"

usage() {
  echo "usage: new-app.sh <slug> [target-dir] [display-name]" >&2
  echo "  slug          lowercase app identifier, used in KV prefixes, role names, hostnames" >&2
  echo "  target-dir    where the new app checkout is created (default: ~/Documents/<slug>)" >&2
  echo "  display-name  human-readable app name (default: slug with dashes as spaces)" >&2
  exit 2
}

[ -n "$SLUG" ] || usage
case "$SLUG" in
  *[!a-z0-9-]*|"") echo "error: slug must be lowercase letters, digits and dashes" >&2; exit 2 ;;
  -*) echo "error: slug must not start with a dash" >&2; exit 2 ;;
esac
case "$SLUG" in
  santa|brick|places|hello)
    echo "error: '$SLUG' collides with an existing/placeholder app slug" >&2; exit 2 ;;
esac
if [ -z "$DISPLAY" ]; then
  DISPLAY="$(echo "$SLUG" | sed -e 's/-/ /g' -e 's/\b\(.\)/\u\1/')"
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PAYLOAD="$SCRIPT_DIR/app"
TEMPLATE_MANIFEST="$SCRIPT_DIR/app.json"
[ -d "$PAYLOAD" ] || { echo "error: template payload not found at $PAYLOAD" >&2; exit 2; }
[ -f "$TEMPLATE_MANIFEST" ] || { echo "error: template manifest not found at $TEMPLATE_MANIFEST" >&2; exit 2; }

TARGET="${TARGET:-$HOME/Documents/$SLUG}"
if [ -e "$TARGET" ]; then
  echo "error: target already exists: $TARGET (refusing to overwrite)" >&2
  exit 2
fi

# sed replacement that is safe for arbitrary replacement text. The fixed
# template name (node-hello) is protected behind a sentinel: it names this
# template's own location in app-factory and must survive instantiation.
apply() {
  # shellcheck disable=SC1001
  sed -e "s|node-hello|%%NODE-HELLO-TEMPLATE%%|g" \
      -e "s|hello|$(printf '%s' "$SLUG" | sed -e 's/[&\\/|]/\\&/g')|g" \
      -e "s|Hello|$(printf '%s' "$DISPLAY" | sed -e 's/[&\\/|]/\\&/g')|g" \
      -e "s|%%NODE-HELLO-TEMPLATE%%|node-hello|g" "$1"
}

echo "==> creating $TARGET from the node-hello template"
mkdir -p "$TARGET"
( cd "$PAYLOAD" && find . -type f -print ) | while read -r relative; do
  dest="$TARGET/${relative#./}"
  mkdir -p "$(dirname "$dest")"
  apply "$PAYLOAD/$relative" > "$dest"
  chmod 644 "$dest"
done
# Preserve executable bits in case the payload grows a script.
( cd "$PAYLOAD" && find . -type f -perm -u+x -print ) | while read -r relative; do
  chmod u+x "$TARGET/${relative#./}" 2>/dev/null || true
done

# The manifest is app-factory content, not app-repo content: write it into
# the app-factory checkout (auto-detected from this script's location, or
# overridden via APP_FACTORY_ROOT), never into the new app repository.
FACTORY_ROOT="${APP_FACTORY_ROOT:-}"
if [ -z "$FACTORY_ROOT" ]; then
  candidate="$(cd "$SCRIPT_DIR/../.." && pwd)"
  if [ -d "$candidate/apps" ] && [ -f "$candidate/schemas/app-manifest.schema.json" ]; then
    FACTORY_ROOT="$candidate"
  fi
fi
MANIFEST_PATH=""
if [ -n "$FACTORY_ROOT" ]; then
  MANIFEST_PATH="$FACTORY_ROOT/apps/$SLUG/app.json"
  if [ -e "$MANIFEST_PATH" ]; then
    echo "warning: $MANIFEST_PATH already exists — left untouched" >&2
    MANIFEST_PATH=""
  else
    mkdir -p "$FACTORY_ROOT/apps/$SLUG"
    apply "$TEMPLATE_MANIFEST" > "$MANIFEST_PATH"
    # $schema lives two levels up in the template but three in apps/<slug>/.
    sed -i 's|"\$schema": "\.\./\.\./schemas/|"$schema": "../../../schemas/|' "$MANIFEST_PATH"
  fi
else
  echo "warning: app-factory checkout not found — copy $TEMPLATE_MANIFEST to apps/$SLUG/app.json yourself (fix the \$schema path to ../../../schemas/)" >&2
fi

if command -v git >/dev/null 2>&1; then
  ( cd "$TARGET" && git init -q -b main && git add -A && git commit -q \
    -m "chore: bootstrap from the app-factory node-hello template" ) \
    && echo "==> git repository initialized (main, initial commit)"
else
  echo "warning: git not found — initialize $TARGET yourself" >&2
fi

echo ""
echo "==> done. Created:"
echo "    app checkout:         $TARGET"
if [ -n "$MANIFEST_PATH" ]; then
  echo "    app-factory manifest: $MANIFEST_PATH"
fi
echo ""
echo "==> next steps:"
echo "    1. python3 tools/validate.py apps/$SLUG/app.json   # from the app-factory checkout"
echo "    2. cd $TARGET && node --test && npm start          # smoke + local run"
echo "    3. specialize $TARGET/.agents/skills/*/SKILL.md — the shipped"
echo "       ops runbooks still speak the 'hello' placeholder"
echo "    4. follow templates/node-hello/ONBOARDING.md for the full factory flow"
