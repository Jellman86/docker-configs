#!/bin/sh
# Fail-closed encrypted Google Drive backup runner for Quark /mnt/tank/media.
# Never print credentials, tokens, or crypt passphrases.
set -eu
export LC_ALL=C
umask 077

fail() {
  echo "media-backup guard: $1" >&2
  exit 2
}

SOURCE_DIR="${MEDIA_BACKUP_SOURCE_DIR:-/source/media}"
STATE_DIR="${MEDIA_BACKUP_STATE_DIR:-/state}"
MAX_TRANSFER="${MEDIA_BACKUP_MAX_TRANSFER:-350G}"
BWLIMIT="${MEDIA_BACKUP_BWLIMIT:-00:00,6M 07:00,2M}"
ARCHIVE_DAYS="${MEDIA_BACKUP_ARCHIVE_DAYS:-60}"
MAX_DELETE="${MEDIA_BACKUP_MAX_DELETE:-500}"
MAX_DRIVE_BYTES="${MEDIA_BACKUP_MAX_DRIVE_BYTES:-18000000000000}"
RUN_INTERVAL="${MEDIA_BACKUP_RUN_INTERVAL_SECONDS:-86400}"
DRY_RUN="${MEDIA_BACKUP_DRY_RUN:-false}"
RUN_ONCE="${MEDIA_BACKUP_RUN_ONCE:-false}"

validate_invariants() {
  # 1. Fail closed on encryption configuration: never allow plaintext uploads.
  [ "${RCLONE_CONFIG_GDRIVE_TYPE:-}" = "drive" ] || fail "RCLONE_CONFIG_GDRIVE_TYPE must be drive"
  [ "${RCLONE_CONFIG_GDRIVE_SCOPE:-}" = "drive.file" ] || fail "RCLONE_CONFIG_GDRIVE_SCOPE must be drive.file"
  [ "${RCLONE_CONFIG_GDRIVECRYPT_TYPE:-}" = "crypt" ] || fail "RCLONE_CONFIG_GDRIVECRYPT_TYPE must be crypt"
  if [ -n "${RCLONE_CONFIG_GDRIVE_ROOT_FOLDER_ID:-}" ]; then
    [ "${RCLONE_CONFIG_GDRIVECRYPT_REMOTE:-}" = "gdrive:" ] || fail "crypt remote must target gdrive: when root_folder_id is pinned"
  else
    [ "${RCLONE_CONFIG_GDRIVECRYPT_REMOTE:-}" = "gdrive:Backups/Media" ] || fail "crypt remote must target gdrive:Backups/Media"
  fi
  [ "${RCLONE_CONFIG_GDRIVECRYPT_FILENAME_ENCRYPTION:-}" = "standard" ] || fail "filename_encryption must be standard"
  [ "${RCLONE_CONFIG_GDRIVECRYPT_DIRECTORY_NAME_ENCRYPTION:-}" = "true" ] || fail "directory_name_encryption must be true"

  # 2. Require high-entropy crypt password and salt (at least 32 chars each).
  [ -n "${MEDIA_BACKUP_CRYPT_PASSWORD:-}" ] || fail "MEDIA_BACKUP_CRYPT_PASSWORD is missing"
  [ -n "${MEDIA_BACKUP_CRYPT_SALT:-}" ] || fail "MEDIA_BACKUP_CRYPT_SALT is missing"
  [ "${#MEDIA_BACKUP_CRYPT_PASSWORD}" -ge 32 ] || fail "MEDIA_BACKUP_CRYPT_PASSWORD must be at least 32 characters"
  [ "${#MEDIA_BACKUP_CRYPT_SALT}" -ge 32 ] || fail "MEDIA_BACKUP_CRYPT_SALT must be at least 32 characters"
  [ "$MEDIA_BACKUP_CRYPT_PASSWORD" != "$MEDIA_BACKUP_CRYPT_SALT" ] || fail "crypt password and salt must be distinct"

  # 3. Require Google Drive OAuth credentials.
  [ -n "${RCLONE_CONFIG_GDRIVE_CLIENT_ID:-}" ] || fail "Google Drive client_id is missing"
  [ -n "${RCLONE_CONFIG_GDRIVE_CLIENT_SECRET:-}" ] || fail "Google Drive client_secret is missing"
  [ -n "${RCLONE_CONFIG_GDRIVE_TOKEN:-}" ] || fail "Google Drive OAuth token is missing"

  # 4. Require non-empty mounted source directory so a detached tank can never wipe remote.
  [ -d "$SOURCE_DIR" ] || fail "source directory $SOURCE_DIR does not exist"
  found_entry=""
  for entry in "$SOURCE_DIR"/*; do
    if [ -e "$entry" ]; then
      found_entry="$entry"
      break
    fi
  done
  [ -n "$found_entry" ] || fail "source directory $SOURCE_DIR is empty; refusing sync"
}

check_drive_budget() {
  about_file=$(mktemp)
  trap 'rm -f "$about_file"' EXIT HUP INT TERM
  if ! rclone about gdrive: --json >"$about_file" 2>/dev/null; then
    rm -f "$about_file"
    trap - EXIT HUP INT TERM
    fail "could not query Google Drive quota; refusing upload"
  fi
  used=$(awk '
    match($0, /"used"[[:space:]]*:[[:space:]]*([0-9]+)/) {
      s = substr($0, RSTART, RLENGTH)
      sub(/.*:[[:space:]]*/, "", s)
      print s
      found = 1
      exit
    }
    END { if (!found) exit 1 }
  ' "$about_file") || {
    rm -f "$about_file"
    trap - EXIT HUP INT TERM
    fail "Google Drive quota response could not be parsed"
  }
  rm -f "$about_file"
  trap - EXIT HUP INT TERM

  # Compare as integers using awk to avoid 32-bit shell overflow on multi-TB byte counts.
  if ! awk -v u="$used" -v m="$MAX_DRIVE_BYTES" 'BEGIN { exit (u < m ? 0 : 1) }'; then
    fail "Google Drive usage ($used bytes) reached or exceeded ceiling ($MAX_DRIVE_BYTES bytes)"
  fi
  echo "media-backup guard passed: Google Drive used=$used bytes; ceiling=$MAX_DRIVE_BYTES bytes"
}

