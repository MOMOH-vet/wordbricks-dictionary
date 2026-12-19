"""Build offline/Windows artifacts in CI. On the publisher host, verify lineage then sign."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import desktop_update
import install
import publisher
from diagnostics import REPO, SDK
from tools import desktop_release, local_demo, privacy, volunteer, windows_portable

WINDOWS = "WordBricks-Windows-x64.zip"
SOURCE = f"WordBricks-{SDK}.zip"
LOCAL = f"WordBricks-Local-{SDK}.zip"
DEMO = "WordBricks-Local.html"
HELP = "WordBricks-Volunteer.html"


def unsigned():
    return {SOURCE, WINDOWS, LOCAL, DEMO, HELP}


def require_files(root, expected):
    if root.is_symlink() or set(p.name for p in root.iterdir()) != expected:
        raise ValueError("Unexpected, mixed or missing release assets")
    for name in expected:
        install.plain(root/name)
        if not (root/name).is_file():
            raise ValueError("Expected regular release files only")


def checksums(root, names):
    return "".join(publisher.digest(root/name)+"  "+name+"\n" for name in sorted(names)).encode("ascii")


def attest(path, commit):
    subprocess.run(["gh","attestation","verify",str(path),"--repo",REPO,
                    "--signer-workflow",REPO+"/.github/workflows/windows-setup.yml",
                    "--source-digest",commit,"--source-ref","refs/heads/main",
                    "--deny-self-hosted-runners"], check=True)


def source_zip(path, commit):
    subprocess.run(["git","archive","--format=zip","--prefix="+path.stem+"/",
                    "-o",str(path.absolute()),commit], cwd=ROOT,check=True)


def build(root, commit, runtime):
    root.mkdir(parents=True,exist_ok=True)
    require_files(root,set())
    source_zip(root/SOURCE,commit)
    archive = windows_portable.build(root/SOURCE,runtime)
    archive.rename(root/WINDOWS)
    local_demo.build(root)
    (root/HELP).write_bytes(volunteer.generate())
    require_files(root,unsigned())
    # Exercise the same size/path restrictions used by installed 0.22 clients.
    desktop_release.archive_bytes(root/SOURCE)
    privacy.check_release(root)
    print(checksums(root,unsigned()).decode("ascii"),end="")


def equal_entries(first, second):
    # Git/zlib versions can change compression, not interpreted file contents.
    with ZipFile(first) as left, ZipFile(second) as right:
        if (left.comment!=right.comment or left.namelist()!=right.namelist() or
                len(set(left.namelist()))!=len(left.namelist())):
            raise ValueError("Archive entries differ from the committed tree")
        for a,b in zip(left.infolist(),right.infolist()):
            if (a.file_size!=b.file_size or a.external_attr!=b.external_attr or
                    a.orig_filename!=b.orig_filename or left.read(a)!=right.read(b)):
                raise ValueError("Unexpected archive entry: "+a.filename)


def check_contents(root,commit):
    archive = root/SOURCE
    with ZipFile(archive) as z:
        if z.comment != commit.encode("ascii"):
            raise ValueError("Archive is not tied to the expected Git commit")
    with ZipFile(root/WINDOWS) as z:
        prefix = archive.stem+"-Windows-x64/"
        info = json.loads(z.read(prefix+install.INDEX))
        files = {name.removeprefix(prefix):hashlib.sha256(z.read(name)).hexdigest()
                 for name in z.namelist() if name!=prefix+install.INDEX}
        if (info["files"]!=files or info["sdk"]!=SDK or len(files)+1!=len(z.namelist()) or
                info["runtime"]!=dict(version=windows_portable.PYTHON,source=windows_portable.DIGEST,
                                      sha256=install.runtime_digest(files))):
            raise ValueError("Windows runtime or package inventory changed")
    if (root/desktop_update.NAME).exists():
        data=publisher.bounded(root/desktop_update.NAME,desktop_update.MAX)
        if desktop_update.package(data)!=(SDK,desktop_release.archive_bytes(archive)):
            raise ValueError("Different desktop application")
    return info["runtime"]["sha256"]


def verify(root,commit):
    names = unsigned() | {desktop_update.NAME}
    require_files(root,names | {publisher.CHECKSUMS,publisher.STATEMENT,publisher.SIGNATURE})
    evidence = publisher.identity(root,SDK)
    if evidence["commit"]!=commit:
        raise ValueError("Different release commit")
    sums = publisher.bounded(root/publisher.CHECKSUMS,4096)
    if (hashlib.sha256(sums).hexdigest()!=evidence["checksums"] or sums!=checksums(root,names)
            or publisher.digest(root/WINDOWS)!=evidence["windows"] or publisher.digest(root/SOURCE)!=evidence["source"]):
        raise ValueError("Unexpected release files")
    if evidence["python"]!=windows_portable.PYTHON or evidence["runtime"]!=check_contents(root,commit):
        raise ValueError("Unexpected runtime version or files")
    print("Verified",SDK,commit,evidence["runtime"])


def compare(root,commit,runtime):
    """Compare a CI candidate with a local rebuild, without issuing any signatures."""
    require_files(root,unsigned())
    before=checksums(root,unsigned())
    with TemporaryDirectory() as tmp:
        local=Path(tmp)
        build(local,commit,runtime)
        for name in unsigned():
            if name.endswith(".zip"):
                equal_entries(local/name,root/name)
            elif (root/name).read_bytes()!=(local/name).read_bytes():
                raise ValueError("Different self-contained page")
    if checksums(root,unsigned())!=before:
        raise ValueError("Inputs changed during verification")
    return check_contents(root,commit)


def sign(root,commit,runtime):
    require_files(root,unsigned())
    before=checksums(root,unsigned())
    for name in sorted(unsigned()):
        attest(root/name,commit)
    runtime_hash=compare(root,commit,runtime)
    if checksums(root,unsigned())!=before:
        raise ValueError("Inputs changed after attestation")
    privacy.check_release(root)
    desktop_release.build(root/SOURCE)
    sums=checksums(root,unsigned() | {desktop_update.NAME})
    statement=publisher.statement(SDK,commit,windows_portable.PYTHON,runtime_hash,
                                  publisher.digest(root/SOURCE),publisher.digest(root/WINDOWS),
                                  hashlib.sha256(sums).hexdigest())
    sig=base64.b64decode(subprocess.check_output([desktop_release.SIGNER,"sign"],input=statement).strip(),validate=True)
    desktop_update.verify(statement,sig)
    for name,blob in [(publisher.CHECKSUMS,sums),(publisher.STATEMENT,statement),(publisher.SIGNATURE,sig)]:
        with (root/name).open("xb") as out:
            out.write(blob)
    verify(root,commit)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation",choices=["build","compare","sign","verify"])
    parser.add_argument("directory",type=Path)
    parser.add_argument("--runtime",type=Path,help="Already downloaded CPython ZIP, checked against its pinned SHA-256")
    args=parser.parse_args()
    root=args.directory.resolve()
    commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()
    if subprocess.check_output(["git","status","--porcelain","--untracked-files=no"],cwd=ROOT):
        raise ValueError("Commit tracked changes before building a release")
    if args.operation != "verify":
        privacy.check_tree(staged=False)
    if args.operation=="verify":
        return verify(root,commit)
    runtime=args.runtime.read_bytes() if args.runtime else windows_portable.download()
    if args.operation=="build":
        build(root,commit,runtime)
    elif args.operation=="compare":
        print("Matched unsigned candidate",SDK,commit,compare(root,commit,runtime))
    else:
        sign(root,commit,runtime)


if __name__=="__main__":
    main()
