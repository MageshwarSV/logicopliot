#!/usr/bin/env bash
# Makes the zip for one version (the number in manifest.json). Publishes nothing.
#   ./release.sh [folder to put it in]
set -euo pipefail
cd "$(dirname "$0")"
node selftest.js
v=$(node -p 'require("./manifest.json").version')
out=${1:-$(mktemp -d)}
work=$(mktemp -d); mkdir -p "$work/Cargora AI" "$out"
cp -R manifest.json background.js content.js sidepanel.html sidepanel.css sidepanel.js page.html page.css page.js lib icons "$work/Cargora AI/"
find "$work" -name .DS_Store -delete
rm -f "$out/Cargora-AI-$v.zip"
(cd "$work" && zip -qr "$out/Cargora-AI-$v.zip" "Cargora AI")
# The Chrome Web Store wants manifest.json at the top of the zip, not in a folder.
rm -f "$out/Cargora-AI-$v-chrome-store.zip"
(cd "$work/Cargora AI" && zip -qr "$out/Cargora-AI-$v-chrome-store.zip" .)
rm -r "$work"
echo "$out/Cargora-AI-$v-chrome-store.zip (Chrome Web Store)"
echo "$out/Cargora-AI-$v.zip"
echo "Publish it as tag v$v - see README.md"
