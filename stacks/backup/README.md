# Quark encrypted off-site backups

Duplicati provides scheduled encrypted backups to Google Drive and OneDrive. The stack uses `duplicati/duplicati:latest` and updates through Git, CI and Dockhand.

## Scope and access

`/mnt/tank/backups/apps` is mounted read-only at `/source/quark-apps` and holds Quark's nightly application recovery archives. These archives exclude media, original photos, VM disks and developer state. The container has no Docker socket or live database mounts. Boothby uploads its own backups directly to both providers.

The container runs as root to read the root-only archives, without privileged mode. It only writes its own `/data` directory. Mount creation fails if the source is absent; never create an empty replacement. Check the tank mount and current archive before accepting an upload; a mounted path alone does not prove filesystem health or freshness.

Use [Quark's private backup UI](https://quark-backup.pownet.uk). UniFi resolves it to `192.168.110.102`, where NPMplus proxies to `duplicati:8200` on `npm_proxy_backends`. Duplicati has no published host port or public tunnel route. A dedicated bridge provides outbound cloud and OAuth access. Dockhand stores the UI password as `DUPLICATI_UI_PASSWORD` and the independent stored-credential encryption key as `DUPLICATI_SETTINGS_KEY`. The backup passphrases are separate.

## Deployment

1. Require CI success for the exact Git commit. Create a Dockhand Git stack named `backup`, Compose path `stacks/backup/compose.yaml`, environment Quark. Keep repullImages and forceRedeploy enabled and automatic updates disabled.
2. Generate and save independent settings/UI secrets in Dockhand's variable store. No database or generated env edits. Confirm `/mnt/tank` is mounted and the source directory exists before deployment.
3. Sync through `/api/git/stacks/{id}/sync`, verify the exact lastCommit and no syncError, then deploy through `/api/git/stacks/{id}/deploy`. Verify the running image, mounts and private HTTPS access at `quark-backup.pownet.uk`. Reuse the existing UniFi DNS record and NPMplus proxy.
4. Restore the encrypted job exports or authorize Google Drive and OneDrive in the UI with the owner's account. Keep OAuth tokens in the encrypted recovery bundle.

## Active jobs

- Google Drive job 3 and OneDrive job 4 each use the provider's own `Backups/Quark` folder.
- Encryption: AES-256 with a new strong passphrase. Retain it and an encrypted job export in an owner-accessible location independent of Quark and OneDrive. Do not start real uploads before this recovery copy exists.
- Source: `/source/quark-apps/`, include only completed files matching `apps-????????T??????Z.tar.gz`. Exclude dotfiles, `.candidate-*` and `.working-*` explicitly. Check the UI's source preview shows only the dated archives.
- Schedule backups after the local 03:10 recovery archive job. Verify the newest local archive is under 30 hours old and check each provider's job result separately.
- Retention is 14 days off-site and three completed generations locally.
- Configure verification and failure reporting. No email destination is assumed or configured. A green upload result does not prove freshness of the upstream archive; independent monitoring must check both stages.

Verify both provider connections, encrypted recovery material, scheduled jobs and remote restore results. Record evidence without credentials.

## Disaster recovery and drills

On another machine install the same Duplicati release, use Restore > Direct restore from backup files, reconnect OneDrive, enter the destination folder and backup passphrase, and restore into a NEW empty directory. Duplicati can rebuild its local index from remote volumes; restoration must be tested without its original `/data` database. Do not restore over live application data.

Compare a restored archive's SHA-256 against the original and inspect its manifest. A complete application recovery drill must then restore the databases/settings following the application-specific procedure. Repeat quarterly and after significant changes.

Export the job configuration with credentials only as an encrypted recovery artifact outside Git. Preserve the settings key and UI password separately if retaining a copy of `/data`; an online filesystem copy of its SQLite files is not a consistent database backup. The remote backup and passphrase must permit a direct restore without `/data`.

## Retired nursery transfer

Boothby's Duplicati stack replaced the Quark SFTP receiver and Quark job 2. Use the [Croftview backup contract](https://github.com/Jellman86/croftview-infrastructure/blob/main/docs/backups.md) for the current nursery backup and restore procedures.

## References

- https://docs.duplicati.com/platform-specific-guides/using-duplicati-from-docker
- https://docs.duplicati.com/backup-destinations/file-synchronization-providers/onedrive-destination
- https://github.com/duplicati/duplicati/blob/master/ReleaseBuilder/Resources/Docker/README.md

## Shared storage budget

The total live off-site backup budget is **100,000,000,000 bytes (100 decimal GB) per cloud provider (Google Drive and OneDrive)**: 50 GB for Quark (`Backups/Quark`) and 50 GB for Boothby (`Backups/Boothby`). See budget.json. No additional job may consume a separate unallocated 200 GB allowance. This does not increase the existing local Quark archive limits.

Both Quark jobs use `quota-size=50000000000b` for warnings and require `run-script-before-required=/opt/quark-backup-quota-guard`. The preflight inventories the destination and stops the upload if twice the remote total, the current local source size and 1 GiB of overhead exceed 50 GB. It also stops on listing or parsing errors, unexpected subfolders or archives outside the three-by-4-GiB envelope. It preserves existing backups on refusal and permits read-only restore, listing and verification.

The bound assumes Duplicati is the only writer to each dedicated folder. Provider recycle-bin and version-history storage is outside this live-object budget. Boothby has its own 50 GB guard per provider.
