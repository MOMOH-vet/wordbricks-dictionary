"""Content-addressed local library updates. No project paths, keys, or code in a pack."""
from collections import defaultdict
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from instance import exclusive
from local_catalog import encode, regular, sha, staged_result, unique_keys
from shared_library import Library, MAX_BYTES, MAX_ENTRIES, check, identifier, language

FORMAT = "wordbricks.library.parts.v1"
DELTA = "wordbricks.library.delta.v1"
BLOCK = "wordbricks.library.block.v1"
DIGEST = re.compile("[0-9a-f]{64}")
MAX_INDEX = 512 * 1024
MAX_PART = 2 * 1024 * 1024


def _bucket(key):
    return sha(identifier(key).encode())[0]


def _encode_block(entries):
    return encode({"format":BLOCK, "entries":entries})


def _parts(library):
    # A new language or a changed term cannot invalidate other language columns.
    doc = library.document()
    groups = defaultdict(dict)
    for key, row in doc["entries"].items():
        bucket = _bucket(key)
        for code, text in row.pop("terms").items():
            groups[code + ":" + bucket][key] = text
        column = "refs" if key.startswith("core.") else "meta"
        groups[column + ":" + bucket][key] = row
    blocks, data = {}, {}
    for name, entries in groups.items():
        raw = _encode_block(entries)
        digest = sha(raw)
        blocks[name] = {"sha256":digest, "size":len(raw)}
        data[digest] = raw
    return blocks, data


def _validate(index):
    check(isinstance(index, dict) and set(index) == {"format","revision","languages","blocks"}
          and index["format"] == FORMAT and isinstance(index["revision"], str)
          and DIGEST.fullmatch(index["revision"]), "Invalid library manifest")
    codes, blocks = index["languages"], index["blocks"]
    check(isinstance(codes, dict) and 2 <= len(codes) <= 128, "Invalid language registry")
    for code, native in codes.items():
        language(code, native)
    check(isinstance(blocks, dict) and 0 < len(blocks) <= (len(codes)+2)*16, "Invalid block count")
    sizes = {}
    for name, meta in blocks.items():
        column, _, bucket = name.partition(":")
        check((column in ("meta","refs") or column in codes) and re.fullmatch("[0-9a-f]", bucket)
              and isinstance(meta, dict) and set(meta) == {"sha256", "size"}
              and isinstance(meta["sha256"], str) and DIGEST.fullmatch(meta["sha256"])
              and type(meta["size"]) is int and 0 < meta["size"] <= MAX_PART, "Invalid block")
        check(sizes.setdefault(meta["sha256"], meta["size"]) == meta["size"], "Inconsistent block lengths")
    check(sum(m["size"] for m in blocks.values()) <= MAX_BYTES * 4, "Oversized library update")
    return sizes


def package(library, folder, *, previous=None):
    """Only include changed block descriptors and new content. Write the index last."""
    blocks, data = _parts(library)
    index = dict(format=FORMAT, revision=library.revision, languages=library.languages, blocks=blocks)
    _validate(index)
    old = set()
    if previous is not None:
        prior, saved = _parts(previous)
        old = saved.keys()
        index.update(format=DELTA, base=previous.revision, removed=sorted(prior.keys() - blocks.keys()),
                     blocks={k:v for k,v in blocks.items() if v != prior.get(k)})
    raw = encode(index)
    check(len(raw) <= MAX_INDEX, "Oversized manifest")
    folder = Path(folder)
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    emitted = data.keys() - old
    for digest in sorted(emitted):
        with staged_result(folder/(digest + ".json"), data[digest]) as tmp:
            (folder/(digest + ".json")).hardlink_to(tmp)
    with staged_result(folder/"manifest.json", raw) as tmp:
        (folder/"manifest.json").hardlink_to(tmp)
    return dict(sha256=sha(raw), revision=library.revision, blocks=len(emitted),
                reused=len(data)-len(emitted), bytes=sum(len(data[d]) for d in emitted), manifestBytes=len(raw))


def _expand(update, active):
    check(isinstance(update, dict), "Invalid update")
    before = active["revision"] if active else None
    if update.get("format") != DELTA:
        _validate(update)
        check(before is None or before == update["revision"], "A full package cannot replace an active edition")
        return update
    check(active is not None and set(update) == {"format","base","revision","languages","blocks","removed"}
          and isinstance(update["base"], str) and DIGEST.fullmatch(update["base"])
          and before in (update["base"], update["revision"]), "This update requires a different base edition")
    removed, additions = update["removed"], update["blocks"]
    check(isinstance(removed, list) and all(isinstance(key, str) for key in removed)
          and removed == sorted(set(removed)) and isinstance(additions, dict)
          and not set(removed).intersection(additions), "Invalid delta")
    if before != update["revision"]:
        check(set(removed) <= active["blocks"].keys(), "Unknown block removal")
    blocks = {**active["blocks"], **additions}
    for key in removed:
        blocks.pop(key, None)
    return dict(format=FORMAT, revision=update["revision"], languages=update["languages"], blocks=blocks)


def _load_file(path, limit):
    check(regular(path, limit), "Linked or oversized library file")
    with path.open("rb") as stream:
        data = stream.read(limit+1)
    check(len(data) <= limit, "Oversized library file")
    return data


def _decode(data):
    return json.loads(data.decode("utf8"), object_pairs_hook=unique_keys)


def _block(data):
    item = _decode(data)
    check(isinstance(item, dict) and set(item) == {"format","entries"}
          and item["format"] == BLOCK and isinstance(item["entries"], dict)
          and 0 < len(item["entries"]) <= MAX_ENTRIES, "Invalid library block")
    return item["entries"]


