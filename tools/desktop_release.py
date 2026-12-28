"""Sign the runtime-independent interface from a tracked, prefixed release ZIP."""
from pathlib import Path
import base64
import io
import subprocess
import sys
import tempfile
import time
from zipfile import ZipFile, ZipInfo, ZIP_BZIP2, ZIP_DEFLATED

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import desktop_update as update
from diagnostics import SDK
from local_catalog import catalog_files

SIGNER = Path.home()/"Library/Application Support/WordBricks Release/sign-v1"
# Leave room for new columns on installed 4 MiB bootstraps. The wire ceiling
# is independent of this stricter release budget.
BUDGET = 3 * 1024 * 1024
LOCALIZER_FILES = (
    "tools/preview_library.py", "tools/local_demo.py", "tools/connect_snapshot.py", "web/review.js", "web/review.html", "web/review.css",
    "examples/language-zh-Hans.json", "examples/reader.bindings.json", "examples/reader_ru.json",
    "python/wordbricks_game.py", "connect/web/text.mjs", "connect/web/expressions.mjs", "brand/sdk.png",
    "connect_install.py", "connect/web/catalog.mjs", "connect/flutter/lib/flutter_locale.dart",
    "connect/android/src/main/java/uz/vetka/wordbricks/connect/LanguageRules.kt",
)


def package_size(archive, timestamp):
    signature = base64.b64encode(bytes((update.PUBLIC.bit_length() + 7) // 8))
    return len(archive) + len(f"{SDK} {timestamp} ".encode()) + len(signature) + 1


def archive_bytes(source, *, timestamp=None):
    if source.stem != "WordBricks-"+SDK:
        raise ValueError("Expected source archive for current SDK")
    buf = io.BytesIO()
    with ZipFile(source) as src, ZipFile(buf,"w") as dst:
        for key in src.namelist():
            name = key.removeprefix(source.stem+"/")
            if not name or key == name or key.endswith("/"):
                continue
            if name.startswith("brand/reader/") and name.endswith("-hd.png"):
                # The full installers carry the optional high-density set.
                continue
            if (name in LOCALIZER_FILES or "/" not in name and name.endswith(".py")
                    or name in ("CONNECT.md","LICENSE","SECURITY.md","connect/README.md","connect/context.json","connect/expressions.json","connect/games.json")
                    or name.startswith(("brand/","catalog/","web/wordbricks.mjs","dart/","python/","unity/","connect/web/","connect/unity/","connect/flutter/","connect/android/"))):
                # The private, signed .wbu is read only by Python's zipfile.
                # BZIP2 is present in the pinned Windows runtime too. Leave
                # the user-facing ZIP files in ordinary Deflate format.
                data = src.read(key)
                table = name.endswith((".json", "/expressions.mjs", "/expressions.dart", "/Expressions.cs"))
                method = ZIP_BZIP2 if table and len(data) > 65536 else ZIP_DEFLATED
                dst.writestr(ZipInfo(name),data,compress_type=method)
    archive = buf.getvalue()
    size = package_size(archive, int(time.time()) if timestamp is None else timestamp)
    if size > update.MAX:
        raise ValueError("Desktop update exceeds installed clients' size limit")
    if size > BUDGET:
        raise ValueError(f"Signed desktop update would use {size} bytes, budget is {BUDGET}")
    with tempfile.TemporaryDirectory() as tmp:
        update.unpack(SDK, archive, Path(tmp))
        # Check the new runtime here without changing the historical bootstrap
        # requirements for old signed versions and rollback.
        for name in (*catalog_files(), "catalog/core-game.json", "core_library.py",
                     "core_assets.py", "game_project.py", "project.py", "local_catalog.py", "wordbricks.py",
                     "shared_library.py", "library_store.py", "localizer.py", "translation_queue.py",
                     *("brand/reader/"+layer+".png" for layer in ("scene","ja","ru","en","de","fr","kk","uz")),
                     *LOCALIZER_FILES):
            if not (Path(tmp) / name).is_file():
                raise ValueError("Incomplete Core runtime: " + name)
    return archive


def build(source):
    timestamp = int(time.time())
    archive = archive_bytes(source, timestamp=timestamp)
    message = update.payload(SDK,timestamp,archive)
    signature = subprocess.check_output([SIGNER,"sign"], input=message).strip()
    update.verify(message,base64.b64decode(signature,validate=True))
    data = f"{SDK} {timestamp} ".encode()+signature+b"\n"+archive
    if len(data) != package_size(archive, timestamp) or update.package(data,fresh=True)!=(SDK,archive):
        raise ValueError("Desktop package failed readback")
    output=source.with_name(update.NAME)
    with output.open("xb") as f:
        f.write(data)
    print(output.name, SDK, len(data), "bytes, bootstrap headroom:", update.MAX-len(data))


if __name__ == "__main__":
    build(Path(sys.argv[1]))
