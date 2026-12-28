"""Offline checks for project setup, local review and optional ARB export."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from examples.localize import create, resource
import project as p
import preview


class ReadingExample(unittest.TestCase):
    def test_desktop_language_keys_and_image_dimensions(self):
        import struct
        import string
        labels = json.loads(Path("catalog/desktop.json").read_bytes())
        def fields(text):
            return sorted(k for _, k, _, _ in string.Formatter().parse(text) if k)
        for key, values in labels.items():
            self.assertEqual(set(values), set(p.NAMES), key)
            for text in values.values():
                self.assertTrue(text.strip(), key)
                self.assertEqual(fields(text), fields(values["ru"]), key)
                self.assertNotIn("·", text)
        for code in ("scene", *p.NAMES):
            for suffix, dimensions in (("", (876, 296)), ("-hd", (1314, 444))):
                png = Path(f"brand/reader/{code}{suffix}.png").read_bytes()
                self.assertEqual(struct.unpack(">II", png[16:24]), dimensions)


    def test_panel_separates_labels_and_dialogue_without_a_project(self):
        book = preview.ReaderSample()
        self.assertEqual(book.languages, tuple(p.UI_NAMES))
        self.assertEqual(book.page(0, "ru", False, False), ("戻る", "進む", "雨が降ってきた。"))
        self.assertEqual(book.page(0, "ru", True, False), ("Назад", "Вперёд", "雨が降ってきた。"))
        self.assertEqual(book.page(0, "ru", False, True), ("戻る", "進む", "Начался дождь."))
        self.assertEqual(book.page(1, "fr", True, True), ("Retour", "Avancer", "Attends !"))
        for language in p.UI_NAMES:
            pages = [book.page(index, language, True, True) for index in range(3)]
            self.assertEqual(len({page[2] for page in pages}), 3)
            self.assertTrue(all(all(page) for page in pages))

    def test_different_project_languages_fall_back_per_module(self):
        interface = p.manifest("ru", ["en"])
        content = {"source":"ja", "languages":["fr"]}
        before = json.dumps([interface, content])
        book = preview.ReaderSample(interface, content)
        self.assertEqual(book.languages, ("en", "fr", "ru", "ja"))
        self.assertEqual(book.page(1, "en", True, True), ("Back", "Forward", "待って！"))
        self.assertEqual(book.page(1, "fr", True, True), ("Назад", "Вперёд", "Attends !"))
        self.assertEqual(book.page(1, "fr", True, False), ("Назад", "Вперёд", "待って！"))
        self.assertEqual(json.dumps([interface, content]), before)
        # An unconfigured module can still be tried using the other module's languages.
        book = preview.ReaderSample(None, content)
        self.assertEqual(book.page(1, "fr", True, True), ("Retour", "Avancer", "Attends !"))
        book = preview.ReaderSample(interface, None)
        self.assertEqual(book.page(1, "en", False, True), ("Назад", "Вперёд", "Wait!"))


class Localization(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "Demo"

    def cli(self, *args, ok=True):
        proc = subprocess.run([sys.executable, "-B", "-X", "utf8", p.__file__, self.folder, *args],
                              cwd=self.root, timeout=15, capture_output=True)
        self.assertEqual(proc.returncode == 0, ok, proc.stderr)
        return proc.stdout

    def test_control_no_writes_then_two_edits(self):
        source = Path("examples/context_ru.arb").resolve()
        plan = json.loads(self.cli("ru", "en", "--plan", "--arb", source))
        self.assertFalse(self.folder.exists())
        self.assertNotIn("revision", plan)
        self.assertEqual(plan["summary"]["en"], dict(total=5, kinds=dict(catalog=1, original=4),
                                                   issues=dict(context=2, missing=4)))
        self.cli("ru", "en")
        initial = json.loads(self.cli("--review", "--arb", source))
        self.assertEqual(plan["rows"], initial["rows"])
        edits = [dict(locale="en", id=k, original="Замок", value=v)
                 for k, v in [("doorLock", "Lock"), ("mapCastle", "Castle")]]
        batch = self.root / "edits.json"
        batch.write_bytes(p.encode(dict(revision=initial["revision"], changes=edits)))
        self.cli("--arb", source, "--apply", batch)
        self.assertEqual(p.coverage(source, p.read_config(self.folder)), (3, 5))
        self.cli("--arb", source, "--apply", batch, ok=False)

    def test_incremental_review(self):
        for mode in ("arb", "py"):
            with self.subTest(mode=mode):
                self.folder = self.root / mode
                src, author = create(self.folder, mode)
                args = ["--arb" if mode == "arb" else "--python", src, "--authored", author]
                before = self.cli("--review", *args)
                summary = json.loads(before)["summary"]["en"]
                self.assertEqual(summary["kinds"], dict(key=2, catalog=4, original=3, name=1, authored=1))
                self.assertEqual(summary["issues"], dict(missing=3, unsupported=1))
                saved = self.root / "review.json"
                saved.write_bytes(before)
                raw = p.read_strings(src)[2]
                resource(self.folder, mode, "ru", dict(raw, mapCastle="Башня", hint="Продолжить"))
                changed = json.loads(self.cli("--review", *args, "--since", saved))
                delta = {(r["after"]["id"], r["after"]["value"]) for r in changed["changes"]}
                self.assertEqual(delta, {("mapCastle", "Башня"), ("mapCastle", "Castle"), ("hint", "Continue")})
                self.assertEqual(changed["summary"]["en"]["issues"]["stale"], 1)
                saved.write_bytes(p.encode(changed))
                self.assertEqual(json.loads(self.cli("--review", *args, "--since", saved))["changes"], [])
                self.assertEqual(p.read_strings(author)[1], {"start": "Set out"})

    def test_authored_revision_protection_and_separate_export(self):
        src, author = create(self.folder, "arb")
        target = self.folder / "wordbricks.json"
        old = target.read_bytes()
        info = p.review(self.folder, src, authored=[author])
        batch = dict(revision=info["revision"],
                     changes=[dict(locale="en", id="start", original="Начать", value="Go")])
        with self.assertRaises(ValueError):
            p.apply_changes(self.folder, src, batch, authored=[author])
        batch["changes"][0].update(id="line", original="Привет, {name}", value="Hello, {name}")
        resource(self.folder, "arb", "en", {"start": "", "@start": {"description": "Empty by design"}})
        with self.assertRaises(ValueError):
            p.apply_changes(self.folder, src, batch, authored=[author])
        self.assertEqual(target.read_bytes(), old)
        batch["revision"] = p.review(self.folder, src, authored=[author])["revision"]
        path = self.root / "edits.json"
        path.write_bytes(p.encode(batch))
        args = ["--arb", src, "--authored", author]
        self.cli(*args, "--apply", path)
        output = self.root / "merged_en.arb"
        self.cli(*args, "--export-arb", "en", output)
        raw = p.read_arb(src)[2]
        self.assertEqual(p.read_arb(output)[2],
                         dict(raw, **{"@@locale": "en", "@start": {"description": "Empty by design"}},
                              play="Play", doorLock="Lock", mapCastle="Castle", start="", line="Hello, {name}",
                              player="Player {name}", name_scout="Shnyr", map="Map", inventory="Inventory"))
        for locked in (src, author, output):
            data = locked.read_bytes()
            self.cli(*args, "--export-arb", "en", locked, ok=False)
            self.assertEqual(locked.read_bytes(), data)

    def test_no_execution_or_silent_guess(self):
        src = self.root / "app_ru.py"
        for content in ('UI_TEXT = {"x": "X", "x": "Y"}', 'UI_TEXT = {"x": 1}',
                        'UI_TEXT = {"x": "X"}\nUI_TEXT["x"] = "Y"',
                        'UI_TEXT = {"x": open("unexpected", "w")}', 'UI_TEXT = {**other}'):
            src.write_text(content, encoding="utf-8")
            self.cli("ru", "en", "--plan", "--python", src, ok=False)
            self.assertFalse((self.root / "unexpected").exists())
        src.write_text('UI_TEXT = {"x":"Играть"}', encoding="utf-8")
        plan = json.loads(self.cli("ru", "en", "fr", "--python", src, "--plan"))
        self.assertEqual([r["value"] for r in plan["rows"]], ["Play", "Jouer"])
        self.assertFalse(self.folder.exists())

    def test_invalid_authored_placeholders_never_reach_export(self):
        src, author = create(self.folder, "arb")
        output = self.root / "output.arb"
        for line in ("Hello", "", "Hello, {other}"):
            resource(self.folder, "arb", "en", {"line": line})
            info = p.review(self.folder, src, authored=[author])
            self.assertEqual(info["summary"]["en"]["issues"]["check-author"], 1)
            with self.assertRaises(ValueError):
                p.export_arb(self.folder, src, "en", output, authored=[author])
            self.assertFalse(output.exists())
        resource(self.folder, "arb", "en", {"line": "Hello, {name}", "@line": {"placeholders": {}}})
        with self.assertRaises(ValueError):
            p.export_arb(self.folder, src, "en", output, authored=[author])
        self.assertFalse(output.exists())
