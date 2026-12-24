"""Exercise release acceptance and interruption without accessing the network or real profiles."""
import io
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import desktop_update as u
import desktop_releases as releases

# A signature on a non-ZIP test message only. No private signing material.
VECTOR = b"iXzaLS+ZM7s1gIYISmSIXaHZWX3fSbPfM4KzYriF0mUb6OeHUrLYaBdmFmjYU0xUQ+TfS/Kb6nPXL93nPHmHhQ5LyiBFD1OboMET/hMvQ8JM8zPUTM2Ul75plvd3eX9oD/Rs57K8gR0+12qVXCaSx51W3zEryYhSWpe4X3GprzhLZnP0N8fcuAloMjafwlxvm9xnbcxffdnmvPKMX1Sv2Aausn7istvOoWacDj4+pmFb8VhZmNruGGKpy7K2IUHaqKCHCh41oJIRbeYbh2/MvhUJkkqokZGv753F60HN3aQEzThS76NPKFK4AI+Zcdqppowio5r2wAazspvBGUjWBTXkIl5F5LwBoKAzF6b/9A4Ntv02blidRdC3OxwhdYdecNWEvGdDk+WSBFkVrf3ovuF1/URypKUzoZ5qGTe0BtpEjOA2Tbzu386ThFqad9R3nobRruYcKnuWS86Ca8VvlQrkswhQyYS2dxWBVFPY1T3Z3ioeBfhPmoRFFvGIbWhf"


def fixture(release="0.17.0", extra=()):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name in sorted(u.REQUIRED):
            z.writestr(name, f'SDK = "{release}"')
        for name in extra:
            # Windows ZipInfo normalizes backslashes when constructing an entry.
            # Restore the literal separator in the serialized central/local names.
            z.writestr(name.replace(chr(92), "~"),b"x")
    return release.encode()+b" 1800000000 "+b"A"*512+b"\n"+buf.getvalue().replace(b"bad~name",b"bad\\name")


