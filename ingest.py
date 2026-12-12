#!/usr/bin/env python3
"""Build corpus.jsonl from the plain-text guideline files in guidelines/.

Each guideline file starts with header lines (KEY: value) that carry the
source metadata, followed by guideline statements separated by blank lines.
Every statement becomes one corpus chunk with its source citation attached,
so every verdict the checker produces can point back to a real document.
"""
import json
import sys
from pathlib import Path

HEADER_KEYS = ("SOURCE_NAME", "SOURCE_CITATION", "SOURCE_URL", "RETRIEVED", "LANG")


def parse_guideline_file(path: Path):
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    meta, body_lines = {}, []
    in_header = True
    for line in lines:
        if in_header and any(line.startswith(k + ":") for k in HEADER_KEYS):
            key, _, value = line.partition(":")
            meta[key.strip()] = value.strip()
        else:
            in_header = False
            body_lines.append(line)
    chunks = [c.strip() for c in "\n".join(body_lines).split("\n\n") if c.strip()]
    return meta, chunks


def main():
    root = Path(__file__).resolve().parent
    gdir = root / "guidelines"
    out = root / "corpus.jsonl"
    records = []
    for path in sorted(gdir.glob("*.txt")):
        meta, chunks = parse_guideline_file(path)
        slug = path.stem.upper().replace("_", "-")
        for i, chunk in enumerate(chunks, 1):
            records.append({
                "id": f"{slug}-{i:02d}",
                "text": " ".join(chunk.split()),
                "source": meta.get("SOURCE_NAME", path.name),
                "citation": meta.get("SOURCE_CITATION", ""),
                "url": meta.get("SOURCE_URL", ""),
                "lang": meta.get("LANG", "en").lower(),
            })
    with out.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"Wrote {len(records)} chunks from {len(list(gdir.glob('*.txt')))} guideline files to {out.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
