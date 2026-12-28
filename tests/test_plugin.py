"""No model, live user profile, project installation or network required."""
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import local_catalog as catalog
import plugin_trials as trials
import plugin_scale as scale
from tools import package_plugin as pkg


class PluginPackage(unittest.TestCase):
    def test_fresh_checkout_without_archive_matches_the_release(self):
        files = pkg.entries()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for key in (*pkg.LIBRARY, "brand/sdk.png", "LICENSE", pkg.MARKET):
                (root / key).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(pkg.ROOT / key, root / key)
            directory = root / pkg.PLUGIN
            shutil.copytree(pkg.ROOT / pkg.PLUGIN, directory)
            with patch.object(pkg, "ROOT", root):
                self.assertEqual(files, pkg.entries())
                self.assertFalse((root / ".work").exists())
                pkg.refresh()
                self.assertEqual(files, pkg.entries())
                for key in ("catalog/dictionary.json", "catalog/core.json"):
                    original = (root / key).read_bytes()
                    changed = json.loads(original)
                    if key.endswith("core.json"):
                        changed["metadata"]["sources"]["attribution"] = "Changed source"
                    else:
                        changed["basic"]["sha256"] = "0"*64
                    (root / key).write_bytes(json.dumps(changed).encode())
                    with self.assertRaisesRegex(ValueError, "verified source archive"):
                        pkg.refresh()
                    (root / key).write_bytes(original)
                    self.assertEqual(files, pkg.entries())
                pkg.verify(pkg.build(root / "dist", pkg.entries()), files)
                extra = directory / "extra.txt"
                extra.write_text("Not part of the package")
                with self.assertRaisesRegex(ValueError, "Unexpected file"):
                    pkg.entries()
                extra.unlink()
                for key in ("assets/licenses.json", pkg.SCRIPTS + "library/core_library.py"):
                    (directory / key).write_bytes(b"changed")
                    with self.assertRaisesRegex(ValueError, "Stale plugin"):
                        pkg.entries()
                    (directory / key).write_bytes(files[key])
                next((directory / "assets/license-references").glob("*.json")).unlink()
                with self.assertRaisesRegex(ValueError, "Stale plugin|license reference"):
                    pkg.entries()

    def test_desktop_listing_and_locales(self):
        spec = json.loads(pkg.read(pkg.PLUGIN / "plugin.json"))
        ext = spec["extensions"]["com.openai"]
        self.assertEqual(spec["$schema"], "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json")
        self.assertEqual(ext["requires_local_executor"], True)
        info = ext["interface"]
        self.assertEqual(info["developerName"], spec["author"]["name"])
        self.assertEqual(info["websiteURL"], spec["homepage"])
        for key in ("supportURL", "websiteURL", "privacyPolicyURL"):
            self.assertTrue(info[key].startswith(spec["repository"] + "/"))
            self.assertLessEqual(len(info[key]), 1024)
        self.assertEqual(len(set(info["defaultPrompt"])), len(info["defaultPrompt"]))
        self.assertFalse(any("@" in prompt for prompt in info["defaultPrompt"]))
        locales = ext["publication"]["translations"]
        self.assertEqual({key.split("-")[0] for key in locales} | {"en"}, {code.split("-")[0] for code in pkg.LANGUAGES})
        for row in locales.values():
            self.assertTrue(0 < len(row["subtitle"]) <= 30)
            self.assertTrue(0 < len(row["description"]) <= 4000)
            self.assertTrue(all(text.isprintable() and text.strip() for text in row.values()))

    def test_deterministic_allowlist_license_and_metadata(self):
        self.assertEqual(pkg.lockfile(), pkg.read(pkg.PLUGIN / pkg.LOCK))
        files = pkg.entries()
        spec = json.loads(files["plugin.json"])
        interface = spec["extensions"]["com.openai"]["interface"]
        self.assertTrue(spec["extensions"]["com.openai"]["requires_local_executor"])
        for field, n in (("displayName",30), ("shortDescription",30), ("developerName",80),
                         ("longDescription",4000), ("category",80)):
            self.assertTrue(0 < len(interface[field]) <= n, field)
        self.assertTrue(0 < len(interface["defaultPrompt"]) <= 3)
        self.assertTrue(all(len(p) <= 128 for p in interface["defaultPrompt"]))
        for field in ("composerIcon","logo"):
            icon = files[interface[field].removeprefix("./")]
            self.assertTrue(icon.startswith(b"\x89PNG") and len(icon) < 5 * 1024 * 1024)
            self.assertTrue(48 <= int.from_bytes(icon[16:20],"big") <= 4096)
            self.assertEqual(icon[16:20], icon[20:24])
        self.assertEqual(json.loads(files["assets/licenses.json"])["licenseId"], "CC-BY-SA-4.0")
        self.assertIn("LICENSE", files)
        self.assertIn("assets/NOTICES.md", files)
        self.assertEqual({key for key in files if key.endswith(".py")}, {
            pkg.SCRIPTS + name for name in ("wb.py", "library/core_library.py", "library/local_catalog.py",
                                            "library/shared_library.py")})
        self.assertFalse(any(key.startswith(".") or ".." in key or "mcp.json" in key for key in files))
        with tempfile.TemporaryDirectory() as folder:
            path = pkg.build(Path(folder) / "distribution", files)
            self.assertEqual(path.read_bytes(), pkg.package(pkg.entries()))
            market = path.with_name(f"WordBricks-Marketplace-{pkg.version(files)}.zip")
            pkg.verify(market, pkg.marketplace(files))
            for archive in (path, market):
                check = subprocess.check_output([sys.executable, "-I", "-B", pkg.ROOT / "tools/package_plugin.py",
                                                 "--verify", archive], timeout=20)
                self.assertIn(pkg.digest(archive.read_bytes()).encode(), check)
            self.assertEqual((path.parent / "SHA256SUMS").read_bytes(), "".join(
                f"{pkg.digest(p.read_bytes())}  {p.name}\n" for p in (path, market)).encode())
            with self.assertRaises(ValueError):
                pkg.verify(market, files)
            with self.assertRaises(ValueError):
                pkg.build(path.parent, files)
            with ZipFile(path, "a") as z:
                z.writestr("foreign.txt", b"extra")
            with self.assertRaisesRegex(ValueError, "unexpected"):
                pkg.verify(path, files)
            path.write_bytes(b"wrong archive")
            with self.assertRaisesRegex(ValueError, "pinned"):
                pkg.entries(path)

    def test_tampering_refused_before_sdk_import(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with ZipFile(io.BytesIO(pkg.package(pkg.entries()))) as z:
                z.extractall(root)
            scripts = root / pkg.SCRIPTS
            shadow = scripts / "library/local_catalog"
            shadow.mkdir()
            (shadow/"__init__.py").write_bytes(b'open("unexpected","w").close()')
            cmd = [sys.executable, "-I", "-B", "-S", scripts / "wb.py"]
            query = ["lookup", "en", "Save", "--to", "ru"]
            installed = subprocess.check_output([*cmd, *query], cwd=root, timeout=10)
            source = pkg.ROOT / pkg.PLUGIN / pkg.SCRIPTS / "wb.py"
            dev = subprocess.check_output([*cmd[:-1], source, *query],
                                          cwd=root, timeout=10)
            self.assertEqual(installed, dev)
            self.assertFalse((root/"unexpected").exists())
            (scripts/"library/local_catalog.py").write_bytes(b'open("unexpected","w").close()')
            p = subprocess.run([sys.executable, "-I", "-B", "-S", scripts / "wb.py",
                                "lookup", "en", "Save", "--to", "ru"],
                               cwd=root, capture_output=True, timeout=10)
            self.assertEqual(p.returncode, 2)
            self.assertIn(b"Unexpected SDK", p.stderr)
            self.assertFalse((root/"unexpected").exists())


class TrialChecks(unittest.TestCase):
    def test_large_fixture_preserves_updates_and_detects_stale_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            for case, (_, target, mode, *_) in scale.CASES.items():
                root = Path(tmp) / case
                scale.prepare(root, case, True, "C")
                left, right = scale.data(case, True)
                self.assertEqual(len(right), 180)
                out = scale.resource(root, mode, target, {**left, **right}, stem="release")
                self.assertTrue(scale.grade(root, case, True)["passed"])
                out.unlink()
                right["status"] = scale.data(case, False)[1]["status"]
                right["badge"] = "changed"
                scale.resource(root, mode, target, {**left, **right}, stem="release")
                result = scale.grade(root, case, True)
                self.assertFalse(result["passed"])
                self.assertTrue(result["stale"])
                self.assertIn("badge", result["protectedChanges"])

    def test_usage_cached_subset_not_counted_twice(self):
        def event(inputs, cache, output):
            return json.dumps(dict(type="turn.completed", usage=dict(input_tokens=inputs,
                              cached_input_tokens=cache, output_tokens=output)))
        records = [event(100,80,30),event(60,40,12)]
        self.assertEqual(trials.usage(records),
                         dict(turns=2,input_tokens=160,cached_input_tokens=120,output_tokens=42,
                              uncached_input_tokens=40))
        for bad in ([],[event(10,11,2)],[event(None,0,0)],records+['{"type":"turn.failed"}']):
            with self.assertRaises(ValueError):
                trials.usage(bad)

    def test_grader_detects_stale_and_unsafe_output(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "trial"
            trials.prepare(root, "shelf", "py", True)
            target = root / "release_en.py"
            target.write_bytes((root / "first_en.py").read_bytes())
            result = trials.grade(root, "shelf", "py", True)
            self.assertTrue(result["stale"] and result["unchanged"])
            self.assertEqual(result["missed"], ["status"])
            target.write_text("raise RuntimeError('Do not run')", encoding="utf-8")
            with self.assertRaises(ValueError):
                trials.grade(root, "shelf", "py", True)


class PluginCLI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.install = Path(tmp.name)
        with ZipFile(io.BytesIO(pkg.package(pkg.entries()))) as z:
            z.extractall(cls.install)
        cls.cmd = [sys.executable, "-I", "-B", "-S", cls.install / pkg.SCRIPTS / "wb.py"]

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.source = self.root / "ui_ru.arb"
        self.host = self.root / "ui_en.arb"
        self.out = self.root / "generated_en.arb"

    def save(self, path, data):
        path.write_bytes(catalog.encode(data))
        return path

    def call(self, *args, fail=False, data=None):
        env = dict(HOME=str(self.root), LOCALAPPDATA=str(self.root), PATH=os.environ["PATH"])
        if "SYSTEMROOT" in os.environ:
            env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
        p = subprocess.run([*self.cmd, *args], input=data, capture_output=True, cwd=self.root, env=env, timeout=12)
        if fail:
            self.assertEqual(p.returncode, 2, p.stdout[:150])
            self.assertFalse(p.stdout)
            return json.loads(p.stderr)["error"]
        self.assertEqual(p.returncode, 0, p.stderr[:150])
        self.assertFalse(p.stderr)
        return json.loads(p.stdout)

    def test_shared_meanings_keep_manual_choices_and_block_wrong_same_text_reuse(self):
        self.save(self.source, {"profile":"Выйти", "quit":"Выйти", "choice":"Подтвердить"})
        mapping = self.save(self.root/"bindings.json", {"profile":"account.sign_out",
            "quit":"catalog.47", "choice":"request.approve"})
        old = self.save(self.root/"old_en.json", {"profile":"Quit", "quit":"Sign out"})
        host = self.save(self.host, {"choice":"Accept"})
        args = ["--to","en","--bindings",mapping,"--authored",host,"--reuse",self.source,old]
        options = self.call("meanings","ru","Выйти","--to","en")
        self.assertEqual({r["value"] for r in options["matches"]}, {"Quit", "Sign out"})
        preview = self.call("preview", self.source, *args)
        self.assertEqual(preview["targets"]["en"]["shared"], 2)
        self.call("draft", self.source, *args, "--out", self.out, "--strict")
        actual = json.loads(self.out.read_bytes())
        self.assertEqual([actual[k] for k in ("profile","quit","choice")], ["Sign out","Quit","Accept"])
        self.assertEqual(self.call("verify", self.source, self.out, *args)["counts"]["shared"], 2)
        self.save(self.out, {**actual,"profile":"Quit"})
        self.call("verify", self.source, self.out, *args, fail=True)
        self.save(self.source, {"profile":"Назад","quit":"Выйти","choice":"Подтвердить"})
        self.assertEqual(self.call("preview", self.source, *args)["targets"]["en"]["pending"], 1)

    def test_opt_in_pilot_is_offline_and_does_not_expand_a_connected_project(self):
        import localizer
        base = localizer.bundled(extended=False)
        change = localizer.extend(base, localizer.read_json("examples/language-zh-Hans.json"))
        library = localizer.approve(base, change, catalog.sha(catalog.encode(change)))
        path = self.save(self.root/"approved.json", library.document())
        mapping = self.save(self.root/"keys.json", dict(quit="catalog.47", profile="account.sign_out"))
        self.save(self.source, dict(quit="Выйти", profile="Выйти", manual="Назад"))
        target = self.root/"draft_zh_Hans.arb"
        auth = self.save(self.root/"app_zh-Hans.arb", {"@@locale":"zh_Hans","manual":"返回上页"})
        args = ["--to","zh-Hans","--library",path,"--bindings",mapping]
        choices = self.call("meanings","ru","Выйти","--library",path,"--to","zh-Hans")
        self.assertEqual({r["value"] for r in choices["matches"]}, {"退出登录","退出游戏"})
        missing = self.call("prepare", self.source, *args, "--core", "--out", "-")
        self.assertEqual(missing["pending"], {"manual":"Назад"})
        self.call("draft", self.source, *args, "--strict", "--out", target, fail=True)
        self.assertFalse(target.exists())
        args += ["--authored",auth]
        self.call("draft", self.source, *args, "--strict", "--out", target)
        actual = json.loads(target.read_bytes())
        self.assertEqual([actual[k] for k in ("quit","profile","manual")], ["退出游戏","退出登录","返回上页"])
        self.assertEqual(self.call("verify", self.source, target, *args)["counts"], {"protected":1,"shared":2})
        self.call("preview", self.source, "--to","zh-Hant","--library",path,"--bindings",mapping, fail=True)
        included = self.call("preview", self.source, "--to", "zh-Hans", "--bindings", mapping)["targets"]["zh-Hans"]
        self.assertEqual((included.get("pending", 0), included["shared"], included["library"]), (0, 2, 1))
        project = self.save(self.root/"wordbricks.json", catalog.manifest("ru", ["en"]))
        before = project.read_bytes()
        self.call("preview", self.source, *args, "--project",self.root,fail=True)
        self.assertEqual(project.read_bytes(), before)

    def test_pending_core_choices_match_the_sdk_without_changing_review_or_draft(self):
        import project
        self.save(self.source, dict(door="Замок", map="Замок", light="Маяк", name_owner="Маяк",
                                    boats="Лодками", menu="Играть", title="Замок"))
        self.save(self.host, dict(title="Palace"))
        config = self.root / "wordbricks.json"
        self.save(config, catalog.manifest("ru", ["en"]))
        args = [self.source, "--to", "en", "--authored", self.host, "--project", self.root]
        plain = self.call("prepare", *args, "--out", "-")
        result = self.call("prepare", *args, "--out", "-", "--core")
        self.assertNotIn("core", plain)
        self.assertEqual(result["review"], plain["review"])
        self.assertFalse(result["review"]["values"])
        sdk = project.review(self.root, self.source, authored=[self.host], core=True)
        self.assertEqual(result["coreVersion"], sdk["coreVersion"])
        self.assertEqual(result["core"], {r["id"]:r["core"] for r in sdk["rows"] if "core" in r})
        self.assertEqual(set(result["core"]), {"door", "map", "light"})
        paged = self.call("preview", *args, "--pending", "2", "--core")
        self.assertEqual(set(paged["core"]["en"]), {"door"})
        self.call("preview", *args, "--core", fail=True)
        self.call("draft", *args, "--out", self.out, "--strict", fail=True)
        self.assertFalse(self.out.exists())
        self.save(config, catalog.manifest("ru", ["en"], words=False))
        no_words = self.call("prepare", *args, "--out", "-", "--core")
        self.assertNotIn("core", no_words)
        self.assertNotIn("coreVersion", no_words)

    def test_batch_and_pagination(self):
        pair = {"from":"ru","to":"en","text":"Замок"}
        items = [dict(pair, sense="lock"), dict(pair, sense="castle")]
        self.assertEqual([r["text"] for r in self.call("batch", data=catalog.encode(items))], ["Lock","Castle"])
        for bad in ([], {}, [dict(pair, path="game")], [pair]*65, [dict(pair, limit=True)],
                    [dict(pair, sense="lock", concept="lock")]):
            self.call("batch", data=catalog.encode(bad), fail=True)
        self.call("batch", data=b"[" + b" " * 524288, fail=True)
        source = self.save(self.root/"ui.json",{"door":"Замок","home":"Замок","next":"Далее",
                       "note":"x"*1001,"@door":{"description":"cabinet"}})
        args = ["preview",source,"--from","ru","--to","en","--compact"]
        self.call(*args,fail=True)
        a = self.call(*args,"--pending", "2")
        b = self.call(*args,"--pending", "2","--offset","2")
        self.assertEqual(a["pending"], {"en":{"door":"Замок","home":"Замок"}})
        self.assertEqual(a["hints"], {"door":"cabinet"})
        self.assertIn("context",a["flags"]["en"]["home"])
        self.assertEqual((a["more"],b["more"],b["truncated"]),(1,0,True))
        self.assertEqual(b["pending"],{"en":{"note":"x"*1000}})
        self.assertEqual(a["targets"], b["targets"])
        self.assertEqual(b["targets"]["en"]["library"],1)
        review = self.call("prepare", source, "--from", "ru", "--to", "en", "--out", "-")
        self.assertEqual(review["senses"], {"Замок": {"castle": "Castle", "lock": "Lock"}})
        self.assertEqual(review["review"]["values"], {})
        self.assertEqual(review["pending"]["door"], review["pending"]["home"])

    def test_stdin_review_is_bounded_revision_checked_and_leaves_only_the_draft(self):
        self.save(self.source, {"save": "Сохранить файл", "door": "Замок", "closed": "Скрыть"})
        self.save(self.host, {"closed": ""})
        args = [self.source, "--to", "en", "--authored", self.host]
        prepare = ["prepare", *args, "--out", "-"]
        draft = ["draft", *args, "--out", self.out, "--answers", "-", "--strict"]
        initial = self.call(*prepare)
        self.assertEqual(initial["pending"], {"door": "Замок"})
        self.assertEqual(set(self.root.iterdir()), {self.source, self.host})
        ticket = initial["review"]
        answers = dict(ticket, values={"door": "Lock"})
        for raw in [b"", b"x" * (4 * 1024 * 1024 + 1), b'{"values":{},"values":{}}',
                    catalog.encode(ticket), catalog.encode(dict(answers, revision="old")),
                    catalog.encode(dict(ticket, values={"door":"Lock", "closed":"Show"}))]:
            self.call(*draft, fail=True, data=raw)
            self.assertFalse(self.out.exists())
        self.save(self.source, {"save": "Сохранить файл", "door": "Замок", "closed": "Скрыть",
                                "@door": {"description": "on the map"}})
        self.call(*draft, fail=True, data=catalog.encode(answers))
        self.assertFalse(self.out.exists())
        review = self.call(*prepare)["review"]
        review["values"] = {"door": "Castle"}
        payload = catalog.encode(review)
        self.assertTrue(self.call(*draft, data=payload)["created"])
        self.assertEqual(set(self.root.iterdir()), {self.source, self.host, self.out})
        self.assertEqual(self.call("verify", self.source, self.out, *args[1:])["checked"], 3)
        self.call(*draft, fail=True, data=payload)
        self.assertEqual(json.loads(self.out.read_bytes())["closed"], "")

    def test_prepare_keeps_revision_local_and_enforces_it(self):
        source = self.save(self.source,dict(door="Замок",home="Замок",other="Далее"))
        path = self.root / "review.json"
        args = [source,"--to","en"]
        first = self.call("prepare",*args,"--pending","1","--out",path)
        self.assertEqual(len(first["pending"]),1)
        self.assertEqual(first["more"],1)
        self.assertNotIn("revision",str(first))
        ticket = json.loads(path.read_bytes())
        self.assertEqual(ticket,{"revision":self.call("preview",*args)["targets"]["en"]["revision"],"values":{}})
        self.save(path,dict(ticket,values=dict(door="Lock", home="Castle")))
        self.call("prepare",*args,"--out",path,fail=True)
        create = ["draft",*args,"--out",self.out,"--strict","--answers",path]
        self.assertNotIn("revision",str(self.call(*create)))
        self.assertEqual(json.loads(self.out.read_bytes()),{"@@locale":"en","door":"Lock","home":"Castle","other":"Next"})
        self.out.unlink()
        self.save(source,dict(door="Замок",home="Замок",other="Назад"))
        self.call(*create,fail=True)
        self.assertFalse(self.out.exists())

    def test_metadata_type_conflict_and_partial_authored_details(self):
        self.save(self.source, {"coins":"Монеты {n}", "@coins":{"placeholders":{"n":{"type":"int"}}}})
        for invalid in ({"n":{"type":"String"}}, {"other":{}}, {"n":1}):
            self.save(self.host, {"coins":"Coins {n}", "@coins":{"placeholders":invalid}})
            self.call("draft",self.source,"--to","en","--authored",self.host,"--out",self.out,fail=True)
            self.assertFalse(self.out.exists())
        self.save(self.host, {"coins":"Coins {n}", "@coins":{"placeholders":{"n":{"example":"2"}}}})
        self.call("draft",self.source,"--to","en","--authored",self.host,"--out",self.out,"--strict")
        self.assertEqual(json.loads(self.out.read_bytes())["@coins"]["placeholders"],
                         {"n":{"type":"int","example":"2"}})

    def test_all_directions_and_no_setup(self):
        ui, expressions, _, _ = catalog.localization_tables()
        languages = ui["languages"]
        self.assertEqual(languages, list(catalog.UI_NAMES))
        self.assertIn("zh-Hans", languages)
        terms = {**ui["items"], **{f"line{i}":r for i,r in enumerate(expressions) if len(r)==len(languages)}}
        for pos, src in enumerate(languages):
            path = self.save(self.root / f"{src}.json", {k:row[pos] for k,row in terms.items()})
            # Chinese does not distinguish singular/plural in these unbound strings.
            pending = {"file.file", "file.files", "social.message", "social.messages"} if src == "zh-Hans" else set()
            for j, target in enumerate(languages):
                if j == pos:
                    continue
                with self.subTest(src=src, target=target):
                    dest = self.root / f"{src}_{target}.json"
                    mode = [] if pending else ["--strict"]
                    report = self.call("draft", path, "--to", target, *mode, "--out", dest)
                    counts = report["targets"][target]
                    self.assertEqual(counts["library"], len(terms) - len(pending))
                    self.assertEqual(counts.get("pending", 0), len(pending))
                    self.assertEqual(json.loads(dest.read_bytes()),
                                     {k:row[pos if k in pending else j] for k,row in terms.items()})
        self.assertEqual(len(list(self.root.iterdir())), len(languages) ** 2)

    def test_ambiguity_and_lemma_never_become_ui_edits(self):
        report = self.call("lookup","ru","замок","--to","kk")
        self.assertEqual({r["conceptId"]:r["translation"] for r in report["core"]},
                         dict(lock="құлып", castle="қамал"))
        self.assertNotIn("text",report)
        self.assertEqual(self.call("lookup","ru","Мир","--to","en","--sense","ceasefire")["text"],"Peace")
        self.assertEqual(self.call("lookup","ja","はし","--to","fr","--sense","bridge")["text"],"Pont")
        row = self.call("lookup","ru","кошками","--to","ja")["core"][0]
        self.assertEqual(row["lemmaTranslation"],"猫")
        self.assertNotIn("translation",row)
        self.assertTrue(self.call("lookup","ru","Мир","--to","en","--sense","bad")["matched"] is False)
        self.call("lookup","ru","Мир","--to","ru",fail=True)
        self.save(self.source, dict(a="Замок", b="Замок", c="кошками", name_hero="Назад"))
        summary = self.call("preview",self.source,"--to","en")
        self.assertEqual(summary["targets"]["en"]["pending"],4)
        self.assertNotIn("Замок",str(summary))
        selected = self.call("preview",self.source,"--to","en","--pending","1","--offset","1")
        self.assertEqual(selected["pending"][0]["key"],"b")
        self.assertEqual(selected["more"],2)
        self.call("draft",self.source,"--to","en","--out",self.out,"--strict",fail=True)
        self.assertFalse(self.out.exists())
        self.call("draft",self.source,"--to","en","--out",self.out)
        self.assertEqual(json.loads(self.out.read_bytes())["a"],"Замок")

    def test_metadata_authored_empty_and_multi_language_revision(self):
        source = {"@@locale":"ru","back":"Назад","keep":"Выход","door":"Замок",
                  "page":"Страница {Page} из {TOTAL}", "@page":{"description":"page",
                  "placeholders":{"Page":{},"TOTAL":{}}},"@door":{"description":"inside"}}
        host = {"@@locale":"en_GB","keep":"","back":"To port","@page":{"description":"leaf"}}
        self.save(self.source,source)
        self.save(self.host,host)
        untouched = {p:p.read_bytes() for p in self.root.iterdir()}
        args = [self.source,"--to","en","--authored",self.host]
        record = self.call("preview",self.source,"--to","en","kk","ja","--authored",self.host)
        rev = record["targets"]["en"]["revision"]
        self.assertEqual(self.call("preview",*args)["targets"]["en"]["revision"],rev)
        self.assertEqual(untouched,{p:p.read_bytes() for p in self.root.iterdir()})
        answer = self.root / "answers.json"
        for values in (dict(door="Lock",back="Back"),dict(door="Lock",keep=None),dict(door="Lock",extra=None),
                       dict(door="Lock",page="Page {Page}"),dict(door="Lock",page=1)):
            self.save(answer,dict(revision=rev,values=values))
            self.call("draft", *args, "--answers", answer,"--out",self.out,fail=True)
            self.assertFalse(self.out.exists())
        self.save(answer,dict(revision=rev,values=dict(door="Lock")))
        self.call("draft",*args,"--answers",answer,"--out",self.out,"--strict")
        actual = json.loads(self.out.read_bytes())
        self.assertEqual(actual,{**source,**host,"door":"Lock","page":"Page {Page} of {TOTAL}",
                                 "@page":{**source["@page"],"description":"leaf"}})
        old = self.out.read_bytes()
        self.call("draft",*args,"--out",self.out,fail=True)
        self.assertEqual(self.out.read_bytes(),old)
        self.assertTrue(all(p.read_bytes()==data for p,data in untouched.items()))
        self.out.unlink()
        for data in ({**source,"@door":{"description":"outside"}},{**source,"door":"Мост"}):
            self.save(self.source,data)
            self.call("draft",*args,"--answers",answer,"--out",self.out,fail=True)
        self.assertFalse(self.out.exists())

    def test_fresh_and_approved_reuse_with_context_change(self):
        old = self.save(self.root/"old_ru.json",dict(a="В маяке",b="Туман",c="Замок",d="Назад",e="Назад"))
        approved = self.save(self.root/"old_en.json",dict(a="At the lighthouse",b="Mist",c="Castle",d="Aft",e="Aft"))
        self.save(self.source,{"a":"В маяке","b":"Снег","c":"Замок","@c":{"description":"gate lock"},
                              "d":"Назад","e":"Назад","new":"Замок"})
        self.save(self.host,dict(d="Go back"))
        result = self.call("draft",self.source,"--to","en","--authored",self.host,"--reuse",old,approved,
                           "--pending","5","--out",self.out)
        self.assertEqual(result["targets"]["en"]["reused"],2)
        values = json.loads(self.out.read_bytes())
        self.assertEqual(values["a"],"At the lighthouse")
        self.assertEqual(values["d"],"Go back")
        self.assertEqual(values["e"],"Aft")
        self.assertNotEqual(values["b"],"Mist")
        self.assertEqual(values["c"],values["new"])
        self.assertEqual(values["c"],"Замок")

    def test_reuse_preserves_approved_original_blank_and_notes(self):
        self.save(self.source, {"@@locale":"ru","brand":"Пауза","quiet":"Подпись",
                "name_scout":"Скворец","page":"Глава {number}",
                "@page":{"description":"chapter", "placeholders":{"number":{"type":"int"}}}})
        prior = self.root / "old_ru.arb"
        prior.write_bytes(self.source.read_bytes())
        self.save(self.host, {"@@locale":"en","brand":"Пауза","quiet":"","name_scout":"Starling",
                "page":"Chapter {number}","@page":{"description":"chapter title",
                "placeholders":{"number":{"example":"3"}}}})
        args = [self.source, "--to", "en","--reuse", prior,self.host]
        template = self.root / "review.json"
        self.assertEqual(self.call("prepare", *args, "--out", template), {"pending":{}})
        error = self.call("draft", self.source,"--to","en","--answers",template,"--out",self.out,fail=True)
        self.assertIn("--reuse",error)
        self.assertFalse(self.out.exists())
        self.assertEqual(self.call("draft", *args, "--out", self.out, "--strict")["targets"]["en"]["reused"],4)
        result = json.loads(self.out.read_bytes())
        self.assertEqual([result[k] for k in ("brand","quiet","name_scout")], ["Пауза","","Starling"])
        self.assertEqual(result["@page"], {"description":"chapter title",
                         "placeholders":{"number":{"type":"int","example":"3"}}})
        self.out.unlink()
        prior_en = json.loads(self.host.read_bytes())
        prior_en["@page"]["placeholders"]["number"]["type"] = "String"
        self.save(self.host,prior_en)
        self.call("draft",*args,"--out",self.out,"--strict",fail=True)
        self.assertFalse(self.out.exists())

    def test_verify_independent_candidate_without_modifying_files(self):
        self.save(self.source, {"save":"Сохранить", "badge":"Значок","b":"Замок",
                   "level":"Уровень {level}","@level":{"placeholders":{"level":{"type":"int"}}}})
        self.save(self.host, {"badge":""})
        known = self.save(self.root/"old_ru.arb",{"b":"Замок"})
        prior = self.save(self.root/"first_en.arb",{"b":"Fortress"})
        args = ["verify",self.source,self.out,"--to","en","--authored",self.host,"--reuse",known,prior]
        valid = {"@@locale":"en","save":"Save","badge":"","b":"Fortress",
                 "level":"Level {level}","@level":{"placeholders":{"level":{"type":"int"}}}}
        original = self.save(self.out,valid).read_bytes()
        result = self.call(*args)
        self.assertEqual(result["checked"],4)
        self.assertEqual(result["counts"],{"protected":1,"reused":1,"libraryMatch":2})
        self.assertEqual(self.out.read_bytes(),original)
        for bad in ({"b":"Castle"},{"badge":"New"},{"unexpected":"X"},{"level":"Level {n}"},
                    {"@level":{"placeholders":{"level":{"type":"String"}}}},{"@@locale":"ja"}):
            self.save(self.out,{**valid,**bad})
            self.call(*args,fail=True)
        del valid["level"]
        self.save(self.out,valid)
        self.call(*args,fail=True)

    def test_flag_old_translation_after_edit_and_report_other_drift(self):
        old = self.save(self.root / "old_ru.arb", {"status":"Полка заперта","menu":"Назад"})
        approved = self.save(self.root / "first_en.arb",{"status":"Shelf locked","menu":"Go back"})
        self.save(self.source,{"status":"Полка открыта","menu":"Назад"})
        args = ["--to","en","--reuse",old,approved]
        path = self.root / "review.json"
        self.call("prepare",self.source,*args,"--out",path)
        self.save(path,dict(json.loads(path.read_bytes()),values={"status":"Shelf locked"}))
        report = self.call("draft",self.source,*args,"--answers",path,"--strict","--out",self.out)
        self.assertEqual(report["unchangedAfterEdit"],1)
        check = ["verify",self.source,self.out,*args]
        result = self.call(*check)
        self.assertEqual(result["unchangedAfterEdit"],1)
        self.assertNotIn("recheckKeys",result)
        self.assertEqual(self.call(*check,"--pending","10")["recheckKeys"],["status"])
        doc = json.loads(self.out.read_bytes())
        self.save(self.out,dict(doc,menu="Back"))
        failed = subprocess.run([*self.cmd,*check,"--pending","10"],cwd=self.root,capture_output=True,timeout=10)
        self.assertEqual(failed.returncode,2)
        details = json.loads(failed.stderr)
        self.assertEqual((details["changedKeys"],details["recheckKeys"]),(["menu"],["status"]))
        self.save(self.out,dict(doc,status="Shelf unlocked"))
        self.assertNotIn("unchangedAfterEdit",self.call(*check))

    def test_connected_sdk_priority_and_stale_key(self):
        manifest = catalog.manifest("ru",["en","de"])
        manifest["overrides"] = [
            dict(source="ru",locale="en",id="a",original="Назад",value="Aft"),
            dict(source="ru",locale="en",id="b",original="Мост",value="Bridge"),
            dict(source="ru",locale="en",id="c",original="Выход",value="Quit")]
        pin = self.save(self.root/"wordbricks.json",manifest)
        self.save(self.source,dict(a="Назад",b="Замок",c="Выход"))
        self.save(self.host,dict(c="Depart"))
        r = self.call("draft",self.source,"--to","en","--authored",self.host,"--project",self.root,"--out",self.out)
        data = json.loads(self.out.read_bytes())
        self.assertEqual((data["a"],data["b"],data["c"]),("Aft","Замок","Depart"))
        self.assertEqual(r["targets"]["en"]["stale"],1)
        self.call("preview",self.source,"--project",self.root,"--to","fr",fail=True)
        self.assertEqual(pin.read_bytes(),catalog.encode(manifest))

    def test_reject_mismatch_invalid_files_and_never_execute_input(self):
        self.save(self.source,dict(k="Уровень {level}"))
        for alternate in ({"k":"Level"}, {"k":"Level {level}", "@k":{"placeholders":{"x":{}}}}):
            self.save(self.host,alternate)
            self.call("draft",self.source,"--to","en","--authored",self.host,"--out",self.out,fail=True)
            self.assertFalse(self.out.exists())
        self.call("preview",self.source,"--to","de","--authored",self.host,fail=True)
        module = self.root / "ui_ru.py"
        for raw in ('open("surprise","w").close()', 'UI_TEXT = {"a":"x","a":"y"}',
                    'UI_TEXT = {"x":str("name")}'):
            module.write_text(raw)
            self.call("preview",module,"--to","en",fail=True)
        module.write_text('UI_TEXT = {"x":"Назад"}', encoding="utf-8")
        for name in ("local_catalog.py","core_library.py","sitecustomize.py"):
            (self.root/name).write_text('open("surprise","w").close()')
        result = self.root/"ui_ja.py"
        self.call("draft",module,"--to","ja","--out",result,"--strict")
        self.assertEqual(catalog.read_strings(result)[1],dict(x="戻る"))
        self.assertFalse((self.root/"surprise").exists())
        plain = self.save(self.root/"messages.json",dict(k="Далее"))
        self.call("preview",plain,"--to","en",fail=True)
        self.assertEqual(self.call("preview",plain,"--from","ru","--to","en")["targets"]["en"]["library"],1)
        plain.write_text('{"k":"x","k":"y"}')
        self.call("preview",plain,"--from","ru","--to","en",fail=True)

    @unittest.skipIf(os.name=="nt", "No Windows symlink privilege required")
    def test_dangling_links_and_identical_output_are_refused(self):
        self.save(self.source,dict(x="Закрыть"))
        self.out.symlink_to("elsewhere")
        self.call("draft",self.source,"--to","en","--out",self.out,fail=True)
        self.assertFalse((self.root/"elsewhere").exists())
        self.call("draft",self.source,"--to","en","--out",self.source,fail=True)
        self.assertEqual(json.loads(self.source.read_bytes()),dict(x="Закрыть"))


if __name__ == "__main__":
    unittest.main()
