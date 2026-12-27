"""Attach only the requested, offline Core selections to a game's resource folder."""
import json
import os
from pathlib import Path
import re

from core_assets import MODULES
from core_library import LEGACY, require
from instance import project_write
from local_catalog import encode, project_path, regular, staged_result, unique_keys
from wordbricks import Dictionary, game_resource

FORMAT = "wordbricks.game.project.v1"
NAME = "wordbricks.game.json"
LIMIT = 256 * 1024
MAX_PACKS = 512


def path(folder):
    root = Path(folder).resolve()
    target = project_path(root).with_name(NAME)
    require(root.is_dir() and target.resolve() == target, "Missing project or linked game resources")
    return target


def pack_id(selection):
    require(isinstance(selection, dict) and selection.keys() == {"source","target","length","difficulty"},
            "Invalid Core game selection")
    source, target, length, level = (selection[k] for k in ("source","target","length","difficulty"))
    require(isinstance(source, str) and isinstance(target, str) and source in LEGACY and target in LEGACY
            and source != target and (length is None or type(length) is int and 0 < length <= 256)
            and (level is None or type(level) is int and 1 <= level <= 3), "Invalid Core game selection")
    return f"{source}-{target}" + (f"-l{length}" if length else "") + (f"-d{level}" if level else "")


def _read(target):
    if not target.exists() and not target.is_symlink():
        return None
    require(regular(target, LIMIT), "Invalid game manifest")
    data = target.read_bytes()
    doc = json.loads(data, object_pairs_hook=unique_keys)
    require(isinstance(doc, dict) and doc.keys() == {"format","edition","catalogVersion","packs"}
            and doc["format"] == FORMAT and doc["edition"] == MODULES
            and isinstance(doc["catalogVersion"], str) and isinstance(doc["packs"], list)
            and 0 < len(doc["packs"]) <= MAX_PACKS and data == encode(doc) + b"\n",
            "Unknown or edited game manifest. Existing files have been kept.")
    last = ""
    for item in doc["packs"]:
        require(isinstance(item, dict) and item.keys() == {"id","file","selection","sha256","byteCount","pairCount"},
                "Unexpected game pack metadata")
        key = pack_id(item["selection"])
        require(item["id"] == key and key > last and item["file"] == f"wordbricks-{key}.json"
                and isinstance(item["sha256"], str) and re.fullmatch("[a-f0-9]{64}", item["sha256"])
                and type(item["byteCount"]) is int and 0 < item["byteCount"] <= 4*1024*1024
                and type(item["pairCount"]) is int and item["pairCount"] > 0, "Invalid game pack metadata")
        last = key
    return doc


def _build(selection, book):
    key = pack_id(selection)
    data, receipt = game_resource(**selection, book=book)
    return data, dict(id=key, file=f"wordbricks-{key}.json", selection=selection,
                      **{k:receipt[k] for k in ("sha256","byteCount","pairCount")})


def _matches(file, data):
    return file.exists() and regular(file, len(data)) and file.read_bytes() == data


def _verify(target, doc, book):
    require(doc["catalogVersion"] == book.manifest["catalogVersion"], "Wrong game version")
    for item in doc["packs"]:
        data, expected = _build(item["selection"], book)
        require(item == expected and _matches(target.parent / expected["file"], data),
                "Missing, modified or outdated game pack: " + item["id"])


def inspect(folder, *, verify=True):
    """A project picker only needs names. The build check reproduces every byte from Core."""
    target = path(folder)
    doc = _read(target)
    if verify:
        require(doc is not None, "No Core game packs attached")
        _verify(target, doc, Dictionary())
    elif doc:
        for item in doc["packs"]:
            item_path = target.parent / item["file"]
            require(item_path.exists() and regular(item_path, item["byteCount"])
                    and item_path.stat().st_size == item["byteCount"], "Missing game resource")
    return doc


def _create(file, data):
    with staged_result(file, data) as tmp:
        os.link(tmp, file)


def attach(folder, source, target, *, length=None, difficulty=None, preview=False):
    """Publish the index last. Never alter older UI, Connect, game or archive files."""
    selection = dict(source=source, target=target, length=length, difficulty=difficulty)
    index = path(folder)
    book = Dictionary()
    data, item = _build(selection, book)
    resource = index.parent / item["file"]

    def prepare():
        before = _read(index)
        if before:
            _verify(index, before, book)
            if item in before["packs"]:
                return before, None
        packs = (before["packs"] if before else []) + [item]
        next_doc = dict(format=FORMAT, edition=MODULES, catalogVersion=book.manifest["catalogVersion"],
                        packs=sorted(packs, key=lambda r:r["id"]))
        raw = encode(next_doc) + b"\n"
        require(len(packs) <= MAX_PACKS and len(raw) <= LIMIT, "Too many game packs")
        # A crash can leave a complete resource without the index entry. Only reuse an exact match.
        require(not resource.is_symlink() and (not resource.exists() or _matches(resource, data)),
                "Game resource path already in use: " + resource.name)
        return before, raw

    if preview:
        _, raw = prepare()
        return dict(item, status="planned" if raw else "current")
    with project_write(Path(folder)):
        require(path(folder) == index, "Game folder changed")
        before, raw = prepare()
        if raw is None:
            return dict(item, status="current")
        created = not resource.exists()
        if created:
            _create(resource, data)
        try:
            require(_matches(resource, data) and path(folder) == index and _read(index) == before,
                    "Game files changed during setup")
            if before is None:
                _create(index, raw)
            else:
                with staged_result(index, raw) as tmp:
                    require(_read(index) == before, "Game manifest changed during setup")
                    tmp.replace(index)
        except Exception:
            if created and _matches(resource, data) and _read(index) == before:
                resource.unlink()
            raise
        return dict(item, status="added")
