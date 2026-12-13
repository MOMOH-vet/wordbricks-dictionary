"""Only reviewed standalone labels can extend UI localization."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import project as p
import wordbricks as w
from python.wordbricks_game import Languages
from tools.word_labels import labels, OBJECTS


class WordLabels(unittest.TestCase):
    def test_reverse_meaning_and_reserved_phrase(self):
        def pair(src, tgt, original, translation, cid):
            return dict(conceptId=cid, sourceLanguage=src, targetLanguage=tgt,
                        word=original, translation=translation)
        variants = [pair("en", "ru", "lock", "замок", "lock"), pair("ru", "en", "замок", "lock", "lock")]
        reserved = {"en": set(), "ru": set()}
        def emit():
            return dict(labels(variants, ["ru", "en"], reserved, ["lock"]))
        self.assertEqual(emit()["lock"]["ru"], "замок")
        reserved["ru"].add("замок")
        self.assertFalse(emit())
        reserved["ru"].clear()
        variants.append(pair("en", "ru", "castle", "Замок", "castle"))
        self.assertFalse(emit())

    def test_original_manifest_is_preserved_until_enabled(self):
        with TemporaryDirectory() as scratch:
            root = Path(scratch)
            path = p.connect(root, "ru", ["en"], words=False)
            original = path.read_bytes()
            old = p.read_config(root)
            self.assertEqual(old["catalog"], "153582b156525eedff3b3db7af40c1f8635ad7d5")
            self.assertEqual(old["languages"][0]["sha256"],
                             "d5361eff63f923c9c5e36c33d01f5b4d2c1e4f93b17957fc8332e43555d4637d")
            p.connect(root, "ru", ["en"])
            self.assertEqual(path.read_bytes(), original)
            p.connect(root)
            new = p.connect(root, "ru", ["en"], words=True)
            self.assertEqual(new, path)
            cfg = p.read_config(root)
            self.assertIn("detailed", cfg["dictionary"])
            self.assertEqual(p.counts(cfg)[1], len(OBJECTS))
            self.assertEqual(p.counts(cfg)[0], p.counts(old)[0])
            self.assertNotEqual(cfg["catalog"], old["catalog"])
            self.assertNotEqual(old["languages"], cfg["languages"])
            self.assertNotIn("лодка", p.translated(None, old, "ru").values())
            self.assertIn("Boat", p.translated(None, cfg, "en").values())

    def test_exact_label_name_and_placeholders(self):
        with TemporaryDirectory() as scratch:
            folder = Path(scratch)
            arb = folder / "app_ru.arb"
            source = {"object": "Лодка", "fruit":"яблоко", "name_hero":"Лодка", "title":"Играть",
                      "hint":"Лодка {n}", "lore":"Это лодка", "ambiguous":"замок", "other":"лук"}
            arb.write_bytes(w.encode(source))
            path = p.connect(folder, "ru", ["en", "fr"])
            cfg = p.read_config(folder)
            self.assertEqual(p.coverage(arb, cfg), (3, len(source)))
            expected = dict(source, object="Boat", fruit="apple", title="Play")
            self.assertEqual(p.translated(arb, cfg, "en"), expected)
            client = Languages(path, folder / "cache")
            reads = []
            def fetch(name):
                reads.append(name)
                return (p.CATALOG / name).read_bytes()
            self.assertTrue(client.select("en", fetch))
            self.assertEqual(reads, ["en.json"])
            self.assertEqual(client.text("Лодка", "Skiff"), "Skiff")
            self.assertEqual(client.text("Играть", ""), "")
            self.assertEqual(client.name("Лодка"), "Лодка")
            self.assertEqual(client.text("замок", "castle"), "castle")
            for key, value in source.items():
                if not key.startswith("name_"):
                    self.assertEqual(client.text(value), expected[key])
            self.assertFalse(client.select("fr", lambda _: b"corrupt"))
            self.assertEqual(client.text("Лодка", "Skiff"), "Лодка")
            self.assertTrue(client.select("fr", fetch))
            self.assertEqual(client.text("Лодка"), "Bateau")
            self.assertTrue(client.select("en", fetch))
            self.assertEqual(client.text("Лодка"), "Boat")
            self.assertEqual(reads, ["en.json", "fr.json"])

    def test_each_direction_and_both_spellings(self):
        for src in p.NAMES:
            dest = [x for x in p.NAMES if x != src]
            config = p.manifest(src, dest)
            for lang in dest:
                translated = p.translated(None, config, lang)
                for concept in OBJECTS:
                    lower = translated["w." + concept]
                    self.assertEqual(translated["t." + concept], lower[0].upper() + lower[1:])
                self.assertNotIn("w.lock", translated)
                self.assertNotIn("w.castle", translated)
