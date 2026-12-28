"""Offline, self-contained tests for the Core game and optional language modules."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zlib

import core_assets as assets
from core_library import bundled
from local_catalog import encode, search_key, sha
import wordbricks as sdk


def fixture(language="ru", word="лодками", parent="boat", verb=False):
    terms = dict(en="boats", ru="лодками", uz="qayiqlar", fr="bateaux")
    terms[language] = word
    row = dict(conceptId="test-form", entryKind="form", partOfSpeech="verb" if verb else "noun",
               sense="Test", terms=terms, game={"compactEligiblePairs":[]},
               formOf=dict(language=language, baseConceptId=parent,
               lemma=bundled().by_id[parent]["terms"][language], analyses=[["plural"]]))
    selected = language+"-"+sha(search_key(word).encode())[0]
    parts, data = {}, {}
    for h in "0123456789abcdef":
        key = language+"-"+h
        rows = [row] if key == selected else []
        raw = encode(rows)
        blob = data[key] = zlib.compress(raw)
        parts[key] = dict(sha256=sha(blob), byteCount=len(blob), rawBytes=len(raw), entries=len(rows))
    return dict(edition=assets.MODULES, parts=parts), data, selected


class CoreAssets(unittest.TestCase):
    def test_ui_only_compiler_has_no_game_or_dictionary_imports(self):
        # Applications can continue to vendor just the UI compiler and their language packs.
        code = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
for name in ('core_assets','core_library','game_project'):
    sys.modules[name] = None
def offline(event, args):
    if event == 'open' and Path(str(args[0])).name in {'dictionary.json','core.json','core-game.json'}:
        raise AssertionError('Unexpected vocabulary dependency')
sys.addaudithook(offline)
import project, instance
instance.home = lambda: Path.cwd()/'profile'
folder = Path.cwd()/'app'
folder.mkdir()
project.connect(folder,'ru',['en'])
source = folder/'app_ru.json'
source.write_bytes(project.encode(dict(play='Играть')))
target = folder/'ui.json'
assert project.build_ui(folder, source, destination=target)['ready']
assert project.application_ui(folder, source, reuse=target)['en']['play'] == 'Play'
"""
        with TemporaryDirectory() as tmp:
            result = subprocess.run([sys.executable,"-I","-B","-X","utf8","-c",code,str(assets.CATALOG.parent)],
                                    cwd=tmp, capture_output=True, timeout=15, encoding="utf-8")
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_clean_process_does_not_open_archives_for_core_projects_or_review(self):
        # Guard imports, not just the search call. The legacy descriptor is optional for these flows.
        code = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
def offline(event, args):
    if event == 'open' and Path(str(args[0])).name in {'dictionary.json','wordbricks-basic.zip',
                                                       'wordbricks-dictionary.zip','2026.11.28.1.1.zip'}:
        raise AssertionError('Unexpected archive dependency')
    if event in {'socket.connect','socket.getaddrinfo'}:
        raise AssertionError('Unexpected network request')
