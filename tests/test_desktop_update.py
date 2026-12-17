"""Exercise release acceptance and interruption without accessing the network or real profiles."""
import io
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import desktop_update as u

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
