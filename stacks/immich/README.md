# Immich (lightweight, no ML)

Self-hosted photo library on Quark (`https://immich.pownet.uk`) used to store
test image media under `/mnt/tank/media/photos`.

- Machine learning is deliberately omitted; disable ML jobs in Immich admin
  settings after initial setup.
- Optimisarr reads uploaded originals from `/data/media/photos/upload` so it
  never scans Immich's internal `thumbs/`, `encoded-video/`, or `backups/`.
- Supply `IMMICH_DB_PASSWORD` (A-Za-z0-9 only) as an encrypted Dockhand secret.
