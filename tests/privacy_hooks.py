"""Exercise the local gates in a disposable repo using only invented values."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import privacy


class Gates(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(HOME=tmp.name, GIT_CONFIG_NOSYSTEM="1",
                        GIT_AUTHOR_NAME="Test", GIT_COMMITTER_NAME="Test",
                        GIT_AUTHOR_EMAIL="test@example.org", GIT_COMMITTER_EMAIL="test@example.org")
        self.git("init", "--quiet")
        shutil.copyfile(ROOT / ".gitignore", self.repo / ".gitignore")
        cache = self.repo / ".git" / "wordbricks-privacy"
        cache.mkdir()
        shutil.copy2(privacy.storage() / privacy.EXE, cache)
        previous = Path.cwd()
        try:
            os.chdir(self.repo)
            privacy.install_hooks(cache)
        finally:
            os.chdir(previous)
        self.secret = "gh" + "p_" + "a1bcDefghIj234567890" * 2

    def git(self, *args, blocked=False):
        result = subprocess.run(["git", *args], cwd=self.repo, capture_output=True, env=self.env)
        output = result.stdout + result.stderr
        if blocked:
            self.assertNotIn(self.secret.encode(), output)
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue(b"Possible secret" in output or b"Private or generated" in output)
        else:
            self.assertEqual(result.returncode, 0, output)

    def test_forced_private_paths(self):
        for name in [".env", "sub/.env.production", ".work/report.json", "credentials.json",
                     "auth.json", "private.pem", "old.p12", "data.sqlite", "sub/notes.log",
                     "invite.json", "sub/key.key", "serviceAccountKey.json"]:
            path = self.repo / name
            path.parent.mkdir(exist_ok=True)
            path.write_text("fixture")
            self.git("check-ignore", "--quiet", name)
            self.git("add", "-f", name)
            self.git("commit", "-m", "Synthetic file", blocked=True)
            self.git("rm", "--cached", "-q", name)

    def test_secret_inside_release_archive(self):
        folder = self.repo / "candidate"
        folder.mkdir()
        with zipfile.ZipFile(folder / "source.zip", "w") as archive:
            archive.writestr("example.txt", "token = " + self.secret)
        with self.assertRaisesRegex(SystemExit, "Possible secret"):
            privacy.check_release(folder)

    def test_scan_index_not_working_copy_and_keep_messages_private(self):
        key = self.repo / "tools/publisher.pem"
        key.parent.mkdir()
        shutil.copyfile(ROOT / "tools/publisher.pem", key)
        (self.repo / ".env.example").write_text("TOKEN=\n")
        self.git("add", ".")
        self.git("commit", "-m", "Public data")
        path = self.repo / "example.txt"
        for line in ("token = " + self.secret, '{"secret":"' + "a0b1" * 16 + '"}'):
            path.write_text(line + "\n")
            self.git("add", path.name)
            path.write_text("clean\n")
            self.git("commit", "-m", "Check original staged text", blocked=True)
        self.git("add", path.name)
        path.write_text("token = " + self.secret)
        self.git("commit", "-m", "token = " + self.secret, blocked=True)
        self.git("commit", "-m", "Safe staged text")


if __name__ == "__main__":
    unittest.main()
