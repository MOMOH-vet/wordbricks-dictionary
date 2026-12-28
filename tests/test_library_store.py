"""Offline library updates across versions, corruption and concurrent installs."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import library_store as store
from instance import exclusive
from local_catalog import encode, sha
from shared_library import Library, bundled, read_json
import localizer


class PartialUpdate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = self.root/"reader"
        self.base = bundled(extended=False)
        batch = localizer.extend(self.base, read_json("examples/language-zh-Hans.json"))
        self.zh = localizer.approve(self.base, batch, sha(encode(batch)))
        self.full = self.root/"full"
        self.extra = self.root/"extra"
        self.version = store.package(self.base, self.full)
        self.delta = store.package(self.zh, self.extra, previous=self.base)

    def initial(self):
        result = store.install_folder(self.cache, self.full, self.version["sha256"])
        self.assertEqual(result["downloaded"], self.version["blocks"])
        self.assertEqual(store.load(self.cache).document(), self.base.document())

    def edit(self):
        doc = self.base.document()
        doc["entries"]["account.sign_out"]["terms"]["en"] = "Log out"
        changed = Library.parse(doc)
        patch_dir = self.root/"edit"
        info = store.package(changed, patch_dir, previous=self.base)
        store.install_folder(self.cache, patch_dir, info["sha256"])
        return changed

    def test_prune_requires_current_preview_and_preserves_other_files_and_readers(self):
        self.initial()
        reader = store.load(self.cache)
        before = store.prune(self.cache)
        self.assertEqual(before["blocks"], 0)
        old = read_json(self.cache/"manifest.json")
        changed = self.edit()
        self.assertEqual(store.prune(self.cache)["blocks"], 0)  # Keep one rollback.
        doc = changed.document()
        doc["entries"]["account.sign_out"]["terms"]["en"] = "Sign me out"
        again = Library.parse(doc)
        patch_dir = self.root/"edit-again"
        info = store.package(again, patch_dir, previous=changed)
        store.install_folder(self.cache, patch_dir, info["sha256"])
        changed = again
        latest = read_json(self.cache/"manifest.json")
        folder = self.cache/"blocks"
        foreign = encode({"foreign.block":"keep"})
        keep = {"notes.txt":b"keep", sha(foreign)+".json":foreign, "a"*64+".json":b"unrelated"}
        for name, raw in keep.items():
            (folder/name).write_bytes(raw)
        files = set(folder.iterdir())
        preview = store.prune(self.cache)
        self.assertFalse(preview["applied"])
        self.assertEqual(preview["blocks"], 1)
        self.assertGreater(preview["bytes"], 0)
        with self.assertRaisesRegex(ValueError, "stale"):
            store.prune(self.cache, confirm=before["plan"])
        self.assertEqual(set(folder.iterdir()), files)
        applied = store.prune(self.cache, confirm=preview["plan"])
        self.assertEqual(applied, dict(preview, applied=True))
        self.assertEqual(len(list(folder.iterdir())), len(files)-1)
        for name, raw in keep.items():
            self.assertEqual((folder/name).read_bytes(), raw)
        self.assertEqual(store.prune(self.cache)["blocks"], 0)
        with self.assertRaisesRegex(ValueError, "stale"):
            store.prune(self.cache, confirm=preview["plan"])
        self.assertEqual(reader.resolve("account.sign_out", "ru", "Выйти", "en"), "Sign out")
        self.assertEqual(store.load(self.cache).document(), changed.document())
        # A reader can pick up the old pointer immediately before cleanup.
        with patch.object(store, "_active", side_effect=[old, latest]):
            self.assertEqual(store.load(self.cache).revision, changed.revision)

    def test_prune_refuses_empty_locked_or_damaged_cache(self):
        with self.assertRaisesRegex(ValueError, "No active"):
            store.prune(self.cache)
        self.assertFalse(self.cache.exists())
        self.initial()
        self.edit()
        preview = store.prune(self.cache)
        folder = self.cache/"blocks"
        files = set(folder.iterdir())
        with exclusive(self.cache/".library.lock") as locked:
            self.assertTrue(locked)
            with self.assertRaisesRegex(ValueError, "running"):
                store.prune(self.cache, confirm=preview["plan"])
        active = read_json(self.cache/"manifest.json")
        digest = next(iter(active["blocks"].values()))["sha256"]
        (folder/(digest+".json")).write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "Damaged"):
            store.prune(self.cache, confirm=preview["plan"])
        self.assertEqual(set(folder.iterdir()), files)

    def test_confirmed_rollback_survives_failure_and_reuses_the_previous_blocks(self):
        self.initial()
        with self.assertRaisesRegex(ValueError, "No previous"):
            store.rollback(self.cache)
        edited = self.edit()
        plan = store.rollback(self.cache)
        self.assertFalse(plan["applied"])
        self.assertEqual(plan["previous"], self.base.revision)
        self.assertEqual(plan["current"], edited.revision)
        original = Path.replace
        def fail_activation(path, dest):
            if dest == (self.cache/"manifest.json").resolve():
                raise OSError("disk full")
            return original(path, dest)
        with patch.object(Path, "replace", fail_activation), self.assertRaises(OSError):
            store.rollback(self.cache, confirm=plan["plan"])
        self.assertEqual(store.load(self.cache).revision, edited.revision)
        self.assertEqual(store.rollback(self.cache), plan)
        self.assertTrue(store.rollback(self.cache, confirm=plan["plan"])["applied"])
        self.assertEqual(store.load(self.cache).revision, self.base.revision)
        with self.assertRaisesRegex(ValueError, "stale"):
            store.rollback(self.cache, confirm=plan["plan"])
        self.assertEqual(store.prune(self.cache)["blocks"], 0)
        store.rollback(self.cache, confirm=store.rollback(self.cache)["plan"])
        self.assertEqual(store.load(self.cache).revision, edited.revision)

    def test_broken_previous_never_replaces_good_active_edition(self):
        self.initial()
        old = set((self.cache/"blocks").iterdir())
        edited = self.edit()
        prior = store.rollback(self.cache)
        active = store._validate(read_json(self.cache/"manifest.json"))
        retired, = [file for file in old if file.stem not in active]
        retired.write_bytes(b"bad")
        with self.assertRaises(ValueError):
            store.rollback(self.cache, confirm=prior["plan"])
        self.assertEqual(store.load(self.cache).revision, edited.revision)

    def test_pinned_https_download_and_skipped_versions(self):
        import io
        source = "https://example.org/reviewed/manifest.json"
        self.initial()
        edited = self.edit()
        seen = []
        def fetch(url, timeout):
            filename = url.removeprefix("https://example.org/reviewed/")
            seen.append(filename)
            stream = io.BytesIO((self.full/filename).read_bytes())
            stream.status, stream.headers = 200, {}
            return stream
        with patch("urllib.request.build_opener") as make:
            make.return_value.open.side_effect = fetch
            for url in ("http://example.org/manifest.json", "https://user@example.org/manifest.json",
                        source+"?token=x", "https://example.org/../manifest.json", "file:///manifest.json"):
                with self.assertRaises(ValueError):
                    store.fetch_package(self.cache,url,self.version["sha256"])
            self.assertFalse(seen)
            with self.assertRaises(ValueError):
                store.fetch_package(self.cache,source,self.version["sha256"],replace_from="a"*64)
            self.assertEqual(seen, ["manifest.json"])
            # A complete snapshot can skip a version, without fetching blocks in the cache.
            same = store.fetch_package(self.cache,source,self.version["sha256"],replace_from=edited.revision)
            self.assertEqual(same["downloaded"], 0)
            self.assertEqual(store.load(self.cache).revision, self.base.revision)
            seen.clear()
            self.full = self.extra
            result = store.fetch_package(self.cache,source,self.delta["sha256"])
            self.assertEqual(len(seen), self.delta["blocks"]+1)
            self.assertEqual(result["downloaded"], self.delta["blocks"])
            self.assertEqual(store.load(self.cache).revision, self.zh.revision)

    def test_new_language_one_edit_and_empty_update(self):
        self.initial()
        manifest = read_json(self.extra/"manifest.json")
        # Extra Core terms add two pinned references. They never repack
        # the seven existing columns or store the entire dictionary.
        self.assertTrue(all(name.startswith(("zh-Hans:", "refs:")) for name in manifest["blocks"]))
        self.assertEqual(sum(name.startswith("zh-Hans:") for name in manifest["blocks"]), 16)
        refs = sum(name.startswith("refs:") for name in manifest["blocks"])
        self.assertIn(refs, (1,2))
        self.assertEqual(self.delta["reused"], self.version["blocks"])
        self.assertLess(self.delta["manifestBytes"], self.version["manifestBytes"])
        store.install_folder(self.cache, self.extra, self.delta["sha256"])
        self.assertEqual(store.load(self.cache).document(), self.zh.document())
        doc = self.zh.document()
        doc["entries"]["account.sign_out"]["terms"]["zh-Hans"] = "注销登录"
        fixed = Library.parse(doc)
        package = self.root/"one"
        one = store.package(fixed, package, previous=self.zh)
        self.assertEqual(one["blocks"], 1)
        self.assertEqual(len(list(package.glob("*.json"))), 2)
        result = store.install_folder(self.cache, package, one["sha256"])
        self.assertEqual(result["downloaded"], 1)
        self.assertEqual(store.load(self.cache).document(), fixed.document())
        fetch = Mock(side_effect=AssertionError("Repeated download"))
        result = store.install(self.cache, (package/"manifest.json").read_bytes(), one["sha256"], fetch)
        self.assertFalse(result["changed"])
        fetch.assert_not_called()
        identical = store.package(fixed, self.root/"none", previous=fixed)
        self.assertEqual(identical["blocks"], 0)
        with self.assertRaises(ValueError):
            store.install_folder(self.cache, self.full, self.version["sha256"])
        self.assertEqual(store.load(self.cache).revision, fixed.revision)

    def test_untrusted_or_wrong_base_does_not_even_request_data(self):
        raw = (self.extra/"manifest.json").read_bytes()
        fetch = Mock(side_effect=AssertionError("Untrusted download"))
        with self.assertRaises(ValueError):
            store.install(self.cache, raw, self.version["sha256"], fetch)
        self.assertFalse(self.cache.exists())
        with self.assertRaises(ValueError):
            store.install(self.cache, raw, self.delta["sha256"], fetch)
        self.assertFalse((self.cache/"manifest.json").exists())
        self.initial()
        with exclusive(self.cache/".library.lock") as locked:
            self.assertTrue(locked)
            with self.assertRaises(ValueError):
                store.install(self.cache, raw, self.delta["sha256"], fetch)
        fetch.assert_not_called()

    def test_disconnect_late_tampering_and_failed_activation_leave_old_reader_intact(self):
        self.initial()
        old = (self.cache/"manifest.json").read_bytes()
        raw = (self.extra/"manifest.json").read_bytes()
        def disconnect(digest, size):
            if fetch.call_count > 2:
                raise ConnectionError("offline")
            return (self.extra/(digest+".json")).read_bytes()
        fetch = Mock(side_effect=disconnect)
        for callback, error in ((fetch, ConnectionError), (lambda h,n: b"x"*n, ValueError),
                                (lambda h,n: b"", ValueError)):
            with self.assertRaises(error):
                store.install(self.cache, raw, self.delta["sha256"], callback)
            self.assertEqual((self.cache/"manifest.json").read_bytes(), old)
            self.assertEqual(store.load(self.cache).revision, self.base.revision)
        bad = json.loads(raw)
        bad["revision"] = "a"*64
        payload = encode(bad)
        with self.assertRaisesRegex(ValueError, "after assembly"):
            store.install(self.cache, payload, sha(payload), lambda h,n:(self.extra/(h+".json")).read_bytes())
        original = Path.replace
        def fail_activation(path, dest):
            if dest == (self.cache/"manifest.json").resolve():
                raise OSError("disk full")
            return original(path, dest)
        with patch.object(Path, "replace", fail_activation), self.assertRaises(OSError):
            store.install_folder(self.cache, self.extra, self.delta["sha256"])
        self.assertEqual(store.load(self.cache).revision, self.base.revision)
        result = store.install_folder(self.cache, self.extra, self.delta["sha256"])
        self.assertEqual(result["downloaded"], 0)
        self.assertEqual(store.load(self.cache).revision, self.zh.revision)

    def test_repair_single_damage_and_reject_indirect_or_oversize_input(self):
        self.initial()
        file = next((self.cache/"blocks").iterdir())
        file.write_bytes(b"bad")
        with self.assertRaises(ValueError):
            store.load(self.cache)
        repaired = store.install_folder(self.cache, self.full, self.version["sha256"])
        self.assertEqual(repaired["downloaded"], 1)
        self.assertEqual(store.load(self.cache).revision, self.base.revision)
        for field, value in (("sha256", "../file"), ("size", store.MAX_PART+1), ("size", True)):
            delta = read_json(self.extra/"manifest.json")
            next(iter(delta["blocks"].values()))[field] = value
            raw = encode(delta)
            with self.assertRaises(ValueError):
                store.install(self.cache, raw, sha(raw), Mock(side_effect=AssertionError))
        link = next(f for f in self.extra.glob("*.json") if f.name != "manifest.json")
        original = link.rename(self.root/"outside.json")
        try:
            link.symlink_to(original)
        except OSError:
            self.skipTest("Link creation unavailable")
        with self.assertRaises(ValueError):
            store.install_folder(self.cache, self.extra, self.delta["sha256"])
        self.assertEqual(store.load(self.cache).revision, self.base.revision)

    def test_removed_keys_and_old_blocks_do_not_leak_into_current_edition(self):
        self.initial()
        doc = self.base.document()
        key = "account.sign_out"
        del doc["entries"][key]
        reduced = Library.parse(doc)
        delta = store.package(reduced, self.root/"removed", previous=self.base)
        store.install_folder(self.cache, self.root/"removed", delta["sha256"])
        self.assertEqual(store.load(self.cache).document(), reduced.document())
        self.assertIsNone(store.load(self.cache).resolve(key, "ru", "Выйти", "en"))
        self.assertEqual(self.base.resolve(key, "ru", "Выйти", "en"), "Sign out")
