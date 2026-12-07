#!/usr/bin/env bash
#
# Deploy LogicoPilot from git.
#
# Replaces the old routine of building a tar locally, uploading it, unpacking it
# over the live directory and restarting by hand. That routine is why two real
# fixes - the OpenAI rate-limit retry in llm.py and extraction.py - existed only
# on one server and nowhere else: an unpack writes files without recording
# anything, so there was no way to tell edited-here from not-yet-deployed.
#
# IN THE REPO on purpose. It used to live loose on the UAT box, next to a pile of
# deployNNN.sh/deployNNN.tar.gz leftovers from before git - and during the move to
# the new box it was dropped along with them, as more of the same debris. It was
# not: it is the only thing that checks for server-side edits before overwriting
# them. Three deploys were then done by hand, each one a chance to miss a step.
# Here it cannot be lost in the next migration, every box runs the same sequence,
# and a change to it gets read like any other change.
#
#   ./deploy.sh            deploy origin/main
#   ./deploy.sh --check    show what WOULD change, touch nothing
#   ./deploy.sh --force    discard server-side edits and deploy anyway
#
# Split over several servers (logicopilot/deploy/deploy-4.sh runs this on each), a server's own
# deploy.env can switch two steps off - both default ON, so a single-server box is unchanged:
#   RUN_MIGRATIONS=0   this server does not run alembic (only ONE server of a split should)
#   BACKEND_HOST=...   the backend listens on this IP, not 127.0.0.1 (health check)
#   BUILD_FRONTEND=0   this server serves no website (no frontend build, no frontend pm2 app)
# and one step that is OFF unless switched on:
#   RUN_WHATSAPP=1     this server runs the WhatsApp BI worker (logicopilot/whatsapp-worker/,
#                      pm2 app <prefix>-whatsapp). Needs REDIS_URL, WHATSAPP_WORKER_SECRET and
#                      WHATSAPP_BACKEND_URL in backend/.env.
#   RUN_TRACKING=1     this server runs the Container Tracking worker (logicopilot/tracking/backend/
#                      worker.py, pm2 app <prefix>-tracking). Needs TRACKING_DATABASE_URL and
#                      REDIS_URL in backend/.env, and Playwright Chromium (as the ERP robot).
#
set -euo pipefail

# Wherever this checkout happens to be, rather than a path baked in for one box.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP="$ROOT/logicopilot"
# Whatever branch this checkout is ON, not a hardcoded one. SIT tracks main and production
# tracks production, and a script that assumed main fetched the wrong branch on production and
# stopped at "Not possible to fast-forward" - correctly refusing, but only after looking like
# the deploy had broken. DEPLOY_BRANCH still overrides. A detached HEAD has no branch name, so
# that falls back to main rather than trying to merge a ref called "HEAD".
BRANCH="${DEPLOY_BRANCH:-$(git rev-parse --abbrev-ref HEAD 2>/dev/null)}"
if [ -z "$BRANCH" ] || [ "$BRANCH" = "HEAD" ]; then
  BRANCH=main
fi
# Per-checkout settings, if this checkout has any. A box that runs TWO instances (SIT and
# dev live side by side on .28) keeps each one's ports in its own deploy.env rather than
# relying on whoever types the command to remember them. Gitignored: it describes the box,
# not the code.
if [ -f "$ROOT/deploy.env" ]; then
  # shellcheck disable=SC1091
  . "$ROOT/deploy.env"
fi

# Same on UAT and SIT today. Overridable so a box that differs needs no edit here:
#   BACKEND_PORT=31299 ./deploy.sh
BACKEND_PORT="${BACKEND_PORT:-30299}"
FRONTEND_PORT="${FRONTEND_PORT:-30300}"
RUN_MIGRATIONS="${RUN_MIGRATIONS:-1}"
# Where the backend listens, for the health check. 127.0.0.1 everywhere except a split server
# whose backend listens on its private (WireGuard) IP, e.g. BACKEND_HOST=10.50.0.3 in deploy.env.
BACKEND_HOST="${BACKEND_HOST:-127.0.0.1}"
BUILD_FRONTEND="${BUILD_FRONTEND:-1}"
RUN_WHATSAPP="${RUN_WHATSAPP:-0}"
RUN_TRACKING="${RUN_TRACKING:-0}"

