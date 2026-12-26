"""Reproduce the SDK's pinned binary assets in a consumer build without a desktop SDK."""
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import ssl
import tarfile
import tempfile
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load(file, cache, offline):
    digest, size, url = file["expectedSha256Hash"], file["size"], file["name"]
    if not re.fullmatch("[0-9a-f]{64}", digest) or not 0 < size <= 64 * 1024 * 1024:
        raise ValueError("Invalid WordBricks asset descriptor")
    path = cache / digest
    if path.is_file() and not path.is_symlink() and path.stat().st_size == size:
        data = path.read_bytes()
        if sha(data) == digest:
            return data
    if offline:
        raise ValueError("Missing verified WordBricks asset in offline build: " + digest)
    if not url.startswith(("https://storage.googleapis.com/download/storage/v1/b/moz-fx-translations-data--303e-prod-translations-data/o/models%2F",
                           "https://registry.npmjs.org/@browsermt/bergamot-translator/-/")):
        raise ValueError("Unexpected origin")
    context = ssl.create_default_context()
    if Path("/etc/ssl/cert.pem").is_file():
        context.load_verify_locations("/etc/ssl/cert.pem")
    opener = urllib.request.build_opener(NoRedirect(), urllib.request.HTTPSHandler(context=context))
    with opener.open(url, timeout=90) as response:
        data = response.read(size + 65537)
    if len(data) > size + 65536:
        raise ValueError("Oversized asset")
    if url.endswith(".gz?alt=media") and data.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as gz:
            data = gz.read(size + 1)
    if len(data) != size or sha(data) != digest:
        raise ValueError("Invalid WordBricks asset")
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=cache) as d:
        new = Path(d) / "asset"
        new.write_bytes(data)
        new.replace(path)
    return data


def build(plan, out, cache, offline):
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as d:
        stage = Path(d) / "wordbricks"
        stage.mkdir()
        # Extract one fixed WASM member. Never execute package-manager scripts.
        runtime = load(plan["runtime"], cache, offline)
        with tarfile.open(fileobj=io.BytesIO(runtime), mode="r:gz") as tar:
            wasm = tar.extractfile("package/worker/bergamot-translator-worker.wasm").read(8 * 1024 * 1024)
        if sha(wasm) != plan["wasm"]:
            raise ValueError("Unexpected WASM")
        (stage / "translator.wasm").write_bytes(wasm)
        for files in plan["models"].values():
            for row in files.values():
                data = load(row, cache, offline)
                (stage / row["expectedSha256Hash"]).write_bytes(data)
        previous = out / "wordbricks"
        if previous.exists():
            previous.rename(Path(d) / "previous")
        try:
            stage.rename(previous)
        except BaseException:
            if (Path(d) / "previous").exists():
                (Path(d) / "previous").rename(previous)
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--offline", action="store_true")
    options = parser.parse_args()
    manifest = json.loads(Path(__file__).with_name("models.json").read_bytes())
    home = Path(os.environ["LOCALAPPDATA"]) / "WordBricks" if os.name == "nt" else Path.home() / ".wordbricks"
    build(manifest, options.output, home / "translation-cache", options.offline)
