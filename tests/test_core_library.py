"""Offline coverage, round-trip, ambiguity and integrity checks against the signed bundle."""
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import core_library as core
import wordbricks as sdk


class CoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pack = json.loads(core.PACK.read_bytes())
        cls.library = core.bundled()

    def test_every_direction_has_the_exact_sense_and_reference(self):
        index = self.library
        self.assertEqual(len(index.directions), 42)
        self.assertGreaterEqual(len(index.by_id), 6160)
        for lang in core.LANGUAGES:
            other = set(core.LANGUAGES) - {lang}
            for key, entry in index.by_id.items():
                match, = index.lookup(lang, entry["terms"][lang], concept_id=key)
                self.assertEqual(match["conceptId"], key)
                for target in other:
                    self.assertEqual(match["terms"][target], entry["terms"][target])
            for code in other:
                self.assertEqual(index.directions[lang+"-"+code], len(index.by_id))
                result, = index.lookup(lang, index.by_id["apple"]["terms"][lang], target=code, concept_id="apple")
                self.assertEqual(result["translation"], index.by_id["apple"]["terms"][code])
        with self.assertRaises(ValueError):
            index.lookup("de", "Burg", target="de")
        with self.assertRaises(ValueError):
            index.lookup("xx", "apple")

    def test_whole_terms_homographs_and_context(self):
        find = self.library.lookup
        rows = find("ru", " ЗАМОК ", target="kk")
        self.assertEqual({r["conceptId"]:r["translation"] for r in rows}, {"lock":"құлып","castle":"қамал"})
        self.assertEqual(find("ru","замок",target="ja",concept_id="lock")[0]["translation"], "錠前")
        self.assertEqual(find("ja","城",target="de")[0]["translation"], "Burg")
        self.assertFalse(find("ru", "замок", concept_id="apple"))
        self.assertFalse(find("en", "apple in the jar"))
        self.assertFalse(find("kk", "алма|castle"))
        self.assertEqual(find("uz", "O‘RIK", target="ru")[0]["translation"], "абрикос")
        self.assertEqual(find("en", "ＡＰＰＬＥ", target="ru")[0]["translation"], "яблоко")
        rows[0]["terms"]["de"] = "mutated"
        self.assertEqual(find("ja","城",target="de")[0]["translation"], "Burg")

    def test_form_not_lemma_or_automatic_sentence(self):
        for lang, word, parent in (("ru","кошками","cat"), ("fr","mangeons","eat"),
                                   ("uz","kitoblarni","book"), ("uz","bo‘rilar","wolf")):
            row, = self.library.lookup(lang, word, target="de", concept_id=parent)
            self.assertEqual(row["match"], "lemma")
            self.assertEqual(row["lemmaTranslation"], self.library.by_id[parent]["terms"]["de"])
            self.assertNotIn("translation", row)
        row, = self.library.lookup("ru", "аккумулировав", target="de")
        self.assertEqual(row["terms"]["ru"], "аккумулировать")
        row, = self.library.lookup("en","answered",target="ja")
        self.assertEqual(row["example"], "彼は質問に答えた")
        self.assertNotIn("translation", row)
        plural, = self.library.lookup("en", "apples", target="kk")
        self.assertEqual(plural["translation"], "алмалар")
        self.assertEqual(self.library.family(plural["conceptId"])[0]["conceptId"], "apple")
        self.assertEqual({r["match"] for r in self.library.lookup("ja", "本")}, {"base","form"})

    def test_export_update_and_integrity(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)/"public.json"
            core.export_public(path)
            raw = path.read_bytes()
            self.assertEqual(sdk.sha(raw), self.pack["sha256"])
            self.assertEqual(core.Core(self.pack, update=path, digest=sdk.sha(raw)).version, self.library.version)
            with self.assertRaisesRegex(ValueError, "New JSON"):
                core.export_public(path)
            self.assertEqual(path.read_bytes(), raw)
            with self.assertRaisesRegex(ValueError, "checksum"):
                core.read_public(path, "0"*64)
            doc = json.loads(raw)
            doc["entries"][0]["sense"] = "edited"
            del doc["version"]
            doc["version"] = sdk.sha(sdk.encode(doc))[:16]
            path.write_bytes(sdk.encode(doc)+b"\n")
            with self.assertRaisesRegex(ValueError, "Changed or lost"):
                core.Core(self.pack, update=path, digest=sdk.sha(path.read_bytes()))
        for key in ("sha256", "lemmaSha256"):
            with self.assertRaisesRegex(ValueError, "checksum"):
                core.Core(dict(self.pack, **{key:"0"*64}))

    def test_append_only_weekly_update_is_local_and_preserves_the_form_index(self):
        doc = core.unpack(self.pack)
        count = len(doc["entries"])
        # A reviewed new meaning can share a surface with an existing term.
        entry = dict(doc["entries"][0], conceptId="zz-weekly-fixture", source="reviewed", sense="Fixture")
        doc["entries"].append(entry)
        doc["directions"] = dict.fromkeys(doc["directions"], count+1)
        del doc["version"]
        doc["version"] = sdk.sha(sdk.encode(doc))[:16]
        raw = sdk.encode(doc)+b"\n"
        with TemporaryDirectory() as folder:
            path = Path(folder)/"next.json"
            path.write_bytes(raw)
            newer = core.Core(self.pack, update=path, digest=sdk.sha(raw))
        self.assertNotEqual(newer.version, self.library.version)
        self.assertEqual(len(newer.by_id), count+1)
        self.assertNotIn(entry["conceptId"], self.library.by_id)
        for src in core.LANGUAGES:
            for dst in core.LANGUAGES.keys()-{src}:
                row, = newer.lookup(src, entry["terms"][src], target=dst, concept_id=entry["conceptId"])
                self.assertEqual(row["translation"], entry["terms"][dst])
        self.assertEqual(newer.lookup("ru", "кошками"), self.library.lookup("ru", "кошками"))
        # The same new weekly meaning must also be safe when shipped inside
        # the SDK before the next independently reviewed Chinese supplement.
        pack = dict(self.pack, metadata={k:v for k,v in doc.items() if k != "entries"},
                    sha256=sdk.sha(raw),
                    columns={k:[row.get(k) for row in doc["entries"]] for k in self.pack["columns"]},
                    terms={c:[row["terms"][c] for row in doc["entries"]] for c in core.LANGUAGES})
        edition = core.Core(pack)
        self.assertEqual(edition.coverage()["zh-Hans"]["missing"],
                         self.library.coverage()["zh-Hans"]["missing"] + 1)
        self.assertEqual(edition.lookup("ru", entry["terms"]["ru"], concept_id=entry["conceptId"],
                                        target="zh-Hans"), [])
        self.assertNotIn("zh-Hans", edition.localized(entry["conceptId"])["terms"])
        with patch.object(core, "bundled", return_value=edition):
            import shared_library
            shared = shared_library.bundled.__wrapped__()
            self.assertIsNone(shared.resolve("core."+entry["conceptId"], "ru", entry["terms"]["ru"], "zh-Hans"))
            self.assertEqual(shared.resolve("core."+entry["conceptId"], "ru", entry["terms"]["ru"], "en"),
                             entry["terms"]["en"])

    def test_cli_local_even_for_unknown_queries(self):
        args = SimpleNamespace(command="lookup", core=True, concept=None, to="de", language="ja",
                               word="城", core_file=None, sha256=None)
        for word in ("城","未知の語句"):
            args.word = word
            with patch.object(sdk.WordCatalog, "lookup", side_effect=AssertionError), patch("sys.stdout",io.StringIO()) as out:
                sdk.run(args)
                data = json.loads(out.getvalue())
                self.assertEqual(len(data["entries"]), int(word=="城"))
                self.assertEqual(data["version"], self.library.version)
                self.assertIn("by-sa/4.0",data["sources"]["license"])
