# Local snapshot rehearsal

For maintainers working on an authorized, frozen export in a private folder outside Git and cloud sync. This tool checks transfer integrity. It does not authorize publication, check licenses, evaluate translations, modify an existing catalog or run in a game. Never upload private snapshots, logs or databases to Issues.

Use UTF-8 JSONL with LF including a final LF. Each line is a JSON object with exactly four keys.

* `id` is the canonical concept ID, unique across the file.
* `kind` is `base`, `form` or `dependency` (a base from an earlier volume).
* `payload` is the complete original record object. Preserve provenance, licenses, versions, source fingerprints, analyses, notes and review history. Keep the original source and verify the adapter output against it separately.
* `parent` is null except on forms. Forms require `{"id":"base-id","sha256":"..."}`. Compute the digest over the exact UTF-8 bytes of the referenced base or dependency line, excluding LF. Validate the original parent relation independently before wrapping it.

Compute and record the expected SHA-256 of the whole export at the source. On a private copy run `python staging.py snapshot.jsonl EXPECTED_SHA256`. The tool creates a new temporary SQLite database beside the input, checks parent links, replays the import, reopens it and compares the byte digest of the ordered export. Limits are 128 MiB total and 1 MiB per line. The temporary database is removed on normal exit. Treat any interrupted copies as private. There is no network or live database option. An envelope round trip cannot detect fields omitted by an upstream exporter.
