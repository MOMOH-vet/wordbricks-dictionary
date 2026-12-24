"""Compare fixed UI labels to a supplied reference. No model or project writes."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import project
from wordbricks import encode, validate_message


def benchmark(data, measure=None):
    """Count only exact reference matches. Group keys by language and keep punctuation."""
    result = Counter(dict(compared=0, exact=0, different=0, identical=0, unsupported=0))
    for src, labels in data.items():
        targets = [l for l in data if l != src]
        config = project.manifest(src, targets, words=False)
        for dst in targets:
            resolve = project.lookup(config, dst, for_export=True)
            all_rows, pending = {}, {}
            for key in sorted(labels.keys() & data[dst].keys()):
                text, expected = labels[key], data[dst][key]
                if text == expected:
                    result["identical"] += 1
                    continue
                try:
                    validate_message(text, expected)
                except ValueError:
                    result["unsupported"] += 1
                    continue
                all_rows[key] = text
                actual, kind = resolve(key, text)
                if kind != "original" and actual == expected:
                    result["exact"] += 1
                else:
                    pending[key] = text
                    if kind != "original":
                        result["different"] += 1
            result["compared"] += len(all_rows)
            if measure:
                for name, rows in [("inputTokens", all_rows), ("remainingTokens", pending)]:
                    if rows:
                        result[name] += measure(encode(rows).decode("utf-8"))
    report = {"fixtureSha256": hashlib.sha256(encode(data)).hexdigest(),
              "directions": len(data)*(len(data)-1), **result}
    report["noMatch"] = result["compared"]-result["exact"]-result["different"]
    if measure:
        # This is an upper bound for the given exact-match policy on serialized
        # input alone. Prompts, review, cache pricing and output are not measured.
        total = result["inputTokens"]
        saved = total-result["remainingTokens"]
        report.update(inputTokens=total, remainingTokens=result["remainingTokens"],
                      excludedInputTokens=saved,
                      excludedInputPercent=round(100*saved/total, 2) if total else None)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--input", type=Path, help="Directory of ui.<code>.json tables (languageId, entries: key/value)")
    source.add_argument("--desktop", type=Path, help="Fixed reference in catalog/desktop.json format")
    parser.add_argument("--tokens", action="store_true", help="Optional tiktoken o200k_base, downloads tokenizer on first use")
    args = parser.parse_args()
    if args.input:
        data = {}
        for path in sorted(args.input.glob("ui.*.json")):
            doc = json.loads(path.read_bytes())
            code = doc["languageId"]
            if code not in project.NAMES or code in data:
                raise ValueError("Unknown or repeated language")
            data[code] = {r["key"]: r["value"] for r in doc["entries"]}
            if len(data[code]) != len(doc["entries"]):
                raise ValueError("Duplicate key")
    else:
        desk = json.loads((args.desktop or ROOT/"catalog/desktop.json").read_bytes(), object_pairs_hook=project.unique_keys)
        data = {code: {k:v[code] for k,v in desk.items()} for code in project.NAMES}
    if len(data) < 2 or any(labels.keys()!=next(iter(data.values())).keys() for labels in data.values()):
        raise ValueError("Expected matching source and reference keys")
    measure = None
    if args.tokens:
        import tiktoken
        enc = tiktoken.get_encoding("o200k_base")
        measure = lambda s: len(enc.encode_ordinary(s))
    report = benchmark(data, measure)
    if args.tokens:
        report["encoding"] = enc.name
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
