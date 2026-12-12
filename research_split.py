#!/usr/bin/env python3
"""Split a big vault Research note into one file per top-level (##) section.

    research_split.py <vault>/Research/<slug>.md [--dry-run]

Layout after the split (progressive disclosure):

    Research/<slug>.md                      hub: original frontmatter + header + TOC
    Research/<slug>/NN <Label> - <Title>.md one file per `## ` section, in order

* The hub keeps its path, so inbound [[<slug>]] links and the skills that read
  Research/<slug>.md keep working. Its frontmatter gains `layout: split` and
  `sections_dir: <slug>` so tools can tell it apart from a monolithic note.
* Every intra-note link [[#Heading(|alias)]] whose heading now lives in another
  file becomes [[<file>#Heading|alias-or-Heading]] (an `## ` target links the
  file itself). Links to a heading in the same file stay [[#Heading]].
* Anchored inbound links elsewhere in the vault, [[<slug>#Heading(|alias)]],
  are retargeted the same way.
* Headings and links inside fenced code blocks and inline code are ignored.

After writing, the script rebuilds the original note from the hub and the
section files (reversing the link rewrites) and compares it with the original;
it also checks that every rewritten link resolves and that the mermaid block
count is unchanged. Any mismatch exits 1 (the files stay written for
inspection; `git checkout` / `git clean` in the vault undoes them).
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
HEADING_RE = re.compile(r"^(#{1,6}) +(.+?)\s*#*\s*$")
# [[#Heading]] / [[#Heading|alias]] / ![[#Heading]]; block refs (#^id) excluded
INTRA_LINK_RE = re.compile(r"\[\[#(?!\^)([^\]|\\]+?)(?:\\?\|([^\]]*))?\]\]")
INLINE_CODE_RE = re.compile(r"(`+)(.+?)\1")
FORBIDDEN_FILENAME_CHARS = re.compile(r'[*"\\/<>:|?#^\[\]]')


@dataclass
class Section:
    number: int
    heading: str  # text of the `## ` line, without the hashes
    lines: list[str]  # from the `## ` line up to (not incl.) the next one
    filename: str = ""  # basename without .md
    headings: set[str] = field(default_factory=set)


def fence_mask(lines: list[str]) -> list[bool]:
    """True for lines inside (or delimiting) a fenced code block."""
    mask, open_fence = [], None
    for line in lines:
        m = FENCE_RE.match(line)
        if open_fence is None:
            if m:
                open_fence = m.group(1)
                mask.append(True)
                continue
            mask.append(False)
        else:
            mask.append(True)
            if m and m.group(1)[0] == open_fence[0] and len(m.group(1)) >= len(open_fence) \
                    and line.strip() == m.group(1):
                open_fence = None
    return mask


def label_for(heading: str) -> str:
    label = heading.split(":", 1)[0]
    label = FORBIDDEN_FILENAME_CHARS.sub("", label)
    return re.sub(r"\s+", " ", label).strip()


def split_outside_inline_code(line: str):
    """Yield (is_code, chunk) pieces of a line."""
    pos = 0
    for m in INLINE_CODE_RE.finditer(line):
        if m.start() > pos:
            yield False, line[pos:m.start()]
        yield True, m.group(0)
        pos = m.end()
    if pos < len(line):
        yield False, line[pos:]


def pipe_for(line: str) -> str:
    """Alias separator: inside a table row the pipe must be escaped."""
    return "\\|" if line.lstrip().startswith("|") else "|"


def map_links(line: str, fn, regex=INTRA_LINK_RE) -> str:
    return "".join(chunk if code else regex.sub(fn, chunk)
                   for code, chunk in split_outside_inline_code(line))


def parse(text: str):
    lines = text.split("\n")
    mask = fence_mask(lines)
    h2_idx = [i for i, l in enumerate(lines) if not mask[i] and l.startswith("## ")]
    if not h2_idx:
        sys.exit("no `## ` sections found")
    preamble = lines[:h2_idx[0]]
    blocks = []
    for k, start in enumerate(h2_idx):
        end = h2_idx[k + 1] if k + 1 < len(h2_idx) else len(lines)
        blocks.append((lines[start][3:].strip(), lines[start:end], mask[start:end]))
    return preamble, blocks


def headings_in(lines: list[str], mask: list[bool]) -> list[str]:
    out = []
    for line, fenced in zip(lines, mask):
        if fenced:
            continue
        m = HEADING_RE.match(line)
        if m and len(m.group(1)) >= 2:
            out.append(m.group(2).strip())
    return out


def frontmatter_bounds(lines: list[str]) -> int:
    """Index just past the closing --- of the frontmatter (0 if none)."""
    if lines and lines[0] == "---":
        for i in range(1, len(lines)):
            if lines[i] == "---":
                return i + 1
    return 0


def yaml_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("note", type=Path)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    note: Path = args.note.resolve()
    slug = note.stem
    research_dir = note.parent
    vault = research_dir.parent
    out_dir = research_dir / slug
    original = note.read_text(encoding="utf-8")
    orig_lines = original.split("\n")

    fm_end = frontmatter_bounds(orig_lines)
    if any(l.strip() == "layout: split" for l in orig_lines[:fm_end]):
        sys.exit(f"{note.name} is already split")
    title_m = next((re.match(r'^title:\s*"?(.*?)"?\s*$', l) for l in orig_lines[1:fm_end]
                    if l.startswith("title:")), None)
    title = title_m.group(1) if title_m else slug

    preamble, blocks = parse(original)
    # The TOC block stays in the hub; every other `## ` block becomes a file.
    toc_block = None
    if blocks and blocks[0][0].lower() == "table of contents":
        toc_block = blocks.pop(0)

    sections: list[Section] = []
    width = max(2, len(str(len(blocks))))
    for n, (heading, lines, mask) in enumerate(blocks, 1):
        s = Section(n, heading, lines)
        s.filename = f"{n:0{width}d} {label_for(heading)} - {title}"
        s.headings = set(headings_in(lines, mask))
        sections.append(s)

    # heading -> section; first occurrence wins, matching Obsidian's resolution
    owner: dict[str, Section] = {}
    for s in sections:
        for h in [s.heading, *sorted(s.headings)]:
            owner.setdefault(h, s)
    h2_of = {s.heading: s for s in sections}

    # collisions with existing vault basenames
    existing = {p.stem for p in vault.rglob("*.md") if out_dir not in p.parents}
    clash = [s.filename for s in sections if s.filename in existing]
    if clash:
        sys.exit("file names already used in the vault:\n  " + "\n  ".join(clash))

    unresolved: dict[str, int] = {}
    rewritten = 0

    def target(heading: str, alias: str | None, here: Section | None, sep: str) -> str | None:
        s = owner.get(heading)
        if s is None:
            unresolved[heading] = unresolved.get(heading, 0) + 1
            return None
        if s is here:
            return None
        shown = alias if alias is not None else heading
        if heading in h2_of and h2_of[heading] is s:
            return f"[[{s.filename}{sep}{shown}]]"
        return f"[[{s.filename}#{heading}{sep}{shown}]]"

    def rewrite_block(lines: list[str], here: Section | None) -> list[str]:
        nonlocal rewritten
        mask = fence_mask(lines)
        out = []
        for line, fenced in zip(lines, mask):
            if fenced:
                out.append(line)
                continue
            sep = pipe_for(line)

            def sub(m):
                nonlocal rewritten
                new = target(m.group(1).strip(), m.group(2), here, sep)
                if new is None:
                    return m.group(0)
                rewritten += 1
                return new
            out.append(map_links(line, sub))
        return out

    def nav(i: int) -> str:
        parts = [f"↑ [[{slug}|Contents]]"]
        if i > 0:
            parts.append(f"← [[{sections[i-1].filename}|{label_for(sections[i-1].heading)}]]")
        if i + 1 < len(sections):
            parts.append(f"[[{sections[i+1].filename}|{label_for(sections[i+1].heading)}]] →")
        return " · ".join(parts)

    tags = ["research-section", slug]
    outputs: dict[Path, str] = {}
    for i, s in enumerate(sections):
        body = "\n".join(rewrite_block(s.lines, s)).rstrip("\n")
        fm = "\n".join([
            "---",
            f"title: {yaml_str(s.heading + ' — ' + title)}",
            "type: research-section",
            f'parent: "[[{slug}]]"',
            f"section: {s.number}",
            "tags:", *[f"  - {t}" for t in tags],
            "---",
        ])
        outputs[out_dir / f"{s.filename}.md"] = f"{fm}\n\n{nav(i)}\n\n{body}\n\n{nav(i)}\n"

    # hub
    hub_fm = orig_lines[:fm_end]
    hub_fm = hub_fm[:-1] + ["layout: split", f"sections_dir: {yaml_str(slug)}", "---"]
    hub_rest = orig_lines[fm_end:len(preamble)]
    toc_lines = rewrite_block(toc_block[1], None) if toc_block else []
    while toc_lines and toc_lines[-1] == "":
        toc_lines.pop()
    pointer = (f"> [!info] Split note\n> Each top-level section lives in its own file under "
               f"`Research/{slug}/`; the contents below link straight into them.")
    hub = "\n".join(hub_fm + hub_rest + [pointer, ""] + toc_lines) + "\n"
    outputs[note] = hub

    # inbound anchored links in the rest of the vault
    inbound_re = re.compile(r"\[\[" + re.escape(slug) + r"#(?!\^)([^\]|\\]+?)(?:\\?\|([^\]]*))?\]\]")
    inbound_changes: dict[Path, int] = {}
    for p in vault.rglob("*.md"):
        if p == note or out_dir in p.parents or ".obsidian" in p.parts or ".trash" in p.parts:
            continue
        try:
            txt = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if f"[[{slug}#" not in txt:
            continue
        count = 0
        new_lines = []
        for line in txt.split("\n"):
            sep = pipe_for(line)

            def sub_in(m):
                nonlocal count
                h, alias = m.group(1).strip(), m.group(2)
                s = owner.get(h)
                if s is None:
                    unresolved[f"(inbound {p.name}) {h}"] = 1
                    return m.group(0)
                count += 1
                shown = alias if alias is not None else h
                return (f"[[{s.filename}{sep}{shown}]]" if h2_of.get(h) is s
                        else f"[[{s.filename}#{h}{sep}{shown}]]")
            new_lines.append(map_links(line, sub_in, inbound_re))
        new = "\n".join(new_lines)
        if count:
            outputs[p] = new
            inbound_changes[p] = count

    # ---- report -------------------------------------------------------
    print(f"{note.name}: {len(sections)} sections -> {out_dir.relative_to(vault)}/")
    for s in sections:
        kb = sum(len(l) + 1 for l in s.lines) // 1024
        print(f"  {s.filename}.md  ({kb} KB, {len(s.lines)} lines)")
    print(f"intra-note links rewritten: {rewritten}")
    for p, c in inbound_changes.items():
        print(f"inbound links rewritten: {c} in {p.relative_to(vault)}")
    if unresolved:
        print(f"links to headings that do not exist (left as they were): {sum(unresolved.values())}")
        for h, c in sorted(unresolved.items()):
            print(f"  {c:3d}  {h}")

    if args.dry_run:
        return 0

    out_dir.mkdir(exist_ok=True)
    for p, txt in outputs.items():
        p.write_text(txt, encoding="utf-8")
    return verify(note, original, sections, slug, title)


# ---- verification -------------------------------------------------------

def verify(note: Path, original: str, sections: list[Section], slug: str, title: str) -> int:
    out_dir = note.parent / slug
    names = {s.filename for s in sections}
    back_re = re.compile(r"\[\[(" + "|".join(re.escape(n) for n in names) + r")(?:#([^\]|\\]+))?(\\?\|)([^\]]*)\]\]")

    def unrewrite(text: str) -> str:
        def sub(m):
            fname, h, sep, shown = m.groups()
            heading = h if h else next(s.heading for s in sections if s.filename == fname)
            return f"[[#{heading}]]" if shown == heading else f"[[#{heading}{sep}{shown}]]"
        return back_re.sub(sub, text)

    errors = []
    # 1. round trip: hub preamble + TOC + section bodies == original
    hub = note.read_text(encoding="utf-8").split("\n")
    fm_end = frontmatter_bounds(hub)
    hub_fm = [l for l in hub[:fm_end] if l != "layout: split" and not l.startswith("sections_dir:")]
    pointer_at = next(i for i, l in enumerate(hub) if l.startswith("> [!info] Split note"))
    rebuilt = hub_fm + hub[fm_end:pointer_at] + hub[pointer_at + 3:]
    rebuilt_text = unrewrite("\n".join(rebuilt).rstrip("\n"))
    parts = [rebuilt_text]
    for s in sections:
        txt = (out_dir / f"{s.filename}.md").read_text(encoding="utf-8").split("\n")
        body = txt[frontmatter_bounds(txt) + 3:-3]  # blank, nav, blank ... blank, nav, ""
        parts.append(unrewrite("\n".join(body)))
    rebuilt_all = "\n\n".join(parts)

    def norm(t: str) -> str:  # whitespace between sections and [[#X|X]] == [[#X]]
        t = re.sub(r"\[\[#([^\]|\\]+)\\?\|\1\]\]", r"[[#\1]]", t)
        return re.sub(r"\n{2,}(?=## )", "\n\n", t).rstrip("\n")
    if norm(rebuilt_all) != norm(original):
        a, b = norm(rebuilt_all).split("\n"), norm(original).split("\n")
        first = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
        errors.append(f"round trip differs at line {first + 1}:\n  got:  {a[first:first+1]}\n  want: {b[first:first+1]}")

    # 2. every link into the split files resolves to an existing heading
    link_re = re.compile(r"\[\[(" + "|".join(re.escape(n) for n in names) + r")(?:#([^\]|\\]+))?(?:\\?\|[^\]]*)?\]\]")
    heads = {}
    for s in sections:
        txt = (out_dir / f"{s.filename}.md").read_text(encoding="utf-8").split("\n")
        heads[s.filename] = set(headings_in(txt, fence_mask(txt)))
    vault = note.parent.parent
    bad = 0
    for p in [note, *out_dir.glob("*.md"), *[q for q in vault.rglob("*.md") if q.parent != out_dir]]:
        try:
            txt = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for m in link_re.finditer(txt):
            if m.group(2) and m.group(2).strip() not in heads[m.group(1)]:
                bad += 1
                if bad <= 10:
                    errors.append(f"unresolved {m.group(0)} in {p.name}")
    # 3. mermaid count
    m_orig = original.count("```mermaid")
    m_new = sum((out_dir / f"{s.filename}.md").read_text(encoding="utf-8").count("```mermaid") for s in sections)
    if m_orig != m_new:
        errors.append(f"mermaid blocks: {m_orig} before, {m_new} after")

    if errors:
        print("VERIFY FAILED", *errors, sep="\n")
        return 1
    print(f"verify OK: round trip identical, all links resolve, {m_new} mermaid blocks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
