import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import project
import wordbricks as w


class CatalogTest(unittest.TestCase):
    def test_localized_note_requires_matching_form(self):
        sense = "Судно. Selected Russian instrumental singular reading."
        entry = {"sense":sense, "partOfSpeech":"noun",
                 "formOf":{"language":"ru", "analyses":[["instrumental","singular"]]}}
        self.assertEqual(w.display_sense(entry), "Судно. Творительный падеж, единственное число.")
        self.assertEqual(entry["sense"], sense)
        entry["formOf"]["analyses"] = [["instrumental","plural"]]
        self.assertEqual(w.display_sense(entry), sense)
        self.assertEqual(w.display_sense({"sense":sense}), sense)

    def test_short_grammar_labels(self):
        for tag, label in [("noun", "существительное"), ("verb", "глагол"), ("adjective", "прилагательное")]:
            self.assertEqual(w.display_sense({"sense": f"слово ({tag})"}), f"слово ({label})")
        self.assertEqual(w.display_sense({"sense":"(noun) внутри"}), "(noun) внутри")

    def test_lookup_and_integrity(self):
        assets = {}
        def pack(name, **fields):
            data = w.encode(dict(fields, version=w.VERSION, schemaVersion=1))
            assets[name] = data
            return {"file": name, "byteCount": len(data), "sha256": w.sha(data)}
        row = {"conceptId":"boats", "entryKind":"form", "terms":{"en":"boats","ru":"лодки"},
               "formOf":{"lemma":"лодка"}, "compactEligiblePairs":[]}
        data = pack("entries-00000.json", entries=[row])
        loc = pack("search/ru/1234/00000.json", format="locators-v1", language="ru",
                   entries=[{"file":data["file"],"index":0,"searchKey":"лодки","conceptId":"boats"}])
        group = pack("search/ru/1234/index.json", chunks=[dict(loc, minKey="лодка", maxKey="лодки")])
        index = pack("search/ru/index.json", groups=[{"prefix":"л","index":group}])
        digest = pack("manifest.json", languages=["ru","en"], chunks=[data], searchIndexes={"ru":index},
                      searchNormalization="nfkc-lower-apostrophe-v1")["sha256"]
        calls = []
        def get(url, limit):
            self.assertTrue(url.startswith(w.ORIGIN+w.VERSION+"/"))
            name = url.removeprefix(w.ORIGIN+w.VERSION+"/")
            calls.append(name)
            self.assertLessEqual(len(assets[name]),limit)
            return assets[name]
        with patch.dict(w.PUBLICATION,manifestSha256=digest):
            reader = w.WordCatalog(get)
            self.assertEqual(reader.lookup("ru"," ЛОДКИ ",target="en"),([row],False))
            self.assertEqual(reader.lookup("ru","лодки",target="en",basic=True),([],False))
            self.assertEqual(reader.lookup("ru","тест"),([],False))
            self.assertEqual(len(calls),5)
            self.assertEqual(w.search_key("  oʻZBEK  "), "o'zbek")
            assets[data["file"]] = assets[data["file"]].replace(b"boats", b"other")
            with self.assertRaises(ValueError):
                w.WordCatalog(get).lookup("ru","лодки")
            with self.assertRaises(ValueError):
                reader._asset({"file":"../outside.json","sha256":"0"*64})
            self.assertEqual(len(calls),10)

    def test_word_link_preserves_existing_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            folder, second = path/"first", path/"second"
            arb = path/"private.arb"
            old = project.connect(folder,"ru",["fr"])
            original = old.read_bytes()
            with patch.object(project, "LINK", path/"links.json"):
                project.LINK.write_bytes(w.encode({"folder":str(folder.resolve()),
                    "target":str(old),"arb":str(arb)}))
                self.assertEqual(len(project.connections()),1)
                target = project.connect(folder)
                project.remember(folder,target,words=True)
                self.assertEqual(project.connections()[0]["arb"],str(arb.resolve()))
                cfg = project.read_config(folder)
                self.assertEqual(cfg["languages"], json.loads(original)["languages"])
                self.assertEqual(cfg["dictionary"]["detailed"]["sha256"], w.PUBLICATION["detailed"]["sha256"])
                project.remember(second,project.connect(second),words=True)
                self.assertEqual(project.read_config(second)["format"],"wordbricks.dictionary.v1")
                project.remember(second,project.connect(second,"fr",["ru"]))
                self.assertEqual(len(project.connections()),2)
                self.assertEqual(project.read_config(second)["dictionary"],cfg["dictionary"])
                self.assertEqual(project.read_config(folder),cfg)
                before = project.LINK.read_bytes()
                with patch.object(project, "LINK_LIMIT", len(before)):
                    third = path / "third"
                    with self.assertRaises(ValueError):
                        project.remember(third, project.connect(third), words=True)
                self.assertEqual(project.LINK.read_bytes(), before)
                old.write_text('{"format":"wordbricks.phrases.v1", "custom":true}')
                with self.assertRaises(ValueError):
                    project.connect(folder)
                self.assertTrue(json.loads(old.read_bytes())["custom"])
