#!/usr/bin/env python3
"""Append the missing tail sections of a backfilled extract_wisdom to vault notes.

Backfill companion to `backfill_wisdom.py`. Old notes ended at REFERENCES
because extract_wisdom looped and never reached its closing sections. This reads
the fresh wisdom text and appends ONLY the sections the vault note is missing,
in canonical order, at the end of the file -- existing text, tags and mermaid
diagrams are left untouched.

Refuses to append when the missing sections are not a clean suffix (that would
mean the note's structure differs for a reason worth reading by hand).

Usage:
    python merge_wisdom_backfill.py --vault ~/apps/obsidian/notebook \
        --backfill-dir output/wisdom_backfill --dry-run
    python merge_wisdom_backfill.py --vault ... --backfill-dir ... --apply
"""

import argparse
import json
import os
import re
import sys
import unicodedata

ORDER = [
    "SUMMARY", "IDEAS", "INSIGHTS", "QUOTES", "HABITS", "FACTS", "REFERENCES",
    "ONE-SENTENCE TAKEAWAY", "RECOMMENDATIONS",
]
H1 = re.compile(r"(?m)^#\s+(.+?)\s*$")


def nfc(text):
    """Filenames from the generator and from Finder can differ in unicode
    normalization (composed vs combining accents), so titles are compared NFC."""
    return unicodedata.normalize("NFC", text)


def sections(text):
    """Split text into [(heading, body)] on H1 lines, in file order."""
    matches = list(H1.finditer(text))
    out = []
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        out.append((m.group(1).strip(), text[m.end():end]))
    return out


def canon(heading):
    h = heading.upper().rstrip(":").strip()
    for name in ORDER:
        if h == name or h.startswith(name):
            return name
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vault", required=True)
    ap.add_argument("--backfill-dir", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--out", default="/tmp/merge-wisdom-result.json")
    args = ap.parse_args()

    vault = os.path.expanduser(args.vault)
    by_name = {}
    for root, dirs, files in os.walk(vault):
        dirs[:] = [d for d in dirs if d not in (".git", ".obsidian")]
        for f in files:
            if f.endswith(".md"):
                by_name.setdefault(nfc(f[:-3]), os.path.join(root, f))

    report = []
    for fname in sorted(os.listdir(args.backfill_dir)):
        if not fname.endswith(".md"):
            continue
        title = fname[:-3]
        vpath = by_name.get(nfc(title))
        entry = {"title": title, "vault": vpath, "appended": [], "status": None}
        if not vpath:
            entry["status"] = "not_in_vault"
            report.append(entry)
            continue

        wisdom = open(os.path.join(args.backfill_dir, fname), encoding="utf-8").read()
        vtext = open(vpath, encoding="utf-8").read()

        wsecs = {canon(h): b for h, b in sections(wisdom) if canon(h)}
        vheads = [canon(h) for h, _ in sections(vtext)]
        vset = {h for h in vheads if h}

        missing = [name for name in ORDER if name in wsecs and name not in vset]
        if not missing:
            entry["status"] = "already_complete"
            report.append(entry)
            continue

        # Missing sections must be a clean suffix of the canonical order: the
        # note is truncated at the end, not structurally different.
        first = ORDER.index(missing[0])
        if missing != ORDER[first:first + len(missing)]:
            entry["status"] = "not_a_suffix"
            entry["missing"] = missing
            report.append(entry)
            continue

        # The vault note's own last canonical section must be the one right
        # before the first missing one -- counting only sections this note
        # actually has (a note lacking ONE-SENTENCE TAKEAWAY in both copies
        # still gets RECOMMENDATIONS appended straight after REFERENCES).
        present = [h for h in vheads if h]
        universe = [name for name in ORDER if name in wsecs or name in vset]
        if present and universe.index(present[-1]) + 1 != universe.index(missing[0]):
            entry["status"] = "gap_before_tail"
            entry["last_present"] = present[-1]
            report.append(entry)
            continue

        addition = "".join(
            f"\n# {name}\n{wsecs[name].strip()}\n\n" for name in missing
        )
        entry["appended"] = missing
        if args.apply:
            new = vtext.rstrip("\n") + "\n" + addition
            with open(vpath, "w", encoding="utf-8") as f:
                f.write(new)
            entry["status"] = "appended"
        else:
            entry["status"] = "would_append"
        report.append(entry)

    counts = {}
    for r in report:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    json.dump({"counts": counts, "notes": report}, open(args.out, "w"), indent=1)
    print(json.dumps({"counts": counts, "out": args.out}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