sys.addaudithook(offline)
import project, game_project, core_library, cloud_stream, weekly, wordbricks
import instance
instance.home = lambda: Path.cwd()/'profile'
game = Path.cwd()/'example'
game.mkdir()
project.connect(game,'ru',['en','uz'])
assert 'dictionary' not in project.read_config(game)
source = game/'ui_ru.json'
source.write_bytes(project.encode(dict(building='Замок')))
review = project.review(game, source, core=True)
assert {s['conceptId'] for s in review['rows'][0]['core']} == {'lock', 'castle'}
assert core_library.bundled().lookup('ru','лодка',target='en')[0]['translation'] == 'boat'
game_project.attach(game,'en','ru',length=5,difficulty=1)
assert game_project.inspect(game)['packs'][0]['pairCount'] == 232
book = wordbricks.Dictionary()
assert cloud_stream.catalog()['dataset'] == book.digest
assert weekly.plan(book, weekly.START)
"""
        with TemporaryDirectory() as tmp:
            result = subprocess.run([sys.executable,"-I","-B","-X","utf8","-c",code,str(assets.CATALOG.parent)],
                                    cwd=tmp, capture_output=True, timeout=30, encoding="utf-8")
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_old_reader_can_load_only_the_frozen_descriptor(self):
        import local_catalog
        self.assertEqual(sdk.PUBLICATION, local_catalog.PUBLICATION)
        self.assertEqual(sdk.PUBLICATION["manifestSha256"], sdk.BASE_MANIFEST)
        self.assertEqual(sdk.PUBLICATION["basic"]["sha256"], sdk.Dictionary().digest)
        with TemporaryDirectory() as tmp, patch.object(local_catalog, "CATALOG", Path(tmp) / "v1"):
            file = Path(tmp) / "dictionary.json"
            file.write_bytes(b"{}")
            with self.assertRaises(ValueError):
                sdk.dictionary_config(True)
            self.assertEqual(sdk.dictionary_config()["version"], sdk.VERSION)
            self.assertEqual(len(sdk.Dictionary().rows), 28392)

    def test_game_export_is_scoped_reproducible_and_never_replaces_work(self):
        with TemporaryDirectory() as tmp, patch.object(sdk, "download", side_effect=AssertionError), \
                patch.object(sdk, "archive", side_effect=AssertionError):
            path = Path(tmp) / "project" / "level.json"
            options = dict(length=5, difficulty=1)
            receipt = sdk.export_game(path, "en", "ru", **options)
            raw = path.read_bytes()
            doc = json.loads(raw)
            self.assertEqual(receipt["sha256"], sha(raw))
            self.assertEqual(receipt["byteCount"], len(raw))
            self.assertEqual(doc["format"], "wordbricks.game.v1")
            self.assertEqual(doc["edition"], assets.MODULES)
            self.assertEqual(doc["sources"]["license"], "https://creativecommons.org/licenses/by-sa/4.0/")
            self.assertTrue(doc["sources"]["attribution"])
            self.assertGreater(doc["pairCount"], 0)
            self.assertEqual(doc["pairCount"], len(doc["pairs"]))
            self.assertEqual(doc["pairs"], list(sdk.Dictionary().select("en", "ru", **options)))
            self.assertTrue(all(len(sdk.key(r["word"])) == 5 and r["generationClass"] == 1
                                and r["translationRevision"] and r["conceptId"] for r in doc["pairs"]))
            self.assertEqual(receipt, sdk.export_game(path, "en", "ru", check=True, **options))
            cli = SimpleNamespace(command="export-game", output=path, source="en", target="ru", check=True, **options)
            with redirect_stdout(io.StringIO()) as out:
                sdk.run(cli)
            self.assertEqual(json.loads(out.getvalue()), receipt)
            with self.assertRaises(ValueError):
                sdk.export_game(path, "ru", "en", check=True, **options)
            path.write_text("manual edit")
            for check in (True, False):
                with self.assertRaises(ValueError):
                    sdk.export_game(path, "en", "ru", check=check, **options)
                self.assertEqual(path.read_text(), "manual edit")
            other = path.with_name("empty.json")
            for target, opts in (("ja", {}), ("en", {}), ("ru", {"difficulty":4}),
                                 ("ru", {"length":0}), ("ru", {"length":999})):
                with self.assertRaises(ValueError):
                    sdk.export_game(other, "en", target, **opts)
                self.assertFalse(other.exists())

    def test_reverse_game_readings_and_batch_use_one_verified_local_pass(self):
        doc, data, name = fixture()
        base = dict(conceptId="boat", entryKind="base", partOfSpeech="noun", sense="Test",
                    terms=dict(en="boat", ru="лодка", uz="qayiq", fr="bateau"),
                    game={"compactEligiblePairs":["en:ru"]}, approvalSha256="receipt")
        raw = encode([base])
        part = data["anchors"] = zlib.compress(raw)
        doc["parts"]["anchors"] = dict(sha256=sha(part), byteCount=len(part), rawBytes=len(raw), entries=1)
        with TemporaryDirectory() as tmp, patch.object(assets, "load_assets", return_value=doc), \
                patch.object(sdk, "download", side_effect=AssertionError):
            root = Path(tmp).resolve()
            for key, blob in data.items():
                (root/(key+".wbz")).write_bytes(blob)
            catalog = assets.GameCatalog(root)
            with patch.object(assets, "local_part", wraps=assets.local_part) as load:
                result = catalog.lookup_many("en", ["Boats", "boat", "unknown", " boats "], target="ru")
                self.assertEqual(load.call_count, len(data))
            self.assertEqual(result["boats"][0]["terms"]["ru"], "лодками")
            self.assertNotIn("approvalSha256", result["boat"][0])
            self.assertEqual(result["unknown"], [])
            self.assertEqual(catalog.lookup("en", "boats", target="ru", basic=True), ([], False))
            self.assertEqual(catalog.lookup("en", "boat", target="ru", basic=True)[0], result["boat"])
            self.assertEqual(catalog.lookup("fr", "bateaux", target="ru")[0], result["boats"])
            for origin, target in [("en", "en"), ("en", "ja"), ("ja", "ru"), ("ru", None)]:
                with self.assertRaises(ValueError):
                    catalog.lookup(origin, "boat", target=target, basic=True)
            cli = SimpleNamespace(command="lookup", language="en", word="boats", to="ru", concept="boat",
                                  core_file=None, sha256=None, core=False, all_readings=root)
            with redirect_stdout(io.StringIO()) as out:
                sdk.run(cli)
            self.assertEqual(json.loads(out.getvalue())["entries"], result["boats"])
            (root/(name+".wbz")).write_bytes(b"corrupt")
            with self.assertRaises(ValueError):
                catalog.lookup("en", "boat")

    def test_game_is_offline_and_bound_to_existing_receipts(self):
        with patch.object(sdk, "archive", side_effect=AssertionError), patch.object(sdk, "download", side_effect=AssertionError):
            game = sdk.Dictionary()
        self.assertEqual(len(game.rows), 28392)
        self.assertEqual(sha(encode(game.rows)), assets.PAIR_DIGEST)
        self.assertEqual(len(game.manifest["pairCounts"]), 12)
        with self.assertRaises(ValueError):
            sdk.Dictionary(version="unrelated")
        with self.assertRaises(ValueError):
            sdk.Dictionary(digest="0"*64)
        with TemporaryDirectory() as tmp, patch.object(assets, "ASSETS", Path(tmp)/"bad"):
            assets.ASSETS.write_text("{}")
            with self.assertRaisesRegex(ValueError, "checksum"):
                sdk.Dictionary()

    def test_optional_lookup_is_exact_pinned_private_and_cached(self):
        doc, data, selected = fixture()
        get = Mock(return_value=data[selected])
        with patch.object(assets, "load_assets", return_value=doc):
            reader = assets.FormReader(fetch=get)
        find = bundled().lookup
        self.assertEqual(find("ru", "несуществующийзапрос", forms=reader), [])
        self.assertEqual(find("ru", "лодками", target="de", forms=reader)[0]["match"], "lemma")
        get.assert_not_called()
        result, = find("ru", " ЛОДКАМИ ", target="en", forms=reader)
        self.assertEqual((result["match"], result["translation"]), ("form", "boats"))
        self.assertNotIn("game", result)
        reader.lookup("ru", "лодками")[0]["terms"]["en"] = "corrupt"
        self.assertEqual(find("ru", "лодками", target="en", forms=reader, concept_id="boat")[0], result)
        self.assertEqual(find("ru", "лодками", forms=reader, concept_id="unrelated"), [])
        get.assert_called_once_with(assets.ORIGIN+assets.MODULES[:16]+"/"+selected+".wbz", len(data[selected]))

    def test_example_and_parent_alignment(self):
        doc, data, selected = fixture("fr", "mangeons", "eat", verb=True)
        with patch.object(assets, "load_assets", return_value=doc):
            reader = assets.FormReader(fetch=lambda *a: data[selected])
            result, = bundled().lookup("fr", "mangeons", target="en", forms=reader)
            self.assertIn("example", result)
            self.assertNotIn("translation", result)
        wrong = Mock()
        wrong.lookup.return_value = reader.lookup("fr", "mangeons")
        with self.assertRaisesRegex(ValueError, "another edition"):
            bundled().lookup("ru", "лодками", target="en", forms=wrong)
        wrong.lookup.return_value = []
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            bundled().lookup("ru", "лодками", target="en", forms=wrong)

    def test_install_failure_retry_and_repeated_offline_cli(self):
        doc, data, selected = fixture()
        with TemporaryDirectory() as tmp, patch.object(assets, "load_assets", return_value=doc):
            root = Path(tmp).resolve()
            clips = root / "input"
            clips.mkdir()
            for key, blob in data.items():
                (clips/(key+".wbz")).write_bytes(blob)
            broken = clips/"ru-f.wbz"
            broken.write_bytes(b"bad")
            with self.assertRaises(ValueError):
                assets.install_forms(root, "ru", directory=clips)
            self.assertIsNone(assets.installed_forms(root, "ru"))
            self.assertFalse(list(root.rglob("*.wbz"))[16:])
            broken.write_bytes(data["ru-f"])
            folder = assets.install_forms(root, "ru", directory=clips)
            self.assertEqual(len(list(folder.iterdir())), 16)
            self.assertEqual(assets.install_forms(root, "ru", fetch=Mock(side_effect=AssertionError)), folder)
            args = SimpleNamespace(command="lookup", language="ru", word="лодками", to="en", concept=None,
                                   core_file=None, sha256=None, core=False)
            with patch.object(sdk, "CACHE", root), patch.object(sdk, "download", side_effect=AssertionError), \
                    redirect_stdout(io.StringIO()) as out:
                sdk.run(args)
                self.assertEqual(json.loads(out.getvalue())["entries"][0]["translation"], "boats")
            (folder/(selected+".wbz")).write_bytes(b"damaged")
            with self.assertRaises(ValueError):
                assets.installed_forms(root, "ru").lookup("ru", "лодками")
            with self.assertRaises(ValueError):
                assets.install_forms(root, "../ru", directory=clips)

    def test_reinstall_stages_only_damaged_parts_and_never_follows_links(self):
        doc, data, _ = fixture()
        with TemporaryDirectory() as tmp, patch.object(assets, "load_assets", return_value=doc):
            root = Path(tmp).resolve()
            fetch = Mock(side_effect=lambda url, size: data[Path(url).stem])
            folder = assets.install_forms(root, "ru", fetch=fetch)
            damaged = folder / "ru-0.wbz"
            missing = folder / "ru-f.wbz"
            damaged.write_bytes(bytes(len(data["ru-0"])))
            missing.unlink()
            intact = folder / "ru-1.wbz"
            before = intact.stat().st_mtime_ns
            extra = folder / "notes.txt"
            extra.write_bytes(b"keep")
            with self.assertRaises(ValueError):
                assets.install_forms(root, "ru", fetch=Mock(side_effect=[data["ru-0"], b"bad"]))
            self.assertEqual(damaged.read_bytes(), bytes(len(data["ru-0"])))
            self.assertFalse(missing.exists())
            fetch.reset_mock()
            self.assertEqual(assets.install_forms(root, "ru", fetch=fetch), folder)
            self.assertEqual([Path(c.args[0]).stem for c in fetch.call_args_list], ["ru-0", "ru-f"])
            self.assertEqual(intact.stat().st_mtime_ns, before)
            self.assertEqual(extra.read_bytes(), b"keep")
            self.assertEqual(assets.installed_forms(root, "ru").lookup("ru", "лодками")[0]["terms"]["en"], "boats")
            damaged.unlink()
            try:
                damaged.symlink_to(extra)
            except OSError:
                return  # Windows can restrict symlink creation.
            with self.assertRaisesRegex(ValueError, "Unsafe"):
                assets.install_forms(root, "ru", fetch=Mock(side_effect=AssertionError))
            self.assertEqual(extra.read_bytes(), b"keep")

    def test_new_edition_fetches_only_changed_or_corrupt_parts_without_editing_previous(self):
        doc, data, selected = fixture()
        with TemporaryDirectory() as tmp, patch.object(assets, "load_assets", return_value=doc):
            root = Path(tmp).resolve()
            previous = root / "core" / ("a" * 16) / "ru"
            previous.mkdir(parents=True)
            broken = next(name for name in data if name != selected)
            valid = next(name for name in data if name not in (selected, broken))
            for name, blob in data.items():
                (previous / (name + ".wbz")).write_bytes(
                    bytes(len(blob)) if name in (selected, broken) else blob)
            # Other languages and unrelated directories are never used.
            for folder in (previous.parent / "fr", root / "core" / "backups" / "ru"):
                folder.mkdir(parents=True)
                (folder / (broken + ".wbz")).write_bytes(data[broken])
            fetch = Mock(side_effect=lambda url, size: data[Path(url).stem])
            folder = assets.install_forms(root, "ru", fetch=fetch)
            self.assertCountEqual([Path(c.args[0]).stem for c in fetch.call_args_list], [selected, broken])
            self.assertEqual((previous / (selected + ".wbz")).read_bytes(), bytes(len(data[selected])))
            self.assertEqual((folder / (selected + ".wbz")).read_bytes(), data[selected])
            self.assertEqual(assets.installed_forms(root, "ru").lookup("ru", "лодками")[0]["terms"]["en"], "boats")
            (previous / (valid + ".wbz")).write_bytes(b"damaged after update")
            self.assertEqual((folder / (valid + ".wbz")).read_bytes(), data[valid])

    def test_corrupt_and_unbounded_input_never_enters_cache(self):
        doc, blobs, key = fixture()
        good = blobs[key]
        with patch.object(assets, "load_assets", return_value=doc):
            get = Mock(side_effect=[good[:-1], good])
            reader = assets.FormReader(fetch=get)
            with self.assertRaises(ValueError):
                reader.lookup("ru", "лодками")
            self.assertEqual(len(reader.lookup("ru", "лодками")), 1)
            self.assertEqual(get.call_count, 2)
        for bad, limit in ((good+b"!", len(zlib.decompress(good))), (good, 1), (good, assets.MAX_RAW+1)):
            with self.assertRaises(ValueError):
                assets.unpack_part(bad, dict(doc["parts"][key], byteCount=len(bad), sha256=sha(bad), rawBytes=limit))
