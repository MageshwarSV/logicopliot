#!/usr/bin/env bash
# Design system check (docs/knowledge/design/design-system.md, team Rule 4).
#
#   design-check.sh [git-range]   check only the lines ADDED in that range (default origin/main..HEAD)
#   design-check.sh --all         count what is left in the whole frontend (the old debt)
#
# A WARNING tool - it never fails a build or a deploy. deploy.sh runs it on the incoming commits.
# Printed forms (e-docket, docket forms, bond documents) copy the customer's paper and are skipped.
set -u
cd "$(git rev-parse --show-toplevel)" || exit 0
SRC="logicopilot/frontend/src"
SKIP='EDocketPage|DocketForms|BondDocumentsPage|DesignSystemPage|components/ui/'

# rule<TAB>regex<TAB>advice
RULES=$'hex colour	\\[#[0-9a-fA-F]{3,8}\\]	use a token (brand, cyan, accent, ink, status colours), not a hex code\nold main colour	\\b(indigo|sky|fuchsia)-[0-9]{2,3}\\b	use brand (primary) / cyan (secondary) / accent (highlight)\ndark mode class	\\bdark:	light mode only - leave dark: out\nhand-drawn icon	<svg	use a Lucide icon (lucide-react)\nold icon set	components/ui/icons"	use a Lucide icon (lucide-react)\nhand-styled button	<button[^>]*bg-(brand|slate|emerald|rose|amber|violet)-[56]00	use ui/Button\nhand-built table	<table	use ui/DataTable'

if [ "${1:-}" = "--all" ]; then
  echo "Design system debt in $SRC (whole files, printed forms skipped):"
  echo "$RULES" | while IFS=$'\t' read -r name re advice; do
    n=$(find "$SRC" -name '*.tsx' | grep -vE "$SKIP" | xargs grep -Eo "$re" 2>/dev/null | wc -l | tr -d ' ')
    printf "  %-20s %6s   (%s)\n" "$name" "$n" "$advice"
  done
  exit 0
fi

RANGE="${1:-origin/main..HEAD}"
OUT=""
FILES=$(git diff --name-only "$RANGE" -- "$SRC" 2>/dev/null | grep -E '\.tsx?$' | grep -vE "$SKIP")
for f in $FILES; do
  ADDED=$(git diff -U0 "$RANGE" -- "$f" | grep -E '^\+[^+]' | cut -c2-)
  [ -z "$ADDED" ] && continue
  while IFS=$'\t' read -r name re advice; do
    n=$(printf '%s\n' "$ADDED" | grep -cE "$re")
    [ "$n" -gt 0 ] && OUT="$OUT
     ${f#logicopilot/frontend/src/}: $n x $name - $advice"
  done <<< "$RULES"
done
if [ -n "$OUT" ]; then
  echo "design: new lines that break the design system (warning only)$OUT"
  echo "     rule book: logicopilot/docs/knowledge/design/design-system.md"
else
  echo "design: no new design-system warnings"
fi
exit 0
