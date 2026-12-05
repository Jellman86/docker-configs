# Quark encrypted Google Drive media backup (`rclone crypt`)

Client-side encrypted off-site backup of Quark's `/mnt/tank/media` library to Google Drive under `Backups/Media` using `rclone/rclone:latest` with a `crypt` remote.

## Cryptography and privacy

Every file and directory under `Backups/Media` is encrypted on Quark before leaving the host:

- **File contents:** XSalsa20 (256-bit key) + Poly1305 authenticated encryption in 64 KiB chunks.
- **File and directory names:** AES-256-EME (`filename_encryption=standard`, `directory_name_encryption=true`).
- **Key derivation:** `scrypt` from two independent 256-bit random secrets (`MEDIA_BACKUP_CRYPT_PASSWORD` and `MEDIA_BACKUP_CRYPT_SALT`), obscured in memory at runtime via `rclone obscure`.
- **Post-quantum security:** 256-bit symmetric ciphers retain 128 bits of post-quantum security against Grover's algorithm (NIST post-quantum standard).
- **Scoped Google Drive access:** Uses `scope=drive.file` so `rclone` can only access files and folders it creates under `Backups/Media`, never Boothby/Quark Duplicati backups or personal Google Drive files.

## Fail-closed guardrails

Before every sync run, `media-backup.sh` enforces:

1. Exact `crypt` configuration invariants (`gdrive` type `drive`, `drive.file` scope, `gdrive-crypt` type `crypt`, remote `gdrive:Backups/Media`, standard filename + directory encryption). Plaintext uploads are structurally impossible.
2. Both `MEDIA_BACKUP_CRYPT_PASSWORD` and `MEDIA_BACKUP_CRYPT_SALT` are present, distinct, and at least 32 characters long.
3. `/source/media` (`/mnt/tank/media`, mounted `read_only: true` with `create_host_path: false`) exists and is non-empty, preventing a detached tank mount from wiping the remote mirror.
4. `rclone about gdrive: --json` reports total Google Drive usage strictly below `MEDIA_BACKUP_MAX_DRIVE_BYTES` (default 18 TB on the 20 TB plan, preserving at least 2 TB of headroom for Boothby and Quark Duplicati backups).
5. Daily transfer cap defaults to `350G` (`--max-transfer 350G --cutoff-mode soft`), keeping usage under half of Google Drive's 750 GB / 24-hour upload cap, with time-of-day bandwidth throttling (`00:00,6M 07:00,2M`) and a `--max-delete 500` circuit breaker.
6. Deleted or upgraded files are moved server-side into an encrypted dated archive (`gdrive-crypt:archive/YYYY-MM-DD`) and pruned only after `MEDIA_BACKUP_ARCHIVE_DAYS` (default 60 days) following a complete sync.

## Deployment (Git -> CI -> Dockhand)

1. Confirm CI passes on the exact commit in GitHub (`All Compose contracts` and `Media backup policy`).
2. Create a personal Google Cloud OAuth Desktop client ID/secret (Google Drive API enabled) and run `rclone authorize "drive" "<client_id>" "<client_secret>"` with `drive.file` scope to obtain `MEDIA_BACKUP_GDRIVE_TOKEN`.
3. In Dockhand (Quark, environment 1), create Git stack `media-backup` pointing to `stacks/media-backup/compose.yaml` with `repullImages` and `forceRedeploy` enabled and automatic updates disabled.
4. Set the five required secrets in Dockhand encrypted variables (retrieve the generated 256-bit crypt password and salt from OpenKnowledge `credentials/quark-media-backup-crypt` or Bitwarden `IT and Network/Backups & Recovery`).
5. Run the first deploy with `MEDIA_BACKUP_DRY_RUN=true`, inspect container logs to confirm preflight passes and zero plaintext paths appear on Google Drive, then switch `MEDIA_BACKUP_DRY_RUN=false`.

## Direct restore (clean host, no local database needed)

Because `rclone crypt` has no local database, any host with `rclone` and the crypt password + salt can list or restore individual files immediately:

```bash
# Configure gdrive: and gdrive-crypt: (pointing at gdrive:Backups/Media with the saved password + salt)
rclone lsf gdrive-crypt:current
rclone copy "gdrive-crypt:current/film/Example (2024)" /tmp/restore-test/
```

To recover a deleted or replaced file from the 60-day encrypted safety net:

```bash
rclone lsf gdrive-crypt:archive
rclone copy "gdrive-crypt:archive/2026-12-05/..." /tmp/restore-test/
```