prune_old_archives() {
  cutoff_epoch=$(awk -v now="$(date -u +%s)" -v days="$ARCHIVE_DAYS" 'BEGIN { printf "%.0f\n", now - (days * 86400) }')
  cutoff_date=$(date -u -d "@$cutoff_epoch" +%Y-%m-%d 2>/dev/null || date -u -r "$cutoff_epoch" +%Y-%m-%d)
  dirs=$(rclone lsf --dirs-only gdrivecrypt:archive 2>/dev/null || true)
  for d in $dirs; do
    day=${d%/}
    case "$day" in
      [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9])
        if awk -v a="$day" -v b="$cutoff_date" 'BEGIN { exit (a < b ? 0 : 1) }'; then
          if [ "$DRY_RUN" = "true" ]; then
            echo "media-backup [dry-run]: would purge expired encrypted archive gdrivecrypt:archive/$day"
          else
            echo "media-backup: purging expired encrypted archive gdrivecrypt:archive/$day"
            rclone purge "gdrivecrypt:archive/$day"
          fi
        fi
        ;;
    esac
  done
}

run_sync() {
  validate_invariants

  # Obscure raw passphrases into rclone's in-memory env vars without ever logging them.
  RCLONE_CONFIG_GDRIVECRYPT_PASSWORD=$(rclone obscure "$MEDIA_BACKUP_CRYPT_PASSWORD")
  RCLONE_CONFIG_GDRIVECRYPT_PASSWORD2=$(rclone obscure "$MEDIA_BACKUP_CRYPT_SALT")
  export RCLONE_CONFIG_GDRIVECRYPT_PASSWORD RCLONE_CONFIG_GDRIVECRYPT_PASSWORD2

  check_drive_budget

  today=$(date -u +%Y-%m-%d)
  dest="gdrivecrypt:current"
  backup_dir="gdrivecrypt:archive/$today"

  case "$dest" in
    gdrivecrypt:*) ;;
    *) fail "destination must use gdrivecrypt: remote" ;;
  esac
  case "$backup_dir" in
    gdrivecrypt:archive/*) ;;
    *) fail "backup-dir must use gdrivecrypt:archive/ remote" ;;
  esac

  mkdir -p "$STATE_DIR"
  echo "media-backup: starting encrypted sync at $(date -u +%Y-%m-%dT%H:%M:%SZ) (max-transfer=$MAX_TRANSFER, bwlimit=$BWLIMIT, dry-run=$DRY_RUN)"

  set -- \
    sync "$SOURCE_DIR" "$dest" \
    --backup-dir "$backup_dir" \
    --exclude ".recycle/**" \
    --exclude "transcode/**" \
    --exclude ".DS_Store" \
    --exclude "._*" \
    --exclude "@eaDir/**" \
    --exclude "Thumbs.db" \
    --max-transfer "$MAX_TRANSFER" \
    --cutoff-mode soft \
    --bwlimit "$BWLIMIT" \
    --max-delete "$MAX_DELETE" \
    --transfers 2 \
    --checkers 4 \
    --fast-list \
    --drive-chunk-size 64M \
    --tpslimit 4 \
    --tpslimit-burst 8 \
    --stats 5m \
    --stats-one-line

  if [ "$DRY_RUN" = "true" ]; then
    set -- "$@" --dry-run
  fi

  rc=0
  rclone "$@" || rc=$?

  if [ "$rc" -eq 0 ]; then
    echo "media-backup: full encrypted sync completed at $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    prune_old_archives
    printf '%s ok\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$STATE_DIR/last-run"
  elif [ "$rc" -eq 10 ]; then
    echo "media-backup: daily transfer cap ($MAX_TRANSFER) reached cleanly at $(date -u +%Y-%m-%dT%H:%M:%SZ); will resume next cycle"
    printf '%s capped\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$STATE_DIR/last-run"
  else
    printf '%s error=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$rc" > "$STATE_DIR/last-run"
    fail "rclone sync failed with exit code $rc"
  fi
}

if [ "$RUN_ONCE" = "true" ]; then
  run_sync
  exit 0
fi

while true; do
  ( run_sync ) || echo "media-backup: run failed; retrying after $RUN_INTERVAL seconds" >&2
  sleep "$RUN_INTERVAL"
done
