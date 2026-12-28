"""Standalone UI and offline game adapter. No desktop app, PyPI packages or account."""
import hashlib
import json
from pathlib import Path
import re
import ssl
import sys
import tempfile
import threading
import urllib.request

_LIMIT = 4 * 1024 * 1024
_LABEL_PARAMETER = re.compile(r"\{[a-zA-Z][a-zA-Z0-9_]*\}|%%|%(?:[0-9]+\$)?[-+#0']*(?:[0-9]+|\*(?:[0-9]+\$)?)?(?:\.(?:[0-9]+|\*(?:[0-9]+\$)?)?)?"
                              r"(?:hh|ll|[hljztL])?[diuoxXfFeEgGaAcCsSp@]")


class SharedLabels:
    """A complete subset compiled by localizer.py. Pass the digest from the app build."""
    def __init__(self, data, expected_sha256):
        if (not isinstance(data, bytes) or len(data) > _LIMIT
                or hashlib.sha256(data).hexdigest() != expected_sha256):
            raise ValueError("Label pack checksum mismatch")
        doc = json.loads(data.decode("utf8"))

        def slots(value):
            fixed, movable = [], []
            for token in _LABEL_PARAMETER.findall(value):
                (movable if token.startswith("{") or re.match(r"%[0-9]+\$", token) else fixed).append(token)
            return fixed, sorted(movable)

        def text(value):
            return isinstance(value, str) and value.strip()
        if (not isinstance(doc, dict) or doc.get("format") != "wordbricks.labels.v1"
                or not text(doc.get("source")) or not isinstance(doc.get("languages"), list)
                or not doc["languages"] or not isinstance(doc.get("entries"), list) or not doc["entries"]):
            raise ValueError("Invalid label pack")
        self.source = doc["source"]
        locales = {}
        for row in doc["languages"]:
            if (not isinstance(row, dict) or not text(row.get("locale")) or not text(row.get("nativeName"))
                    or row["locale"] in locales or row["locale"] == self.source):
                raise ValueError("Invalid label language")
            locales[row["locale"]] = row["nativeName"]
        self.locales = tuple(locales)
        self._entries = {}
        for row in doc["entries"]:
            if (not isinstance(row, dict) or not all(text(row.get(k)) for k in ("key", "original", "id"))
                    or row["key"] in self._entries or not isinstance(row.get("values"), list)
                    or len(row["values"]) != len(locales) or not all(map(text, row["values"]))
                    or any(slots(value) != slots(row["original"]) for value in row["values"])):
                raise ValueError("Incomplete label pack")
            self._entries[row["key"]] = row["id"], row["original"], dict(zip(locales, row["values"]))

    def read(self, key, original, target, *, meaning=None, authored=None):
        if authored is not None:
            return authored
        row = self._entries.get(key)
        if row and row[1] == original and (meaning is None or meaning == row[0]):
            return row[2].get(target, original)
        return original


