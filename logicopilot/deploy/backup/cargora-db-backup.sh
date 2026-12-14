#!/usr/bin/env bash
# Nightly database backup to S3 (prod: cargora-db, sit: the SIT server). Run by root's cron:
#   45 23 * * * /usr/local/bin/cargora-db-backup >> /var/log/cargora-backup.log 2>&1
#
# Settings live in /etc/cargora-backup.env (see cargora-backup.env.example) - never in git.
# Each run: pg_dump (custom format) -> check it can be read back -> upload to
#   s3://$S3_BUCKET/$S3_PREFIX/db/daily/...        (locked $DAILY_DAYS days)
#   s3://$S3_BUCKET/$S3_PREFIX/db/monthly/...      (on the 1st, locked $MONTHLY_DAYS days)
# -> confirm the size in S3 -> keep the last $KEEP_LOCAL dumps on disk -> tell the app (Redis key
# cargora:backup:$ENV_NAME, shown on Production Support > Application Health).
#   --dry-run   dump and check only, no upload
set -Eeuo pipefail

CONF="${CARGORA_BACKUP_CONF:-/etc/cargora-backup.env}"
# shellcheck disable=SC1090
source "$CONF"
: "${ENV_NAME:?}" "${DB_NAME:?}" "${S3_BUCKET:?}" "${S3_PREFIX:?}" "${DAILY_DAYS:?}"
# A second database on the same server (e.g. Container Tracking's `tracking`): run the same script with
# BACKUP_DB=tracking - same bucket and rules, its own file names and health key (<env>-<db>).
if [[ -n "${BACKUP_DB:-}" && "${BACKUP_DB}" != "$DB_NAME" ]]; then
  DB_NAME="$BACKUP_DB"
  ENV_NAME="${ENV_NAME}-${BACKUP_DB}"
fi
MONTHLY_DAYS="${MONTHLY_DAYS:-0}"
KEEP_LOCAL="${KEEP_LOCAL:-3}"
LOCAL_DIR="${LOCAL_DIR:-/var/backups/cargora}"
AWS_PROFILE_NAME="${AWS_PROFILE_NAME:-cargora-backup}"
DRY=0
[[ "${1:-}" == "--dry-run" ]] && DRY=1

TS="$(date +%Y-%m-%d-%H%M)"
NAME="${ENV_NAME}-${DB_NAME}-${TS}.dump"
FILE="${LOCAL_DIR}/${NAME}"

log() { echo "$(date '+%F %T') [$ENV_NAME] $*"; }

report() {   # report <ok|failed> <detail>
  # Tell the app (Application Health). REDIS_HOST (+ REDIS_PORT, REDIS_DB, REDIS_PASSWORD_FILE or
  # REDIS_PASSWORD) is used first; REDIS_URL only when REDIS_HOST is not set - redis-cli cannot read a
  # password with special characters from a URL (14 Dec 2026: every report was refused, silently). The
  # password goes in REDISCLI_AUTH, never on the command line. A report that fails is logged - it never
  # fails the backup itself.
  local json out pass=""
  json=$(printf '{"status":"%s","at":"%s","detail":"%s"}' "$1" "$(date -Iseconds)" "${2//\"/\'}")
  local key="cargora:backup:${ENV_NAME}"
  if [[ -n "${REDIS_HOST:-}" ]]; then
    if [[ -n "${REDIS_PASSWORD_FILE:-}" && -r "${REDIS_PASSWORD_FILE}" ]]; then
      pass="$(<"$REDIS_PASSWORD_FILE")"
    else
      pass="${REDIS_PASSWORD:-}"
    fi
    if [[ -n "$pass" ]]; then
      out=$(REDISCLI_AUTH="$pass" redis-cli -h "$REDIS_HOST" -p "${REDIS_PORT:-6379}" -n "${REDIS_DB:-0}" \
            --no-auth-warning SET "$key" "$json" EX 1209600 2>&1) || true
    else
      out=$(redis-cli -h "$REDIS_HOST" -p "${REDIS_PORT:-6379}" -n "${REDIS_DB:-0}" \
            SET "$key" "$json" EX 1209600 2>&1) || true
    fi
  elif [[ -n "${REDIS_URL:-}" ]]; then
    out=$(redis-cli -u "$REDIS_URL" --no-auth-warning SET "$key" "$json" EX 1209600 2>&1) || true
  else
    return 0
  fi
  [[ "$out" == "OK" ]] || log "could not report to Redis (Application Health keeps the old status): ${out:0:150}"
  return 0
}

fail() {
  log "FAILED: $*"
  report failed "$*"
  rm -f "${FILE}.part"
  exit 1
}
trap 'fail "stopped at line $LINENO"' ERR

mkdir -p "$LOCAL_DIR"
chmod 700 "$LOCAL_DIR"

log "dumping $DB_NAME"
sudo -u postgres pg_dump -Fc -Z 6 "$DB_NAME" > "${FILE}.part"
mv "${FILE}.part" "$FILE"
pg_restore --list "$FILE" > /dev/null || fail "the dump cannot be read back"
SIZE=$(stat -c %s "$FILE")
(( SIZE > 100000 )) || fail "the dump is only $SIZE bytes"
log "dump ok: $NAME ($SIZE bytes)"

upload() {   # upload <s3 key> <days locked>
  local key="$1" days="$2" until remote
  until=$(date -u -d "+${days} days" +%Y-%m-%dT%H:%M:%SZ)
  aws --profile "$AWS_PROFILE_NAME" s3api put-object \
    --bucket "$S3_BUCKET" --key "$key" --body "$FILE" \
    --checksum-algorithm SHA256 --server-side-encryption AES256 \
    --object-lock-mode GOVERNANCE --object-lock-retain-until-date "$until" > /dev/null
  remote=$(aws --profile "$AWS_PROFILE_NAME" s3api head-object --bucket "$S3_BUCKET" --key "$key" \
    --query ContentLength --output text)
  [[ "$remote" == "$SIZE" ]] || fail "size in S3 ($remote) differs from the dump ($SIZE) for $key"
  log "uploaded s3://$S3_BUCKET/$key (locked until $until)"
}

if (( DRY )); then
  log "dry run - not uploading"
else
  upload "${S3_PREFIX}/db/daily/${NAME}" "$DAILY_DAYS"
  if [[ "$(date +%d)" == "01" ]] && (( MONTHLY_DAYS > 0 )); then
    upload "${S3_PREFIX}/db/monthly/${NAME}" "$MONTHLY_DAYS"
  fi
fi

# keep only the newest KEEP_LOCAL dumps on this server
ls -1t "${LOCAL_DIR}/${ENV_NAME}-${DB_NAME}-"*.dump 2>/dev/null | tail -n +"$((KEEP_LOCAL + 1))" | xargs -r rm -f

(( DRY )) || report ok "$NAME, $SIZE bytes"
log "done"