class Update(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)/"releases"
        self.root.mkdir()
        for rule in (patch.object(u,"folder",return_value=self.root), patch.object(u.time,"time",return_value=1800000000)):
            rule.start()
            self.addCleanup(rule.stop)

    def test_publisher_and_tampered_inputs(self):
        signed=b"0.0.0 1800000000 "+VECTOR+b"\nvector"
        self.assertEqual(u.package(signed,fresh=True),("0.0.0",b"vector"))
        for raw in [signed+b"!",signed[1:],signed.replace(b"0.0.0",b"9.0.0"),signed.replace(b"18",b"19",1),
                    signed[:-12]+b"a"*12,b"!",b"X"*(u.MAX+1),fixture()]:
            with self.assertRaises(ValueError):
                u.package(raw)
        with patch.object(u.time,"time",return_value=1810000000),self.assertRaises(ValueError):
            u.package(signed,fresh=True)
        with patch.object(u,"download",return_value=fixture()), patch.object(u,"probe") as probe:
            with self.assertRaises(ValueError):
                u.prepare("0.16.0")
            probe.assert_not_called()

    def test_redirects_and_archive_paths(self):
        for url in ["http://github.com"+u.RELEASES,"https://github.com/other","https://github.com.example.org/",
                    "https://release-assets.githubusercontent.com@invalid.example/github-production-release-asset/x"]:
            with self.assertRaises(ValueError):
                u.Redirects().redirect_request(None,None,302,None,{},url)
        for name in ("../other","/etc/passwd","c:/demo","brand/CON.txt","bad\\name","DEVELOPER.PY"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as t, self.assertRaises(ValueError):
                u.unpack("0.17.0",fixture(extra=[name]).split(b"\n",1)[1],Path(t))

    @patch.object(u,"verify",lambda *args:None)
    def test_running_window_older_than_files_on_disk(self):
        # The probe starts a fresh interpreter after a checkout or installer
        # has already updated the files. The old window is still on 0.16.
        disk = self.root.parent/"installed"
        disk.mkdir()
        candidate = fixture("0.17.0")
        u.unpack("0.17.0",u.package(candidate)[1],disk)
        def probe():
            with u.selected("0.17.0",testing=True) as path:
                self.assertIsNone(path)  # doctor must exercise the installed copy
        with patch.object(u,"ENTRY",disk/"launch.py"), patch.object(u,"probe",probe), \
                patch.object(u,"download",return_value=candidate):
            self.assertEqual(u.prepare("0.16.0"),("0.17.0",candidate))
            self.assertIsNone(u.prepare("0.17.0"))
            self.assertFalse((self.root/u.ACTIVE).exists())
            self.assertFalse((self.root/u.PROBE).exists())
            (disk/"developer.py").write_bytes(b"changed")
            with self.assertRaises(u.InstalledCopyMismatch):
                u.prepare("0.16.0")
            self.assertFalse((self.root/u.PROBE).exists())
            (self.root/u.PROBE).write_bytes(candidate)
            with self.assertRaises(ValueError):
                with u.selected("0.18.0",testing=True):
                    self.fail("Older candidate accepted")

    @patch.object(u,"verify",lambda *args:None)
    def test_no_downgrade_probe_interruption_and_recovery(self):
        live = self.root/u.ACTIVE
        pending = self.root.parent/"pending.json"
        pending.write_bytes(b"keep")
        live.write_bytes(fixture())
        with patch.object(u,"download",return_value=fixture()),patch.object(u,"probe") as run:
            self.assertIsNone(u.prepare("0.17.0"))
            with self.assertRaises(ValueError):
                u.prepare("0.18.0")
            run.assert_not_called()
        def probe():
            with u.selected("0.16.0",testing=True) as path:
                self.assertIn("0.18.0",(path/"diagnostics.py").read_text())
        with patch.object(u,"download",return_value=fixture("0.18.0")):
            with patch.object(u,"probe",side_effect=subprocess.TimeoutExpired("doctor",60)):
                with self.assertRaises(subprocess.TimeoutExpired):
                    u.prepare("0.17.0")
            self.assertFalse((self.root/u.PROBE).exists())
            self.assertEqual(live.read_bytes(),fixture())
            with patch.object(u,"probe",probe):
                prepared=u.prepare("0.17.0")
            self.assertEqual(live.read_bytes(),fixture())
            u.activate(prepared,"0.17.0")
        for expected in ["0.18.0","0.17.0"]:
            with u.selected("0.16.0") as path:
                self.assertIn(expected,(path/"diagnostics.py").read_text())
            self.assertFalse(path.exists())
            live.write_bytes(b"truncated")
        self.assertEqual(pending.read_bytes(),b"keep")
        with u.selected("0.19.0") as path:
            self.assertIsNone(path)

    @patch.object(u,"verify",lambda *args:None)
    def test_session_files_are_private_and_never_reused(self):
        (self.root/u.ACTIVE).write_bytes(fixture(extra=["catalog/discovery-v1.json"]))
        with u.selected("0.16.0") as first:
            self.assertEqual(first.parent, self.root)
            self.assertTrue(first.name.startswith("wb-session-"))
            with releases.session_files(first/"developer.py", "0.17.0") as extra:
                self.assertIsNone(extra)
            (first/"catalog/discovery-v1.json").write_bytes(b"changed")
            with u.selected("0.16.0") as second:
                self.assertNotEqual(first, second)
                self.assertEqual((second/"catalog/discovery-v1.json").read_bytes(), b"x")
            self.assertFalse(second.exists())
            self.assertTrue(first.exists())
        self.assertFalse(first.exists())

    @patch.object(u,"verify",lambda *args:None)
    def test_legacy_launcher_survives_cleanup_even_after_rollback_and_during_probe(self):
        for name in (u.ACTIVE, u.PREVIOUS, u.PROBE):
            with self.subTest(name=name):
                (self.root/u.ACTIVE).write_bytes(b"truncated")
                data = fixture(extra=["catalog/discovery-v1.json", "connect/web/reader.mjs", "http_body.py"])
                (self.root/name).write_bytes(data)
                original = self.root.parent / "wb-app-old"
                original.mkdir()
                u.unpack(*u.package(data), original)
                args = ["launch.py", "--probe-update", "doctor"] if name == u.PROBE else ["launch.py"]
                reader = sys.modules["http_body"]
                with patch.object(sys, "argv", args), patch.object(sys, "path", [str(original), *sys.path]):
                    with releases.session_files(original/"developer.py", "0.17.0") as path:
                        self.assertEqual(path.parent, self.root)
                        self.assertEqual(Path(sys.path[0]), path)
                        self.assertNotIn("http_body", sys.modules)
                        self.assertIs(u.checked_body, reader.checked_body)
                        shutil.rmtree(original)  # Simulate the system temp cleanup.
                        for file in ("catalog/discovery-v1.json", "connect/web/reader.mjs"):
                            self.assertEqual((path/file).read_bytes(), b"x")
                    self.assertFalse(path.exists())
                    self.assertIs(sys.modules["http_body"], reader)
                    self.assertEqual(Path(sys.path[0]), original)
                (self.root/name).unlink()

    def test_legacy_session_cannot_switch_build_or_accept_a_modified_archive(self):
        data = fixture()
        candidate = self.root/u.ACTIVE
        candidate.write_bytes(data)
        original = self.root.parent/"wb-app-old"
        original.mkdir()
        with patch.object(u, "verify", lambda *args: None):
            u.unpack(*u.package(data), original)
        with patch.object(sys, "path", [str(original), *sys.path]):
            def refused():
                with self.assertRaises(ValueError), releases.session_files(original/"developer.py", "0.17.0"):
                    self.fail("Unexpected replacement")
                self.assertEqual(Path(sys.path[0]), original)
                self.assertFalse(list(self.root.glob("wb-session-*")))
            refused()  # The fixture does not carry a valid signature.
            with patch.object(u, "verify", lambda *args: None):
                candidate.write_bytes(fixture("0.18.0"))
                refused()
                candidate.write_bytes(data)
                (original/"developer.py").write_bytes(b"changed")
                refused()
                with patch.object(sys, "argv", ["launch.py", "--probe-update", "doctor"]):
                    refused()  # A probe cannot fall through to the active application.

    @patch.object(u,"verify",lambda *args:None)
    def test_only_failed_version_can_be_restored(self):
        live = self.root/u.ACTIVE
        old = self.root/u.PREVIOUS
        old.write_bytes(fixture())
        live.write_bytes(fixture("0.18.0"))
        with patch.object(u.instance,"home",return_value=self.root.parent):
            self.assertFalse(u.rollback("0.16.0"))
            self.assertTrue(u.rollback("0.18.0"))
            self.assertEqual(live.read_bytes(),fixture())
            self.assertFalse(old.exists())
            self.assertTrue(u.rollback("0.17.0"))
            self.assertFalse(live.exists())
