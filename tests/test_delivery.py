"""Local package checks. Never use the publisher's key or install into a real profile."""
import hashlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import diagnostics
import desktop_update
import install
import publisher


class Delivery(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.sdk = diagnostics.SDK
        self.source = self.root / ("WordBricks-"+self.sdk+".zip")
        self.source.write_bytes(b"source")
        self.zip = self.root / "WordBricks-Windows-x64.zip"
        self.zip.write_bytes(b"portable")
        self.file = self.root / publisher.STATEMENT
        self.sig = self.root / publisher.SIGNATURE
        self.sig.write_bytes(b"x"*384)
        self.data = publisher.statement(self.sdk,"a"*40,"3.14.11","b"*64,
                                      publisher.digest(self.source),publisher.digest(self.zip),"c"*64)
        self.file.write_bytes(self.data)

    def test_external_publisher_key_matches_the_pinned_bootstrap(self):
        import base64
        root=Path(__file__).resolve().parents[1]
        lines=(root/"tools/publisher.pem").read_text(encoding="ascii").splitlines()
        self.assertEqual(lines[0],"-----BEGIN PUBLIC KEY-----")
        self.assertEqual(lines[-1],"-----END PUBLIC KEY-----")
        key=base64.b64decode("".join(lines[1:-1]),validate=True)
        # SPKI with RSA-3072, a positive modulus and exponent 65537.
        prefix=bytes.fromhex("308201a2300d06092a864886f70d01010105000382018f003082018a0282018100")
        self.assertEqual(key,prefix+desktop_update.PUBLIC.to_bytes(384,"big")+bytes.fromhex("0203010001"))

    def test_refuse_before_trusting_the_archive_or_claimed_version(self):
        self.assertLess(len(self.data),512)
        self.assertTrue(self.data.startswith(desktop_update.DOMAIN+b"bundles-v1\n"))
        with self.assertRaises(ValueError):
            publisher.check_zip(self.zip,self.sdk)
        with patch.object(desktop_update,"verify") as verify:
            self.assertEqual(publisher.check_zip(self.zip,self.sdk)["kind"],"windows")
            verify.assert_called_once_with(self.data,b"x"*384)
            self.assertEqual(publisher.check_zip(self.source,self.sdk)["kind"],"source")
            major,minor,patch_version = map(int,self.sdk.split("."))
            for version in (f"{major}.{minor-1}.{patch_version}",f"{major}.{minor+1}.{patch_version}"):
                with self.assertRaises(ValueError):
                    publisher.check_zip(self.zip,version)
            self.zip.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                publisher.check_zip(self.zip,self.sdk)

    def test_setup_instructions_pin_the_release_before_any_launch(self):
        prompts=Path("PROMPT.md").read_text(encoding="utf-8")
        blocks=prompts.split("```text\n")[1:]
        languages = ("Русский", "English", "Français", "O‘zbek", "Deutsch", "日本語", "Қазақша")
        self.assertEqual(len(blocks),len(languages))
        for name in languages:
            self.assertEqual(prompts.count("## "+name+"\n\n```text\n"),1)
        key="6b0df0d8cf32bdf9905583d5d94da6f6ac30b89cd42c3eabd3c6ea00d9af46db"
        for part in blocks:
            content=part.split("```")[0]
            self.assertIn(diagnostics.REPO+"/releases/tag/v"+self.sdk,content)
            self.assertIn(key,content)
            self.assertIn("SECURITY.md",content)
            self.assertIn("WordBricks-Windows-x64.zip",content)
            self.assertIn("WordBricks-"+self.sdk+".zip",content)
        for path in ["PROMPT.md","README.md","SECURITY.md"]:
            content=Path(path).read_text(encoding="utf-8")
            self.assertNotIn("/releases/latest",content)
            self.assertNotIn("WordBricks-Setup-x64.exe",content)
        self.assertIn(key,Path("SECURITY.md").read_text(encoding="utf-8"))

    def test_first_download_both_platforms_bind_the_same_publisher_tag_and_build(self):
        security=Path("SECURITY.md").read_text(encoding="utf-8")
        quick=security.split("### Быстрая проверка",1)[1].split("### Пошаговая проверка",1)[0]
        for lang in ("sh","powershell"):
            block=quick.split("```"+lang+"\n",1)[1].split("```",1)[0]
            for required in (diagnostics.SDK, diagnostics.REPO, "WordBricks-release.sig","SHA256SUMS",
                             "6b0df0d8cf32bdf9905583d5d94da6f6ac30b89cd42c3eabd3c6ea00d9af46db",
                             "release verify ", "release verify-asset ", "attestation verify ",
                             "--source-digest", "--source-ref refs/heads/main", "--deny-self-hosted-runners",
                             ".github/workflows/windows-setup.yml"):
                self.assertIn(required,block)
            self.assertGreater(block.index("VERIFIED "),block.index("attestation verify "))
            self.assertIn("-eq 384" if lang=="sh" else "$sig.Length -ne 384",block)
            for forbidden in ("Invoke-Expression", "Bypass", "Install.cmd", "launch.py", "Expand-Archive"):
                self.assertNotIn(forbidden,block)

    def test_strict_metadata_and_partial_download(self):
        with patch.object(desktop_update,"verify"):
            for value in [self.data+b"\n", b"fake", self.data.replace(b"bundles-v1",b"desktop"),
                          self.data.replace(b"a"*40,b"/"*40),b"x"*513]:
                self.file.write_bytes(value)
                with self.assertRaises(ValueError):
                    publisher.check_zip(self.zip,self.sdk)
            self.file.write_bytes(self.data)
            self.sig.unlink()
            with self.assertRaises((OSError,ValueError)):
                publisher.check_zip(self.zip,self.sdk)

    def test_runtime_evidence_covers_python_and_all_runtime_files(self):
        files={"runtime/python314.dll":"a"*64,"runtime/Lib/http/client.py":"b"*64,"developer.py":"d"*64}
        base=install.runtime_digest(files)
        self.assertEqual(base,install.runtime_digest(dict(files,other="x")))
        self.assertNotEqual(base,install.runtime_digest({**files,"runtime/Lib/http/client.py":"a"*64}))
        self.assertNotEqual(base,install.runtime_digest({"runtime/python314.dll":"a"*64}))
        self.assertEqual(base,install.runtime_digest(dict(reversed(list(files.items())))))

    def test_client_runtime_excludes_unused_database_and_xz(self):
        from tools import windows_portable as windows
        data = io.BytesIO()
        required = {"Lib/zipfile/__init__.py","DLLs/_ssl.pyd","DLLs/_tkinter.pyd","python.exe"}
        excluded = {"DLLs/sqlite3.dll","DLLs/_sqlite3.pyd","Lib/sqlite3/dbapi2.py","Lib/dbm/sqlite3.py",
                    "DLLs/_lzma.pyd","Lib/lzma.py","Lib/compression/lzma.py"}
        with zipfile.ZipFile(data, "w") as archive:
            for key in required | excluded:
                archive.writestr(key,b"fixture")
        with patch.object(windows,"DIGEST",hashlib.sha256(data.getvalue()).hexdigest()):
            entries = dict(windows.runtime(data.getvalue()))
        self.assertEqual(set(entries), required | {"python314._pth","SOURCE.txt"})
        self.assertIn(b"SQLite",entries["SOURCE.txt"])

    def test_incomplete_core_pack_fails_before_signing(self):
        from tools import desktop_release
        root = Path(__file__).resolve().parents[1]
        with zipfile.ZipFile(self.source, "w") as archive:
            for name in sorted(desktop_update.REQUIRED | set(desktop_release.catalog_files())):
                archive.write(root / name, self.source.stem + "/" + name)
        with patch("subprocess.check_output") as signer:
            with self.assertRaisesRegex(ValueError, "Incomplete Core runtime: catalog/core-game"):
                desktop_release.build(self.source)
            signer.assert_not_called()
        self.assertFalse((self.root / desktop_update.NAME).exists())

    def test_echo_cursors_and_comparison_reach_desktop_updates_and_windows(self):
        from tools import desktop_release, windows_portable
        root = Path(__file__).resolve().parents[1]
        cursors = {"brand/echo.cur", "brand/echo-select.cur",
                   "brand/echo-mac.cur", "brand/echo-select-mac.cur"}
        layers = {f"brand/reader/{code}{suffix}.png" for code in ("ja","ru","en","de","fr","kk","uz","scene")
                  for suffix in ("", "-hd")}
        icons = {f"brand/ui/{name}.{ext}" for ext in ("svg", "png")
                 for name in ("phrases", "words", "audit", "status", "shield", "spark", "meter",
                              "power", "bolt", "package", "stack", "download", "search", "refresh", "folder")}
        icons.add("brand/ui/checked-content.svg")
        expected = cursors | layers | icons | {"catalog/desktop.json", "desktop_reader.py", "desktop_home.py",
                                              "catalog/core.json", "catalog/ui.json", "connect/expressions.json"}
        expected.update({"catalog/core-game.json", "core_library.py", "core_assets.py", "game_project.py",
                         *desktop_release.catalog_files(),
                         "local_catalog.py", "wordbricks.py", "project.py", "catalog/languages.json"})
        expected.update({"catalog/shared.json", "shared_library.py", "library_store.py", "localizer.py", "translation_queue.py",
                         "tools/connect_snapshot.py", "connect_install.py",
                         "connect/web/catalog.mjs", "connect/flutter/lib/flutter_locale.dart",
                         "tools/preview_library.py", "tools/local_demo.py", "web/review.html", "web/review.css",
                         "web/review.js", "examples/language-zh-Hans.json", "examples/reader.bindings.json",
                         "examples/reader_ru.json", "python/wordbricks_game.py", "connect/web/text.mjs",
                         "connect/web/expressions.mjs", "brand/sdk.png"})
        expected.update({"android_project.py", "desktop_android.py", "android_connect.py",
                         "connect/android/assets.py", "connect/android/build.gradle.kts",
                         "connect/android/interface.tsv", "connect/android/src/main/AndroidManifest.xml",
                         "connect/flutter/offline/bridge.html"})
        expected.update(path.relative_to(root).as_posix() for path in (root / "connect/android/src").rglob("*.kt"))
        with zipfile.ZipFile(self.source, "w") as z:
            for name in sorted(desktop_update.REQUIRED | expected):
                z.write(root / name, self.source.stem + "/" + name)
        update = desktop_release.archive_bytes(self.source)
        with zipfile.ZipFile(io.BytesIO(update)) as z:
            self.assertEqual(z.getinfo("catalog/core.json").compress_type,zipfile.ZIP_BZIP2)
            for path in ("catalog/core.json", "catalog/ui.json", "connect/expressions.json"):
                self.assertEqual(z.read(path),(root/path).read_bytes())
        with patch.object(windows_portable, "runtime", return_value=[("python.exe", b"fixture")]), \
                patch("builtins.print"):
            portable = windows_portable.build(self.source, b"fixture")
        with zipfile.ZipFile(io.BytesIO(update)) as app, zipfile.ZipFile(portable) as windows:
            for name in expected:
                original = (root / name).read_bytes()
                if name.endswith("-hd.png"):
                    self.assertNotIn(name, app.namelist())
                else:
                    self.assertEqual(app.read(name), original)
                self.assertEqual(windows.read(portable.stem + "/" + name), original)
        from desktop_reader import hd_layers, previous_hd_layers
        layers_hd = hd_layers(root/"brand"/"reader")
        self.assertEqual(set(layers_hd), {"de","en","fr","ja","kk","ru","scene","uz"})
        self.assertEqual(hd_layers(self.root), {})
        previous = self.root / desktop_update.PREVIOUS
        with zipfile.ZipFile(previous, "w") as bundle:
            for name, data in layers_hd.items():
                bundle.writestr("brand/reader/" + name + "-hd.png", data)
        with patch.object(desktop_update, "folder", return_value=self.root):
            self.assertEqual(previous_hd_layers(), {})  # unsigned
            with patch.object(desktop_update, "package", return_value=("0.31.0",previous.read_bytes())):
                self.assertEqual(previous_hd_layers(), layers_hd)
            with patch.object(desktop_update, "package", return_value=(self.sdk, update)):
                self.assertEqual(previous_hd_layers(), {})  # standard only
        size = desktop_release.package_size(update, 1800000000)
        self.assertEqual(size, len(update) + len(self.sdk) + 525)
        with patch.object(desktop_release, "BUDGET", size - 1), self.assertRaisesRegex(ValueError, "budget"):
            desktop_release.archive_bytes(self.source, timestamp=1800000000)
        with patch.object(desktop_update, "MAX", size - 1), self.assertRaisesRegex(ValueError, "size limit"):
            desktop_release.archive_bytes(self.source, timestamp=1800000000)

    def test_portable_zip_reproducible_for_identical_inputs_and_runtime_provenance(self):
        from tools import windows_portable as windows
        runtime={"python.exe":b"exe","pythonw.exe":b"pythonw","python314.dll":b"dll","Lib/http/client.py":b"http"}
        with zipfile.ZipFile(self.source,"w") as archive:
            for name,data in [("diagnostics.py",'SDK = "'+self.sdk+'"'),("launch.py","launch"),
                              ("Windows.cmd",'set "WB_PORTABLE=0"'),("first_run.py","first")]:
                archive.writestr(self.source.stem+"/"+name,data)
        with patch.object(windows,"runtime",return_value=tuple(runtime.items())),patch("builtins.print"):
            out = windows.build(self.source,b"fixture")
            expected = out.read_bytes()
            self.assertEqual(windows.build(self.source,b"fixture").read_bytes(), expected)
        import json
        with zipfile.ZipFile(io.BytesIO(expected)) as archive:
            index = json.loads(archive.read(out.stem+"/"+install.INDEX))
        self.assertEqual(index["runtime"]["version"],windows.PYTHON)
        self.assertEqual(index["runtime"]["source"],windows.DIGEST)
        self.assertEqual(index["runtime"]["sha256"],install.runtime_digest(index["files"]))
        self.assertEqual(index["files"]["runtime/python314.dll"],hashlib.sha256(b"dll").hexdigest())


class Offline(unittest.TestCase):
    def test_independent_local_archive_and_standalone_demo(self):
        import base64
        import re
        from tools import local_demo
        with tempfile.TemporaryDirectory() as tmp:
            archive, page = local_demo.build(Path(tmp))
            raw = page.read_bytes()
            html = raw.decode()
            self.assertIn("connect-src 'none'",html)
            self.assertIn("default-src 'none'",html)
            self.assertIn(diagnostics.SDK,html)
            self.assertIn('雨が降ってきた。',html)
            self.assertIn('Начался дождь.',html)
            self.assertNotIn("localStorage",html)
            self.assertNotIn("fetch(",html)
            self.assertNotIn("https://",html)
            for tag in ("script", "style"):
                body, = re.findall(r"<"+tag+r"(?: type=.module.)?>(.+?)</"+tag+r">",html,re.S)
                encoded=base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
                self.assertIn(tag+"-src 'sha256-"+encoded+"'",html)
            with zipfile.ZipFile(archive) as z:
                self.assertEqual(z.read(archive.stem+"/index.html"),raw)
                self.assertEqual(set(z.namelist()),{archive.stem+"/"+name for name in
                    ("index.html","LICENSE","wordbricks-local.mjs","README.md")})
                module=z.read(archive.stem+"/wordbricks-local.mjs")
                for token in (b'fetch(',b'globalThis.Translator',b'XMLHttpRequest',b'import ',b'setInterval(',b'localStorage'):
                    self.assertNotIn(token,module)
            before=archive.read_bytes()
            self.assertEqual(local_demo.build(Path(tmp))[0].read_bytes(),before)


class ReleaseSet(unittest.TestCase):
    def test_manifest_rechecks_exact_asset_list_and_never_accepts_an_exe(self):
        from tools import release_assets as release
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name in release.unsigned():
                (root/name).write_bytes(name.encode())
            self.assertIn("WordBricks-Windows-x64.zip",release.unsigned())
            self.assertIn("WordBricks-Local.html",release.unsigned())
            self.assertIn("WordBricks-Volunteer.html",release.unsigned())
            self.assertIn("WordBricks-"+diagnostics.SDK+".zip",release.unsigned())
            self.assertNotIn(desktop_update.NAME,release.unsigned())
            baseline=release.checksums(root,release.unsigned())
            (root/"WordBricks-Setup-x64.exe").write_bytes(b"not part of this release")
            with self.assertRaises(ValueError):
                release.require_files(root,release.unsigned())
            (root/"WordBricks-Setup-x64.exe").unlink()
            release.require_files(root,release.unsigned())
            (root/"WordBricks-Local.html").write_bytes(b"modified")
            self.assertNotEqual(baseline,release.checksums(root,release.unsigned()))

    def test_candidate_rebuild_neither_publishes_nor_accesses_signer(self):
        from tools import release_assets as release
        def build(directory,commit,runtime):
            for name in release.unsigned():
                if name.endswith(".zip"):
                    with zipfile.ZipFile(directory/name,"w") as archive:
                        archive.writestr("example", b"example")
                else:
                    (directory/name).write_bytes(b"example")
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            build(root,"a"*40,None)
            with (patch.object(release,"build",side_effect=build),
                  patch.object(release,"attest") as attest,
                  patch.object(release.desktop_release,"build") as signer,
                  patch.object(release,"check_contents",return_value="b"*64)):
                self.assertEqual(release.compare(root,"a"*40,None),"b"*64)
                (root/release.DEMO).write_bytes(b"other")
                with self.assertRaises(ValueError):
                    release.compare(root,"a"*40,None)
                attest.assert_not_called()
                signer.assert_not_called()

    def test_attested_release_requires_exact_repository_and_source_revision(self):
        from tools import release_assets as release
        with patch.object(release.subprocess,"run") as call:
            release.attest(Path("WordBricks-Local.html"),"a"*40)
            command=call.call_args.args[0]
            self.assertIn("--deny-self-hosted-runners",command)
            self.assertEqual(command[command.index("--source-digest")+1],"a"*40)
            self.assertEqual(command[command.index("--source-ref")+1],"refs/heads/main")
            self.assertEqual(command[command.index("--signer-workflow")+1],
                             diagnostics.REPO+"/.github/workflows/windows-setup.yml")
            self.assertTrue(call.call_args.kwargs["check"])

    def test_statement_matches_actual_bytes_and_rejects_a_mixed_set(self):
        from tools import release_assets as release
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name in release.unsigned() | {desktop_update.NAME}:
                (root/name).write_bytes(name.encode())
            s=release.checksums(root,release.unsigned() | {desktop_update.NAME})
            (root/publisher.CHECKSUMS).write_bytes(s)
            signed=publisher.statement(diagnostics.SDK,"a"*40,"3.14.11","b"*64,
                publisher.digest(root/("WordBricks-"+diagnostics.SDK+".zip")),publisher.digest(root/release.WINDOWS),
                hashlib.sha256(s).hexdigest())
            (root/publisher.STATEMENT).write_bytes(signed)
            (root/publisher.SIGNATURE).write_bytes(b"x"*384)
            with patch.object(desktop_update,"verify"),patch.object(release,"check_contents",return_value="b"*64):
                release.verify(root,"a"*40)
                with self.assertRaises(ValueError):
                    release.verify(root,"d"*40)
                (root/"WordBricks-Local.html").write_bytes(b"unexpected")
                with self.assertRaises(ValueError):
                    release.verify(root,"a"*40)