# Which pm2 apps THIS checkout owns. Derived from the checkout's own directory name, not
# hardcoded - /root/logicopilot gives logicopilot-backend/-frontend exactly as before, and
# /root/logicopilot-dev gives logicopilot-dev-backend/-frontend.
#
# They WERE hardcoded, and on 2026-11-12 that did the one thing a second instance must never
# do: run from /root/logicopilot-dev, it built dev's code and then restarted SIT's processes.
# Dev never picked up its own build, SIT took a restart nobody asked for, and the health check
# still said "backend OK on :30399" - because dev's backend was already up on that port, just
# not the thing that had been restarted. A deploy that reports success while bouncing the
# wrong instance is worse than one that fails outright.
APP_PREFIX="${APP_PREFIX:-$(basename "$ROOT")}"
BACKEND_APP="${BACKEND_APP:-$APP_PREFIX-backend}"
FRONTEND_APP="${FRONTEND_APP:-$APP_PREFIX-frontend}"
WHATSAPP_APP="${WHATSAPP_APP:-$APP_PREFIX-whatsapp}"
TRACKING_APP="${TRACKING_APP:-$APP_PREFIX-tracking}"
CHECK=${1:-}

cd "$ROOT"

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }

# The AI model this server's backend reads documents with - OPENAI_MODEL / VISION_ENGINE_MODEL as
# the backend itself resolves them (.env first, then the code default). A deploy must never change
# it by surprise: on 2026-11-22 a code-default change plus a .env without the two lines quietly
# put production back on gpt-5-mini after it had been tested on gpt-6-luna. Printed before and
# after, and a missing .env line is called out (the code default would decide).
ai_models() {
  (cd "$APP/backend" && PYTHONPATH=. ./venv/bin/python -W ignore -c \
    'from app.core.config import get_settings as g; s=g(); print(f"OPENAI_MODEL={s.openai_model} VISION_ENGINE_MODEL={s.vision_engine_model}")' \
    2>/dev/null | tail -n 1) || true
}
missing_model_lines() {
  local f="$APP/backend/.env" k out=""
  for k in OPENAI_MODEL VISION_ENGINE_MODEL; do
    grep -qE "^$k=" "$f" 2>/dev/null || out="$out $k"
  done
  echo "$out"
}
MODELS_BEFORE="$(ai_models)"

say "1/6  fetching origin/$BRANCH"
git fetch --quiet origin "$BRANCH"
echo "     remote is at: $(git log --oneline -1 "origin/$BRANCH")"
echo "     server is at: $(git log --oneline -1 HEAD 2>/dev/null || echo 'no HEAD yet')"

# Anything edited directly on the server and not committed. The whole point of
# moving to git is that this stops happening, but if it has happened the deploy
# must not silently overwrite it - that is exactly how the retry fix nearly went.
#
# Counted by CHANGED LINES, not by changed files. Every file here arrived by tar
# from a Windows machine and carries CRLF while the repo stores LF, so 175 files
# differ byte-for-byte with identical content - and --name-only lists them even
# when the diff itself comes back empty. numstat gives 0 added / 0 removed for
# those, which is the only reading that tells a real edit from a line ending.
DIRTY=$(git diff --ignore-cr-at-eol --ignore-all-space --numstat | awk '$1!=0 || $2!=0' | wc -l)
if [ "$DIRTY" -gt 0 ]; then
  say "!!  $DIRTY tracked file(s) were changed on the server and never committed"
  git diff --ignore-cr-at-eol --ignore-all-space --numstat | awk '$1!=0 || $2!=0' | head -20
  cat <<'WARN'

    These will be OVERWRITTEN by the deploy and lost.

    If they are real fixes, save them first:
        git diff > /root/server-changes-$(date +%F).patch

    Then send that patch to whoever maintains the repo, or commit and push it.
    Re-run with --force once you are sure they can go.
WARN
  [ "$CHECK" = "--force" ] || exit 1
fi

# Knowledge Hub team rule: application changes update docs/knowledge in the same commit.
# A WARNING only - it never stops a deploy. It lists the incoming commits that changed app
# code but no Knowledge Hub page, so the gap is seen at the moment the change goes live.
NODOCS=""
for c in $(git rev-list --no-merges "HEAD..origin/$BRANCH" 2>/dev/null); do
  FILES=$(git diff-tree --no-commit-id --name-only -r "$c")
  if echo "$FILES" | grep -qE "logicopilot/(backend/app|frontend/src)/" && ! echo "$FILES" | grep -q "logicopilot/docs/knowledge/"; then
    NODOCS="$NODOCS
       $(git log --format='%h %an: %s' -1 "$c" | cut -c1-110)"
  fi
