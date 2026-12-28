"""Render one checked Localizer pack as a self-contained review page."""
import argparse
import base64
from html import escape
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from local_catalog import UI_NAMES as NAMES, encode, sha, staged_result
from localizer import EDITS, read_labels
from shared_library import Library, bundled, check
from tools.local_demo import digest


def reader():
    """Embed only the Connect label reader and its parameter grammar, never the catalog."""
    path = ROOT / "connect" / "web"
    text = (path / "text.mjs").read_text(encoding="utf8")
    expressions = (path / "expressions.mjs").read_text(encoding="utf8")
    grammar, = (line for line in expressions.splitlines() if line.startswith("export const parameterSource = "))
    start = text.index("function immutable(")
    immutable = text[start:text.index("immutable(languageRegistry);", start)]
    start = text.index("function formatting(")
    labels = text[start:text.index("export function editText(", start)]
    script = "\n".join((grammar, "const parameterPattern=new RegExp(parameterSource,'gu');", immutable, labels))
    check("export async function openLabels(" in script, "Missing Connect label reader")
    return script


def generate(pack, expected, *, name, total=None, library=None):
    data = encode(pack)
    check(sha(data) == expected, "Unexpected project pack")
    check(name and name.isprintable() and len(name) <= 120, "Choose a short project title")
    count = len(pack["entries"])
    check(total is None or count <= total <= 1000000, "Invalid project size")
    library = library or bundled()
    context = {}
    for row in pack["entries"]:
        try:
            meaning = library.entry(row["id"])
        except ValueError:
            continue  # A different private library can still be reviewed.
        if meaning["terms"].get(pack["source"]) == row["original"]:
            context[row["id"]] = meaning["context"]
    metadata = dict(name=name, total=total or count, sha256=expected, edits=EDITS,
                    source=NAMES.get(pack["source"],pack["source"]), context=context)
    web = ROOT / "web"
    icon = base64.b64encode((ROOT/"brand/sdk.png").read_bytes()).decode()
    style = (web/"review.css").read_text(encoding="utf8")
    body = (web/"review.html").read_text(encoding="utf8").replace("@ICON@",icon)
    script = "\n".join((reader(),
        "const pack64='" + base64.b64encode(data).decode() + "';",
        "const info64='" + base64.b64encode(encode(metadata)).decode() + "';",
        (web/"review.js").read_text(encoding="utf8")))
    for token in ("import ", "fetch(", "XMLHttpRequest", "http://", "https://", "</script", "localStorage"):
        check(token not in script, "Unexpected dependency in review page")
    rules = (f"default-src 'none'; connect-src 'none'; script-src {digest(script)}; style-src {digest(style)}; "
             "img-src data:; base-uri 'none'; form-action 'none'; object-src 'none'")
    return (f'<!doctype html><html lang="ru"><head><meta charset="utf-8">'
            f'<meta http-equiv="Content-Security-Policy" content="{rules}">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<link rel="icon" href="data:image/png;base64,{icon}">'
            f'<title>{escape(name)} · Локализатор</title><style>{style}</style></head>'
            f'<body>{body}<script type="module">{script}</script></body></html>').encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels", type=Path)
    parser.add_argument("--sha256", required=True, help="Expected label digest from the project build")
    parser.add_argument("--library", type=Path, help="Optional source of meaning descriptions")
    parser.add_argument("--name", default="WordBricks")
    parser.add_argument("--total", type=int, help="Total source keys for a subset preview")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    try:
        check(args.out.suffix == ".html", "Choose a new HTML file")
        pack = read_labels(args.labels, args.sha256)
        page = generate(pack, args.sha256, name=args.name, total=args.total,
                        library=Library.load(args.library) if args.library else None)
        with staged_result(args.out, page) as tmp:
            args.out.hardlink_to(tmp)
    except (ValueError, OSError, TypeError, KeyError, RecursionError) as exc:
        parser.error(str(exc) if type(exc) is ValueError else "Check pack, library and output paths")
    print(json.dumps({"sha256":sha(page),"keys":len(pack["entries"])}))


if __name__ == "__main__":
    main()