def load_game(manifest, pack_id, read):
    """Open just one pack from the trusted game index. read(name) returns local bytes."""
    if not isinstance(manifest, bytes) or len(manifest) > 262144:
        raise ValueError("Invalid game index")
    index = json.loads(manifest)
    if (not isinstance(index, dict) or index.get("format") != "wordbricks.game.project.v1"
            or not isinstance(index.get("packs"), list) or not 1 <= len(index["packs"]) <= 512
            or not isinstance(pack_id, str) or not re.fullmatch(r"[a-z]{2}-[a-z]{2}(?:-l[1-9][0-9]{0,2})?(?:-d[123])?", pack_id)):
        raise ValueError("Invalid game index")
    matches = [p for p in index["packs"] if isinstance(p, dict) and p.get("id") == pack_id]
    if len(matches) != 1:
        raise ValueError("Missing or duplicate game pack")
    item = matches[0]
    selection = item.get("selection")
    if not isinstance(selection, dict):
        raise ValueError("Missing game selection")
    expected = (str(selection.get("source")) + "-" + str(selection.get("target"))
                + ("-l" + str(selection["length"]) if selection.get("length") is not None else "")
                + ("-d" + str(selection["difficulty"]) if selection.get("difficulty") is not None else ""))
    name = "wordbricks-" + pack_id + ".json"
    size = item.get("byteCount")
    if expected != pack_id or item.get("file") != name or type(size) is not int or not 0 < size <= _LIMIT:
        raise ValueError("Invalid game resource")
    raw = read(name)
    if not isinstance(raw, bytes) or len(raw) != size or hashlib.sha256(raw).hexdigest() != item.get("sha256"):
        raise ValueError("Game pack checksum mismatch")
    data = json.loads(raw)
    if (not isinstance(data, dict) or data.get("format") != "wordbricks.game.v1"
            or data.get("edition") != index.get("edition") or not data.get("edition")
            or data.get("catalogVersion") != index.get("catalogVersion") or not data.get("catalogVersion")
            or not isinstance(data.get("selection"), dict) or data["selection"] != item.get("selection")
            or not isinstance(data.get("pairs"), list) or not data["pairs"]
            or len(data["pairs"]) != item.get("pairCount") or data.get("pairCount") != len(data["pairs"])):
        raise ValueError("Wrong game pack")
    return data


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Languages:
    def __init__(self, manifest, cache):
        game = json.loads(Path(manifest).read_bytes())
        self._catalog = game["catalog"]
        if (game["format"] != "wordbricks.phrases.v1" or game["revision"] != "v1"
                or not re.fullmatch("[a-f0-9]{40}", self._catalog)):
            raise ValueError("Invalid WordBricks catalog")
        self.source = game["source"]
        self._edits = {(r["locale"], r["id"], r["original"]): r["value"]
                       for r in game.get("overrides", []) if r["source"] == self.source}
        self._index = {r["value"]: r["id"] for r in game["originals"]}
        self._digests = {r["locale"]: r["sha256"] for r in game["languages"]}
        self._bundled = {r["locale"]: r["bundled"] for r in game["languages"] if "bundled" in r}
        self.locales = (self.source, *self._digests)
        self._names = {r["locale"]: {v["id"]:v["value"] for v in r.get("names", [])} for r in game["languages"]}
        self._selected = None
        self._cache = Path(cache)
        self._active = {}
        self._ticket = 0
        self._lock = threading.Lock()

    def text(self, original, authored=None):
        with self._lock:
            if self._selected is not None and authored is not None:
                return authored
            return self._resolve("", original)

    def get(self, key, original):
        with self._lock:
            return self._resolve(key, original)

    def _resolve(self, key, original):
        for scope in (key, "") if key else ("",):
            edit = self._edits.get((self._selected, scope, original))
            if edit is not None:
                return edit
        if key.startswith("name_"):
            return self._names.get(self._selected, {}).get(original, original)
        return self._active.get(self._index.get(original), original)

    def name(self, original):
        with self._lock:
            return self._edits.get((self._selected, "", original),
                                   self._names.get(self._selected, {}).get(original, original))

    def _download(self, name):
        context = ssl.create_default_context()
        if sys.platform == "darwin" and Path("/etc/ssl/cert.pem").is_file():
            context.load_verify_locations("/etc/ssl/cert.pem")
        client = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=context))
        url = ("https://raw.githubusercontent.com/MOMOH-vet/wordbricks-dictionary/"
               + self._catalog + "/catalog/v1/" + name)
        with client.open(url, timeout=12) as response:
            # This file is a standalone adapter. Reject ambiguous framing even
            # on Python versions which still accept duplicate length headers.
            sizes = response.headers.get_all("Content-Length", [])
            transfer = response.headers.get_all("Transfer-Encoding", [])
            if (transfer and (sizes or [v.lower() for v in transfer] != ["chunked"])
                    or sizes and (len(sizes) != 1 or not sizes[0].isascii()
                                   or not sizes[0].isdecimal() or len(sizes[0]) > 16 or int(sizes[0]) > _LIMIT)):
                raise ValueError("Invalid HTTP framing")
            raw = response.read(_LIMIT + 1)
            if len(raw) > _LIMIT or sizes and len(raw) != int(sizes[0]):
                raise ValueError("Invalid pack length")
            return raw

    def select(self, locale, fetch=None):
        """Blocking. Run on a worker if the UI event loop must keep drawing."""
        with self._lock:
            self._ticket += 1
            ticket = self._ticket
            self._active = {}
            self._selected = None
        if locale == self.source:
            return True
        digest = self._digests.get(locale)
        if not digest or not re.fullmatch("[a-z]{2,3}(?:-[A-Z][a-z]{3})?", locale) or not re.fullmatch("[a-f0-9]{64}", digest):
            return False
        target = self._cache / (digest + ".json")

        def valid(data):
            return len(data) <= _LIMIT and hashlib.sha256(data).hexdigest() == digest

        if locale in self._bundled:
            text = self._bundled[locale]
            if not isinstance(text, str) or len(text) > _LIMIT:
                return False
            raw = text.encode("utf-8")
            if not valid(raw):
                return False
        else:
            try:
                with target.open("rb") as file:
                    raw = file.read(_LIMIT + 1)
            except OSError:
                raw = b""
        if not valid(raw):
            try:
                raw = (fetch or self._download)(locale + ".json")
            except OSError:
                return False
            if not valid(raw):
                return False
            try:
                self._cache.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(dir=self._cache, delete=False) as f:
                    tmp = Path(f.name)
                    f.write(raw)
                try:
                    tmp.replace(target)
                finally:
                    tmp.unlink(missing_ok=True)
            except OSError:
                pass
        pack = json.loads(raw)
        if pack["revision"] != "v1" or pack["locale"] != locale:
            return False
        with self._lock:
            if ticket != self._ticket:
                return False
            self._selected = locale
            self._active = {item["id"]: item["value"] for item in pack["items"]}
            return True