def _assemble(index, read):
    entries = {}
    for name, meta in index["blocks"].items():
        column, bucket = name.split(":")
        data = read(meta["sha256"], meta["size"])
        check(isinstance(data, bytes) and len(data) == meta["size"] and sha(data) == meta["sha256"],
              "Damaged library block")
        rows = _block(data)
        for key, value in rows.items():
            check(_bucket(key) == bucket, "Entry in wrong block")
            unit = entries.setdefault(key, {"terms":{}})
            if column in ("meta","refs"):
                check((column == "refs") == key.startswith("core."), "Misplaced Core reference")
                check(isinstance(value, dict) and "terms" not in value, "Invalid meaning metadata")
                unit.update(value)
            else:
                unit["terms"][column] = value
        check(len(entries) <= MAX_ENTRIES, "Too many meanings")
    library = Library(entries, index["languages"])
    check(library.languages == index["languages"] and library.revision == index["revision"],
          "Different library after assembly")
    return library


def _root(cache):
    cache = Path(cache)
    check(not cache.is_symlink() and not (cache/"blocks").is_symlink(), "Linked library cache")
    return cache.resolve()


def _active(cache):
    pointer = cache/"manifest.json"
    if pointer.is_symlink():
        raise ValueError("Linked manifest")
    if not pointer.exists():
        return None
    index = _decode(_load_file(pointer, MAX_INDEX))
    _validate(index)
    return index


def load(cache):
    """Read one snapshot. A concurrent cleanup can retire an earlier edition."""
    root = _root(cache)
    index = _active(root)
    check(index is not None, "No active library")
    def read(digest, size):
        return _load_file(root/"blocks"/(digest+".json"), size)
    try:
        return _assemble(index, read)
    except FileNotFoundError:
        current = _active(root)
        if current is None or current == index:
            raise
        return _assemble(current, read)


def prune(cache, *, confirm=None):
    """Preview by default. Only retired, intact content-addressed objects qualify."""
    root = _root(cache)
    check(_active(root) is not None, "No active library")
    with exclusive(root/".library.lock") as locked:
        check(locked, "Another library update is running")
        index = _active(root)
        live = _validate(index)
        check(load(root).revision == index["revision"], "Verify the active library before cleanup")
        folder = root/"blocks"
        retired = {}
        for path in folder.iterdir():
            digest = path.stem
            if (path.name != digest + ".json" or not DIGEST.fullmatch(digest)
                    or digest in live or not regular(path, MAX_PART)):
                continue
            raw = _load_file(path, MAX_PART)
            if sha(raw) != digest:
                continue
            try:
                rows = _block(raw)
                if len({_bucket(k) for k in rows}) != 1 or _encode_block(rows) != raw:
                    continue
            except (ValueError, RecursionError):
                continue  # Preserve unknown formats and damaged data.
            retired[digest] = len(raw)
        plan = sha(encode([str(root), index["revision"], retired]))
        if confirm is not None:
            check(plan == confirm and _active(root) == index, "Cleanup preview is stale")
            for digest, size in retired.items():
                path = folder/(digest+".json")
                check(not folder.is_symlink() and sha(_load_file(path, size)) == digest,
                      "Cache changed during cleanup")
                path.unlink()
        return dict(revision=index["revision"], blocks=len(retired), bytes=sum(retired.values()),
                    applied=confirm is not None, plan=plan)


def install(cache, raw, expected, fetch):
    """Use a trusted manifest SHA-256, never one supplied by the download itself.

    fetch(digest, size) only receives missing object identities. A failed download
    cannot change the active edition or any valid object.
    """
    check(isinstance(raw, bytes) and len(raw) <= MAX_INDEX and sha(raw) == expected,
          "Unexpected library manifest")
    update = _decode(raw)
    root = _root(cache)
    blocks = root/"blocks"
    with exclusive(root/".library.lock") as locked:
        check(locked, "Another library update is running")
        active = _active(root)
        before = active["revision"] if active else None
        index = _expand(update, active)
        sizes = _validate(index)
        complete = encode(index)
        check(len(complete) <= MAX_INDEX, "Oversized manifest")
        blocks.mkdir(mode=0o700, exist_ok=True)
        needed = {}
        for digest, size in sizes.items():
            path = blocks/(digest+".json")
            check(not path.is_symlink(), "Linked library block")
            if (not path.exists() or not regular(path, size) or path.stat().st_size != size
                    or sha(_load_file(path, size)) != digest):
                check(not path.exists() or path.is_file(), "Unsafe cache object")
                needed[digest] = size
        with TemporaryDirectory(dir=root) as folder:
            stage = Path(folder)
            for digest, size in needed.items():
                data = fetch(digest, size)
                check(isinstance(data, bytes) and len(data) == size and sha(data) == digest,
                      "Incomplete library update")
                with staged_result(stage/digest, data) as tmp:
                    tmp.rename(stage/digest)
            def read(digest, size):
                path = stage/digest if digest in needed else blocks/(digest + ".json")
                return _load_file(path, size)
            _assemble(index, read)
            check(_active(root) == active and not blocks.is_symlink(), "Active library changed")
            for digest in needed:
                (stage/digest).replace(blocks/(digest+".json"))
            if before != index["revision"]:
                with staged_result(root/"manifest.json", complete) as tmp:
                    tmp.replace(root/"manifest.json")
        return dict(revision=index["revision"], changed=before != index["revision"],
                    downloaded=len(needed), reused=len(sizes)-len(needed), bytes=sum(needed.values()))


def install_folder(cache, package_dir, expected):
    directory = Path(package_dir)
    check(not directory.is_symlink(), "Linked package directory")
    raw = _load_file(directory/"manifest.json", MAX_INDEX)
    return install(cache, raw, expected,
                   lambda digest, size: _load_file(directory/(digest + ".json"), size))