done
if [ -n "$NODOCS" ]; then
  say "docs: these incoming commits changed the app but no Knowledge Hub page (warning only)$NODOCS"
  echo "     rule: logicopilot/docs/knowledge/admin/writing-docs.md"
fi

# Design system team rule (Rule 4): new screen code uses the tokens and shared components.
# A WARNING only - lists new lines in the incoming commits that break the design system.
if [ -x logicopilot/deploy/design-check.sh ] || [ -f logicopilot/deploy/design-check.sh ]; then
  DESIGN=$(bash logicopilot/deploy/design-check.sh "HEAD..origin/$BRANCH" 2>/dev/null)
  case "$DESIGN" in "design: new lines"*) say "$DESIGN" ;; esac
fi

if [ "$CHECK" = "--check" ]; then
  say "AI model now: ${MODELS_BEFORE:-unknown}"
  MISSING="$(missing_model_lines)"
  [ -n "$MISSING" ] && echo "     *** WARNING: .env has no line for:$MISSING - the code default decides, so a code change could switch the model"
  if git diff --name-only "HEAD..origin/$BRANCH" | grep -q "backend/app/core/config.py"; then
    echo "     note: config.py changes in this deploy - check the model defaults are unchanged"
  fi
  say "what WOULD change (nothing has been touched)"
  git diff --stat "HEAD..origin/$BRANCH" || true
  echo
  echo "     run without --check to apply"
  exit 0
fi

if [ "$CHECK" = "--force" ]; then
  say "2a/6  clearing the way (--force)"
  # --force used to skip only the WARNING, leaving the files in place - so the
  # merge below still refused, and the deploy stopped with a wall of git errors
  # after the operator had already confirmed they were happy to lose them.
  # Saying "these will be overwritten" and then not overwriting them is the
  # worst of both: it reads as destructive and achieves nothing.
  #
  # Tracked files go back to what the last pull left. Untracked files that the
  # incoming commit also contains are removed, because git refuses to write over
  # a file it does not know about - these are almost always a previous tar
  # deploy's leftovers, which is exactly what this is replacing.
  BACKUP="$ROOT/../logicopilot-preforce-$(date +%Y%m%d-%H%M%S).patch"
  git diff > "$BACKUP" 2>/dev/null || true
  echo "     what was there is saved at: $BACKUP"
  git checkout -- . 2>/dev/null || true
  git fetch --quiet origin "$BRANCH"
  git diff --name-only --diff-filter=A "HEAD..origin/$BRANCH" | while read -r f; do
    if [ -f "$f" ] && ! git ls-files --error-unmatch "$f" >/dev/null 2>&1; then
      rm -f "$f"
      echo "     removed untracked leftover: $f"
    fi
  done
fi

say "2/6  updating the working tree"
# --ff-only refuses anything that is not a clean fast-forward, so a diverged
# server never gets silently rewritten.
git merge --ff-only "origin/$BRANCH"
echo "     now at: $(git log --oneline -1)"

say "3/6  backend dependencies"
cd "$APP/backend"
if [ -f requirements.txt ]; then
  ./venv/bin/pip install -q -r requirements.txt 2>&1 | tail -3 || true
  echo "     done"
fi

if [ "$RUN_MIGRATIONS" = "1" ]; then
  say "4/6  database migrations"
  # Before the restart, never after: the new code must not start against an old schema.
  PYTHONPATH=. ./venv/bin/python -m alembic upgrade head 2>&1 | tail -4
  # Container Tracking keeps its own database (logicopilot/tracking): migrated only once it is set up.
  if grep -q "^TRACKING_DATABASE_URL=." "$APP/backend/.env" 2>/dev/null; then
    echo "     tracking database:"
    (cd "$APP/tracking/backend" && "$APP/backend/venv/bin/python" -m alembic -c alembic.ini upgrade head 2>&1 | tail -3)
  fi
else
  say "4/6  database migrations - skipped here (RUN_MIGRATIONS=0; another server runs them)"
fi

# The pm2 apps this server owns: no frontend app where no website is served.
APPS=("$BACKEND_APP")
if [ "$BUILD_FRONTEND" = "1" ]; then
  APPS+=("$FRONTEND_APP")
  say "5/6  building the frontend"
  cd "$APP/frontend"
  npm ci --silent 2>&1 | tail -3 || npm install --silent 2>&1 | tail -3
  npm run build 2>&1 | tail -5
