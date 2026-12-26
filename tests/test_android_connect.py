import io
import json
from pathlib import Path
import sys
import tarfile
import threading
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import android_connect as android
import android_project as studio
from connect.android import assets
import connect_install
import instance
import offline_models as models
import project


class AndroidConnect(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.module = self.root / "wordbricks"
        self.cache = self.root / "translation-cache"
        self.cache.mkdir()
        home = patch.object(instance, "home", return_value=self.root)
        home.start()
        self.addCleanup(home.stop)
        links = patch.object(project, "LINK", self.root / "profile" / "projects.json")
        links.start()
        self.addCleanup(links.stop)
        data = io.BytesIO()
        worker = (b"await self.fetch(new URL('./bergamot-translator-worker.wasm', self.location))\n"
                  b"self.importScripts('bergamot-translator-worker.js')")
        with tarfile.open(fileobj=data, mode="w:gz") as packed:
            for name in models.RUNTIME_FILES:
                item = tarfile.TarInfo("package/" + name)
                blob = worker if name == "worker/translator-worker.js" else name.encode()
                item.size = len(blob)
                packed.addfile(item, io.BytesIO(blob))
        def pin(blob):
            digest = models.sha(blob)
            (self.cache / digest).write_bytes(blob)
            return dict(name="unused", size=len(blob), expectedSha256Hash=digest)
        runtime = patch.object(models, "RUNTIME", pin(data.getvalue()))
        runtime.start()
        self.addCleanup(runtime.stop)
        self.registry = {pair: {"model": pin(pair.encode()), "vocab": pin(b"shared")}
                         for pair in ("enru", "deen", "ende")}
        registry = patch.object(models, "MODELS", self.registry)
        registry.start()
        self.addCleanup(registry.stop)

    def test_consumers_ship_only_selected_pinned_routes(self):
        out = android.files(["enru", "deen", "enru"], fetch=None)
        model = json.loads(out["models.json"])
        self.assertEqual(set(model["models"]), {"enru", "deen"})
        registry = out[android.ASSETS + "routes.json"]
        self.assertNotIn(b"unused", registry)
        self.assertNotIn(b"self.fetch", out[android.ASSETS + "worker.js"])
        bridge = out[android.ASSETS + "bridge.html"]
        self.assertIn(b"default-src 'none'; connect-src 'self';", bridge)
        for action in (b"batch", b"discard", b"select", b"reset"):
            self.assertIn(b"action === '" + action + b"'", bridge)
        offline = next(out[name] for name in out if name.endswith("/WordBricksOffline.kt"))
        self.assertIn(b"blockNetworkLoads = true", offline)
        self.assertIn(b"shouldInterceptRequest", offline)
        self.assertNotIn(b"INTERNET", out["src/main/AndroidManifest.xml"])
        self.assertIn(b"Claim all\t", out[android.ASSETS + "interface.tsv"])
        self.assertIn(b"creativecommons.org/licenses/by-sa", out[android.ASSETS + "CORE.txt"])
        self.assertIn(b"MPL", out[android.ASSETS + "NOTICE.txt"])
        self.assertNotIn(b"Tesseract.js", out[android.ASSETS + "NOTICE.txt"])
        android.export(self.module, out)
        self.assertEqual(connect_install.embedded(self.root), {})
        (self.root / "settings.gradle.kts").write_text('include(":wordbricks")')
        (self.root / "app").mkdir()
        (self.root / "app/build.gradle.kts").write_text('implementation(project(":wordbricks"))')
        self.assertEqual(connect_install.embedded(self.root), {"Android": self.module / android.LOCK})
        built = self.module / "build" / "generated"
        assets.build(model, built, self.cache, True)
        selected = {v for slots in json.loads(registry).values() for v in slots.values()}
        self.assertEqual({p.name for p in (built / "wordbricks").iterdir()}, selected | {"translator.wasm"})
        entry = self.registry["enru"]["model"]["expectedSha256Hash"]
        (self.cache / entry).write_bytes(b"oops")
        with self.assertRaisesRegex(ValueError, "verified"):
            assets.build(model, built, self.cache, True)
        self.assertEqual((built / "wordbricks" / entry).read_bytes(), b"enru")
        assets.build(json.loads(android.files(["deen"], fetch=None)["models.json"]), built, self.cache, True)
        self.assertFalse((built / "wordbricks" / entry).exists())

    def host(self, suffix=".kts"):
        app = self.root / "app"
        app.mkdir()
        files = self.root / ("settings.gradle" + suffix), app / ("build.gradle" + suffix)
        files[0].write_bytes(b'\xef\xbb\xbfinclude(":app")\r\n')
        files[1].write_bytes(b'plugins { id("com.android.application") }\n// author text')
        return files

    def test_wizard_previews_then_updates_only_the_selected_routes(self):
        settings, app = self.host()
        self.assertTrue(studio.candidate(self.root))
        plan = studio.preview(self.root)
        self.assertFalse(self.module.exists())
        self.assertEqual(plan.models, ["enru"])
        self.assertEqual(len(plan.edits), 2)
        self.assertEqual(len(studio.assets(["enru", "deen"])), 3)
        with patch("subprocess.run", side_effect=AssertionError), patch("subprocess.Popen", side_effect=AssertionError):
            out = studio.prepare(["enru", "deen"], True, threading.Event(), fetch=None)
            studio.apply(plan, out)
        self.assertEqual(settings.read_bytes(), b'\xef\xbb\xbfinclude(":app")\r\n\r\ninclude(":wordbricks")\r\n')
        self.assertIn(b"// author text\n", app.read_bytes())
        self.assertEqual(project.connections()[0]["folder"], str(self.root))
        self.assertTrue(connect_install.link_existing(self.root))
        installed = studio.preview(self.root)
        self.assertEqual(installed.edits, [])
        self.assertEqual(installed.models, ["deen", "enru"])
        self.assertFalse((self.root / "wordbricks.json").exists())
        studio.apply(installed, android.files(["ende"], fetch=None))
        self.assertEqual(studio.preview(self.root).models, ["ende"])
        self.assertEqual(app.read_bytes().count(b'project(":wordbricks")'), 1)
        project.forget(self.root)
        self.assertEqual(project.connections(), [])
        self.assertTrue(studio.installed(self.root))

    def test_groovy_and_custom_scripts_avoid_duplicate_or_unsafe_changes(self):
        settings, app = self.host("")
        settings.write_bytes(b"include ':app', ':wordbricks'\n")
        app.write_bytes(b"dependencies {\n    implementation project(':wordbricks')\n}\n")
        self.assertFalse(studio.preview(self.root).edits)
        app.write_bytes(b"// implementation project(':wordbricks')\n")
        with self.assertRaises(ValueError):
            studio.preview(self.root)
        app.write_bytes(b'plugins { id("com.android.application") }')
        (self.root / "pubspec.yaml").touch()
        self.assertFalse(studio.candidate(self.root))
        (self.root / "pubspec.yaml").unlink()
        (self.root / "settings.gradle.kts").touch()
        with self.assertRaises(ValueError):
            studio.preview(self.root)

    def test_local_changes_during_model_preparation_cancel_the_write(self):
        settings, app = self.host()
        fresh = studio.preview(self.root)
        out = android.files(["enru"], fetch=None)
        settings.write_bytes(b'include(":app", ":another")')
        with self.assertRaises(ValueError):
            studio.apply(fresh, out)
        self.assertFalse(self.module.exists())
        self.assertNotIn(b"wordbricks", app.read_bytes())
        studio.apply(studio.preview(self.root), out)
        plan = studio.preview(self.root)
        existing = self.module / "assets.py"
        existing.write_bytes(b"# keep me")
        with self.assertRaises(ValueError):
            studio.apply(plan, out)
        self.assertEqual(existing.read_bytes(), b"# keep me")
        self.assertIn(b'":another"', settings.read_bytes())

    def test_profile_failure_restores_both_gradle_files_and_old_module(self):
        settings, app = self.host()
        before = settings.read_bytes(), app.read_bytes()
        output = android.files(["enru"], fetch=None)
        with patch.object(project, "remember", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                studio.apply(studio.preview(self.root), output)
            self.assertFalse(self.module.exists())
            self.assertEqual(before, (settings.read_bytes(), app.read_bytes()))
            android.export(self.module, output)
            folder = self.module / "build"
            folder.mkdir()
            (folder / "existing").write_bytes(b"compiled")
            with self.assertRaises(OSError):
                studio.apply(studio.preview(self.root), android.files(["deen"], fetch=None))
            self.assertEqual((folder / "existing").read_bytes(), b"compiled")
            self.assertEqual(studio.preview(self.root).models, ["enru"])
            self.assertEqual(before, (settings.read_bytes(), app.read_bytes()))
            self.assertFalse(project.LINK.exists())

    def test_cancellation_prevents_model_request(self):
        cancelled = threading.Event()
        cancelled.set()
        with self.assertRaises(InterruptedError):
            studio.prepare(["enru"], True, cancelled, fetch=lambda *args: self.fail("Network request"))
        self.assertFalse(self.module.exists())

    def test_updates_retain_selected_pairs_but_never_replace_local_edits(self):
        two = android.files(["enru", "deen"], fetch=None)
        one = android.files(["enru"], fetch=None)
        android.export(self.module, two)
        artifact = self.module / "build/test"
        artifact.parent.mkdir()
        artifact.write_bytes(b"gradle")
        with patch.object(sys, "argv", ["android_connect.py", str(self.module), "--update", "--offline"]):
            android.main()
        self.assertEqual(android.verify_existing(self.module)["models"], ["deen", "enru"])
        with self.assertRaisesRegex(ValueError, "update"):
            android.export(self.module, one)
        android.export(self.module, one, update=True)
        self.assertEqual(artifact.read_bytes(), b"gradle")
        source = self.module / "build.gradle.kts"
        source.write_text("my edits")
        with self.assertRaisesRegex(ValueError, "Local edits"):
            android.export(self.module, two, update=True)
        self.assertEqual(source.read_text(), "my edits")

    def test_rollback_keeps_existing_module_and_build_outputs(self):
        one = android.files(["enru"], fetch=None)
        android.export(self.module, one)
        artifact = self.module / "build/result"
        artifact.parent.mkdir()
        artifact.write_bytes(b"original")
        rename = Path.rename
        def interrupt(path, new):
            if path.name == "new" and new == self.module:
                raise OSError("injected write failure")
            return rename(path, new)
        with patch.object(Path, "rename", interrupt), self.assertRaisesRegex(OSError, "injected"):
            android.export(self.module, android.files(["deen"], fetch=None), update=True)
        self.assertEqual(android.verify_existing(self.module), json.loads(one[android.LOCK]))
        self.assertEqual(artifact.read_bytes(), b"original")
        with self.assertRaisesRegex(ValueError, "path"):
            android.export(self.module, {**android.files(["deen"], fetch=None), "../bad": b"no"}, update=True)
        self.assertFalse((self.root / "bad").exists())
        self.assertEqual(android.verify_existing(self.module), json.loads(one[android.LOCK]))

    def test_missing_or_untrusted_inputs_fail_closed(self):
        with self.assertRaises(ValueError):
            android.files(["zzzz"], fetch=None)
        with self.assertRaises(ValueError):
            assets.load(self.registry["enru"]["model"], self.root / "empty", False)
        with self.assertRaises(ValueError):
            android.files(["enru"], cache=self.root / "empty", fetch=None)
        self.assertFalse(self.module.exists())
