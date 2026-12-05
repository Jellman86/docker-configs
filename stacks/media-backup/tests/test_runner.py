import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "media-backup.sh"


class MediaBackupRunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "media"
        (self.source / "film").mkdir(parents=True)
        (self.source / "film" / "example.mkv").write_bytes(b"fixture")
        self.state = self.root / "state"
        self.log = self.root / "rclone-calls.log"

        fake_rclone = self.root / "rclone"
        fake_rclone.write_text(
            "#!/bin/sh\n"
            "set -eu\n"
            'cmd="${1:-}"\n'
            'if [ "$cmd" = "obscure" ]; then\n'
            '  printf "obscured-value\\n"\n'
            '  exit 0\n'
            'fi\n'
            'printf "%s\\n" "$*" >> "$FAKE_RCLONE_LOG"\n'
            'if [ "$cmd" = "about" ]; then\n'
            '  printf "%s\\n" "${FAKE_ABOUT_JSON:-{\\"used\\": 5000000000000, \\"total\\": 20000000000000}}"\n'
            '  exit "${FAKE_ABOUT_EXIT:-0}"\n'
            'fi\n'
            'if [ "$cmd" = "lsf" ]; then\n'
            '  printf "%s" "${FAKE_LSF_OUT:-}"\n'
            '  exit 0\n'
            'fi\n'
            'if [ "$cmd" = "sync" ]; then\n'
            '  exit "${FAKE_SYNC_EXIT:-0}"\n'
            'fi\n'
            'exit 0\n'
        )
        fake_rclone.chmod(0o755)

        self.env = dict(
            os.environ,
            PATH=f"{self.root}:{os.environ['PATH']}",
            FAKE_RCLONE_LOG=str(self.log),
            MEDIA_BACKUP_SOURCE_DIR=str(self.source),
            MEDIA_BACKUP_STATE_DIR=str(self.state),
            MEDIA_BACKUP_RUN_ONCE="true",
            RCLONE_CONFIG_GDRIVE_TYPE="drive",
            RCLONE_CONFIG_GDRIVE_SCOPE="drive.file",
            RCLONE_CONFIG_GDRIVE_ROOT_FOLDER_ID="test-media-folder-id",
            RCLONE_CONFIG_GDRIVE_CLIENT_ID="test-client-id-secret-check",
            RCLONE_CONFIG_GDRIVE_CLIENT_SECRET="test-client-secret-value",
            RCLONE_CONFIG_GDRIVE_TOKEN='{"access_token":"test-token-value"}',
            RCLONE_CONFIG_GDRIVECRYPT_TYPE="crypt",
            RCLONE_CONFIG_GDRIVECRYPT_REMOTE="gdrive:",
            RCLONE_CONFIG_GDRIVECRYPT_FILENAME_ENCRYPTION="standard",
            RCLONE_CONFIG_GDRIVECRYPT_DIRECTORY_NAME_ENCRYPTION="true",
            MEDIA_BACKUP_CRYPT_PASSWORD="A" * 43,
            MEDIA_BACKUP_CRYPT_SALT="B" * 43,
            MEDIA_BACKUP_MAX_TRANSFER="350G",
            MEDIA_BACKUP_MAX_DRIVE_BYTES="18000000000000",
            MEDIA_BACKUP_ARCHIVE_DAYS="60",
        )

    def run_script(self):
        return subprocess.run(["/bin/sh", str(SCRIPT)], env=self.env, capture_output=True, text=True)

    def test_valid_encrypted_sync_succeeds_and_targets_crypt_remote(self):
        res = self.run_script()
        self.assertEqual(res.returncode, 0, res.stderr)
        calls = self.log.read_text()
        self.assertIn("sync " + str(self.source) + " gdrivecrypt:current", calls)
        self.assertIn("--backup-dir gdrivecrypt:archive/", calls)
        self.assertIn("--max-transfer 350G --cutoff-mode soft", calls)
        self.assertIn("--exclude .recycle/**", calls)
        self.assertIn("--exclude transcode/**", calls)
        # Never leak any secret material to output
        combined = res.stdout + res.stderr
        for secret in (
            self.env["MEDIA_BACKUP_CRYPT_PASSWORD"],
            self.env["MEDIA_BACKUP_CRYPT_SALT"],
            self.env["RCLONE_CONFIG_GDRIVE_CLIENT_SECRET"],
            "test-token-value",
        ):
            self.assertNotIn(secret, combined)

    def test_daily_cap_exit_10_is_treated_as_clean_completion_without_pruning(self):
        self.env["FAKE_SYNC_EXIT"] = "10"
        self.env["FAKE_LSF_OUT"] = "2020-01-01/\n"
        res = self.run_script()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("daily transfer cap (350G) reached cleanly", res.stdout)
        self.assertNotIn("purge", self.log.read_text())
        self.assertIn("capped", (self.state / "last-run").read_text())

    def test_prunes_only_expired_encrypted_archives_after_full_sync(self):
        self.env["FAKE_LSF_OUT"] = "2020-01-01/\n2099-01-01/\nnot-a-date/\n"
        res = self.run_script()
        self.assertEqual(res.returncode, 0, res.stderr)
        calls = self.log.read_text()
        self.assertIn("purge gdrivecrypt:archive/2020-01-01", calls)
        self.assertNotIn("2099-01-01", calls)
        self.assertNotIn("not-a-date", calls)

    def test_refuses_non_crypt_or_wrong_remote(self):
        self.env["RCLONE_CONFIG_GDRIVECRYPT_TYPE"] = "drive"
        self.assertEqual(self.run_script().returncode, 2)
        self.env["RCLONE_CONFIG_GDRIVECRYPT_TYPE"] = "crypt"
        self.env["RCLONE_CONFIG_GDRIVECRYPT_REMOTE"] = "gdrive:Backups/Boothby"
        self.assertEqual(self.run_script().returncode, 2)
        self.env["RCLONE_CONFIG_GDRIVECRYPT_REMOTE"] = "gdrive:"
        self.env["RCLONE_CONFIG_GDRIVECRYPT_FILENAME_ENCRYPTION"] = "off"
        self.assertEqual(self.run_script().returncode, 2)

    def test_refuses_short_or_identical_crypt_keys(self):
        self.env["MEDIA_BACKUP_CRYPT_PASSWORD"] = "short"
        self.assertEqual(self.run_script().returncode, 2)
        self.env["MEDIA_BACKUP_CRYPT_PASSWORD"] = "C" * 43
        self.env["MEDIA_BACKUP_CRYPT_SALT"] = "C" * 43
        self.assertEqual(self.run_script().returncode, 2)

    def test_refuses_empty_source_directory(self):
        empty = self.root / "empty-media"
        empty.mkdir()
        self.env["MEDIA_BACKUP_SOURCE_DIR"] = str(empty)
        res = self.run_script()
        self.assertEqual(res.returncode, 2)
        self.assertIn("is empty; refusing sync", res.stderr)

    def test_refuses_when_drive_usage_exceeds_ceiling(self):
        self.env["FAKE_ABOUT_JSON"] = '{"used": 18500000000000, "total": 20000000000000}'
        res = self.run_script()
        self.assertEqual(res.returncode, 2)
        self.assertIn("exceeded ceiling", res.stderr)

    def test_refuses_when_quota_query_fails(self):
        self.env["FAKE_ABOUT_EXIT"] = "1"
        res = self.run_script()
        self.assertEqual(res.returncode, 2)


if __name__ == "__main__":
    unittest.main()