else
  say "5/6  frontend - skipped here (BUILD_FRONTEND=0)"
fi

say "6/6  restarting ${APPS[*]}"
# Only these two. These boxes also run other apps under the same pm2 - meeting,
# oos, productflow, ql, vessel-orch, wb-leads, workbooster, unified-orchestrator,
# and the OTHER logicopilot instance - and none of them are ours to bounce.
#
# Refuse rather than guess: pm2 restart on a name that does not exist is a no-op that still
# exits 0, so a typo or a renamed app would sail through to a health check that passes off
# the instance already running on that port.
for app in "${APPS[@]}"; do
  pm2 describe "$app" >/dev/null 2>&1 || {
    echo "     *** no pm2 app called '$app' - refusing to restart anything."
    echo "     This checkout is $ROOT, so it expects $BACKEND_APP and $FRONTEND_APP."
    echo "     Set APP_PREFIX/BACKEND_APP/FRONTEND_APP in $ROOT/deploy.env if they differ."
    exit 1
  }
done
pm2 restart "${APPS[@]}" --update-env >/dev/null
sleep 4
pm2 list --no-color | grep -E "logicopilot|name" | sed 's/^/     /'

say "checking it answers"
for i in $(seq 1 15); do
  if curl -fsS -m 3 "http://$BACKEND_HOST:$BACKEND_PORT/docs" >/dev/null 2>&1; then
    echo "     backend OK on $BACKEND_HOST:$BACKEND_PORT"; break
  fi
  [ "$i" = 15 ] && { echo "     *** backend NOT answering - check: pm2 logs $BACKEND_APP"; exit 1; }
  sleep 2
done
if [ "$BUILD_FRONTEND" = "1" ]; then
  curl -fsS -m 3 "http://127.0.0.1:$FRONTEND_PORT" >/dev/null 2>&1 \
    && echo "     frontend OK on :$FRONTEND_PORT" \
    || echo "     *** frontend not answering - check: pm2 logs $FRONTEND_APP"
fi

if [ "$RUN_WHATSAPP" = "1" ]; then
  say "WhatsApp BI worker ($WHATSAPP_APP)"
  cd "$APP/whatsapp-worker"
  npm ci --omit=dev --silent 2>&1 | tail -3 || npm install --omit=dev --silent 2>&1 | tail -3
  if pm2 describe "$WHATSAPP_APP" >/dev/null 2>&1; then
    pm2 restart "$WHATSAPP_APP" --update-env >/dev/null
  else
    pm2 start src/index.js --name "$WHATSAPP_APP" --cwd "$APP/whatsapp-worker" --kill-timeout 15000 >/dev/null
    pm2 save >/dev/null 2>&1 || true
  fi
  sleep 3
  pm2 list --no-color | grep -E "$WHATSAPP_APP" | sed 's/^/     /'
  cd "$ROOT"
fi

if [ "$RUN_TRACKING" = "1" ]; then
  say "Container Tracking worker ($TRACKING_APP)"
  if pm2 describe "$TRACKING_APP" >/dev/null 2>&1; then
    pm2 restart "$TRACKING_APP" --update-env >/dev/null
  else
    pm2 start worker.py --name "$TRACKING_APP" --cwd "$APP/tracking/backend" \
      --interpreter "$APP/backend/venv/bin/python" --kill-timeout 15000 >/dev/null
    pm2 save >/dev/null 2>&1 || true
  fi
  sleep 3
  pm2 list --no-color | grep -E "$TRACKING_APP" | sed 's/^/     /'
fi

MODELS_AFTER="$(ai_models)"
say "AI model: ${MODELS_AFTER:-unknown}"
if [ -n "$MODELS_BEFORE" ] && [ -n "$MODELS_AFTER" ] && [ "$MODELS_BEFORE" != "$MODELS_AFTER" ]; then
  printf '\n\033[1;31m%s\033[0m\n' "     *** THE AI MODEL CHANGED WITH THIS DEPLOY"
  echo "         before: $MODELS_BEFORE"
  echo "         after:  $MODELS_AFTER"
  echo "         If that was not intended, set both lines in $APP/backend/.env and restart $BACKEND_APP."
fi
MISSING="$(missing_model_lines)"
[ -n "$MISSING" ] && echo "     *** WARNING: .env has no line for:$MISSING - the code default decides the model"

say "deployed: $(git log --oneline -1)"
