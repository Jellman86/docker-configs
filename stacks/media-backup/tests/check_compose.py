"""Assert source isolation, encryption invariants, and fail-closed config on the resolved model."""
import json
from pathlib import Path
import sys

model = json.load(open(sys.argv[1]))
assert model["name"] == "media-backup"
assert set(model["services"]) == {"rclone-media-backup"}
service = model["services"]["rclone-media-backup"]

assert service["image"] == "rclone/rclone:latest"
assert not service.get("privileged")
assert service.get("network_mode") != "host"
assert not service.get("ports"), "media-backup must not publish host ports"
assert "no-new-privileges:true" in service.get("security_opt", [])
assert set(service["networks"]) == {"egress"}
assert not model["networks"]["egress"].get("internal", False)

mounts = {v["target"]: v for v in service["volumes"]}
assert set(mounts) == {"/source/media", "/state"}
assert mounts["/source/media"]["source"] == "/mnt/tank/media"
assert mounts["/source/media"]["read_only"] is True
assert not mounts["/source/media"].get("bind", {}).get("create_host_path", False)
assert mounts["/state"]["source"] == "/mnt/services/quark/docker/media-backup"

env = service["environment"]
assert env["RCLONE_CONFIG"] == "/dev/null"
assert env["RCLONE_CONFIG_GDRIVE_TYPE"] == "drive"
assert env["RCLONE_CONFIG_GDRIVE_SCOPE"] == "drive.file"
assert env["RCLONE_CONFIG_GDRIVECRYPT_TYPE"] == "crypt"
assert env["RCLONE_CONFIG_GDRIVECRYPT_REMOTE"] == "gdrive:"
assert env.get("RCLONE_CONFIG_GDRIVE_ROOT_FOLDER_ID")
assert env["RCLONE_CONFIG_GDRIVECRYPT_FILENAME_ENCRYPTION"] == "standard"
assert str(env["RCLONE_CONFIG_GDRIVECRYPT_DIRECTORY_NAME_ENCRYPTION"]).lower() == "true"
assert env["MEDIA_BACKUP_MAX_TRANSFER"] == "350G"
assert int(env["MEDIA_BACKUP_MAX_DRIVE_BYTES"]) == 18_000_000_000_000

for required in (
    "RCLONE_CONFIG_GDRIVE_CLIENT_ID",
    "RCLONE_CONFIG_GDRIVE_CLIENT_SECRET",
    "RCLONE_CONFIG_GDRIVE_TOKEN",
    "MEDIA_BACKUP_CRYPT_PASSWORD",
    "MEDIA_BACKUP_CRYPT_SALT",
):
    assert env.get(required), f"missing required env {required}"

here = Path(__file__).resolve().parents[1]
assert env["MEDIA_BACKUP_RUNNER_SCRIPT"].replace("$$", "$") == (here / "media-backup.sh").read_text()
assert service["entrypoint"][:2] == ["/bin/sh", "-ec"]
assert "exec /usr/local/bin/media-backup.sh" in service["entrypoint"][2]
assert service["logging"]["driver"] == "json-file"
assert service["logging"]["options"] == {"max-size": "10m", "max-file": "3"}
print("Media backup compose isolation and encryption configuration passed")
