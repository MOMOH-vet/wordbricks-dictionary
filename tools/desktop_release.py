"""Sign the runtime-independent interface from a tracked, prefixed release ZIP."""
from pathlib import Path
import base64
import io
import subprocess
import sys
import tempfile
import time
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import desktop_update as update
from diagnostics import SDK

SIGNER = Path.home()/"Library/Application Support/WordBricks Release/sign-v1"


def archive_bytes(source):
    if source.stem != "WordBricks-"+SDK:
        raise ValueError("Expected source archive for current SDK")
    buf = io.BytesIO()
    with ZipFile(source) as src, ZipFile(buf,"w") as dst:
        for key in src.namelist():
            name = key.removeprefix(source.stem+"/")
            if not name or key == name or key.endswith("/"):
                continue
            if ("/" not in name and name.endswith(".py") or name in ("CONNECT.md","LICENSE","SECURITY.md","connect/README.md","connect/context.json","connect/expressions.json","connect/games.json")
                    or name.startswith(("brand/","catalog/","web/wordbricks.mjs","dart/","python/","unity/","connect/web/","connect/unity/","connect/flutter/"))):
                dst.writestr(ZipInfo(name),src.read(key),compress_type=ZIP_DEFLATED)
    archive = buf.getvalue()
    with tempfile.TemporaryDirectory() as tmp:
        update.unpack(SDK, archive, Path(tmp))
    return archive


def build(source):
    archive = archive_bytes(source)
    timestamp = int(time.time())
    message = update.payload(SDK,timestamp,archive)
    signature = subprocess.check_output([SIGNER,"sign"], input=message).strip()
    update.verify(message,base64.b64decode(signature,validate=True))
    data = f"{SDK} {timestamp} ".encode()+signature+b"\n"+archive
    if update.package(data,fresh=True)!=(SDK,archive):
        raise ValueError("Desktop package failed readback")
    output=source.with_name(update.NAME)
    with output.open("xb") as f:
        f.write(data)
    print(output.name,SDK,len(data))


if __name__ == "__main__":
    build(Path(sys.argv[1]))
