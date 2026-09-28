#!/usr/bin/env python3
"""Promote fabric's bold pseudo-headings to real markdown headings.

The youtube_summary pattern sometimes titles its sections with `**Bold**`
instead of `# Heading`. The content is fine, but the note then has no H1
(so run_fabric_with_retry burns 3 attempts and keeps raw output), its
`[[#Section]]` TOC links are dead, and -- the expensive one -- augment
anchors cannot bind, so every diagram falls back to end-of-note.

Conservative on purpose: a line is promoted only when it is ENTIRELY bold
and the next non-empty line is a list item. That is the shape fabric emits
for a section title; a bold lead-in inside a QUOTES block is not followed by
a bullet and is left alone.

    python3 promote_bold_headings.py note.md [more.md ...]      # rewrite
    python3 promote_bold_headings.py --dry-run note.md          # report only
"""
import re
import sys

BOLD_ONLY = re.compile(r"^\*\*(.+?)\*\*[ \t]*$")
LIST_ITEM = re.compile(r"^[ \t]*(?:[-*+]|\d+\.)\s")
FENCE = re.compile(r"^[ \t]*(?:```|~~~)")


def promote(text, level="#"):
    """Return (new_text, count) with bold section titles turned into headings."""
    lines = text.split("\n")
    out = list(lines)
    fenced = False
    n = 0
    for i, line in enumerate(lines):
        if FENCE.match(line):
            fenced = not fenced
            continue
        if fenced:
            continue
        m = BOLD_ONLY.match(line)
        if not m:
            continue
        # Look ahead to the next non-empty line; only a list means "section title".
        for nxt in lines[i + 1:]:
            if not nxt.strip():
                continue
            if LIST_ITEM.match(nxt):
                out[i] = f"{level} {m.group(1).strip()}"
                n += 1
            break
    return "\n".join(out), n


def _self_check():
    src = (
        "# ONE SENTENCE SUMMARY:\ntext\n\n"
        "**Hardware Context** \n- a bullet\n- another\n\n"
        "**Not a heading** and trailing words\n- bullet\n\n"
        "**Bold lead-in**\n\nJust a paragraph, no list.\n\n"
        "```\n**fenced bold**\n- looks like a list\n```\n"
    )
    out, n = promote(src)
    assert n == 1, n
    assert "# Hardware Context" in out
    assert "**Not a heading** and trailing words" in out   # not wholly bold
    assert "**Bold lead-in**" in out                        # no list follows
    assert "**fenced bold**" in out                         # inside a fence
    assert promote(out)[1] == 0                             # idempotent
    print("ok")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--dry-run"]
    dry = "--dry-run" in sys.argv
    if not args:
        _self_check()
        raise SystemExit
    total = 0
    for path in args:
        text = open(path).read()
        new, n = promote(text)
        total += n
        if n and not dry:
            open(path, "w").write(new)
        print(f"{'would promote' if dry else 'promoted'} {n:3d}  {path}")
    print(f"total: {total}")
