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

    def test_object_dictionary_search_is_local_and_meaning_specific(self):
        self.assertFalse(p.local_labels("ja","桜"))
        self.assertFalse(p.local_labels("de","Schloss"))
        self.assertEqual(p.local_labels("ja","りんご")[0]["terms"]["de"],"Apfel")
        self.assertEqual(p.local_labels("de","apfel")[0]["terms"]["ja"],"りんご")
        self.assertEqual(p.local_labels("ru","Лодка")[0]["terms"]["ja"],"ボート")

    def test_six_locales_include_kanji_and_preserve_author_names(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            names=root/"wordbricks.names.json"
            names.write_bytes(w.encode({"光":{"ru":"Хикару","de":"Hikaru"}}))
            path=p.connect(root,"ja",["ru","en","fr","uz","de"],cpp=True)
            config=p.read_config(root)
            self.assertEqual(p.counts(config),(116,80))
            self.assertEqual(len({r["value"] for r in config["originals"]}),196)
            client=Languages(path,root/"cache")
            fetch=lambda file:(p.CATALOG/file).read_bytes()
            self.assertTrue(client.select("ru",fetch))
            self.assertEqual(client.text("設定"),"Настройки")
            self.assertEqual(client.text("りんご"),"Яблоко")
            self.assertEqual(client.get("name_hero","光"),"Хикару")
            self.assertEqual(client.text("ターンを終了"),"ターンを終了")
            self.assertTrue(client.select("de",fetch))
            self.assertEqual(client.text("セーブ"),"Spiel speichern")
            self.assertEqual(client.text("プレイヤー {name}"),"Spieler {name}")
            self.assertEqual(client.text("設定",""),"")
            self.assertTrue(client.select("ja",fetch))
            self.assertEqual(client.text("設定"),"設定")

    def test_extended_ui_without_word_matching_loads_verified_packs(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            for words in (False,True):
                path=p.connect(root,"de",["en","ja"],words=words)
                cfg=p.read_config(root)
                client=Languages(path,root/"cache")
                self.assertTrue(client.select("ja",lambda f:(p.CATALOG/f).read_bytes()))
                self.assertEqual(client.text("Einstellungen"),"設定")
                self.assertEqual(client.text("Apfel"),"りんご" if words else "Apfel")
                self.assertEqual(p.lookup(cfg,"ja")("play","Spielen")[0],"プレイ")
                self.assertEqual(p.lookup(cfg,"ja")("object","Apfel")[0],"りんご" if words else "Apfel")
                self.assertEqual(p.counts(cfg),(116,80 if words else 0))

    def test_bundled_locale_is_verified_and_usable_without_a_public_url(self):
        import json
        with TemporaryDirectory() as scratch:
            root=Path(scratch)
            for words in (False,True):
                path=p.connect(root,"ru",["kk"],words=words)
                config=p.read_config(root)
                client=Languages(path,root/"cache")
                self.assertTrue(client.select("kk",lambda f:self.fail("Unexpected download")))
                self.assertEqual(client.text("Настройки"),"Баптаулар")
                self.assertEqual(client.text("Яблоко"),"Алма" if words else "Яблоко")
                self.assertEqual(client.text("Игрок {name}"),"Ойыншы {name}")
                self.assertTrue(client.select("ru"))
                self.assertEqual(client.text("Настройки"),"Настройки")
                config["languages"][0]["bundled"]+=" "
                corrupt=root/"corrupt.json"
                corrupt.write_text(json.dumps(config),encoding="utf-8")
                bad=Languages(corrupt,root/"empty")
                self.assertFalse(bad.select("kk",lambda f:self.fail("Unexpected download")))
                self.assertEqual(bad.text("Настройки"),"Настройки")

    def test_each_direction_and_both_spellings(self):
        for src in p.NAMES:
            dest = [x for x in p.NAMES if x != src]
            config = p.manifest(src, dest)
            for lang in dest:
                translated = p.translated(None, config, lang)
                for concept in OBJECTS:
                    if src in p.EXTENDED_CODES:
                        self.assertIn("t." + concept, translated)
                        self.assertNotIn("w." + concept, translated)
                        continue
                    lower = translated["w." + concept]
                    self.assertEqual(translated["t." + concept], lower[0].upper() + lower[1:])
                self.assertNotIn("w.lock", translated)
                self.assertNotIn("w.castle", translated)
