#!/usr/bin/env python3
"""Re-time a note (and its subtitle) to a video the creator edited after ingest.

Creators trim intros, cut sponsor reads and shorten outros in YouTube Studio after
upload. The cached subtitle keeps the old timeline, so every [HH:MM:SS] the note
derived from it lands late by the length of each earlier cut. The fresh captions
carry the new timeline; the cached file carries the wording (often ASR-corrected,
so it must not simply be replaced).

Alignment: 6-word phrases that occur exactly once in both transcripts pair an old
time with a new one; the longest chain increasing in both keeps the true pairs and
drops repeats. Between pairs the offset is constant; a jump in offset is a cut.
A time that falls inside removed footage maps to the cut point and is reported.

    retime_note.py --fresh FRESH.txt NOTE.md            # dry run: show the map
    retime_note.py --fresh FRESH.txt --write NOTE.md    # rewrite note + subtitle
    retime_note.py --selftest

--write rewrites the note's generated stamps -- [HH:MM:SS], [HH:MM:SS - HH:MM:SS]
and zero-padded HH:MM:SS -- outside the YouTube-description block (the creator's
own chapter list stays verbatim), and writes the re-timed cached subtitle to
SUBTITLE_DIR/<videoid>.txt, dropping cues that fall in removed footage. A
title-keyed cached file is left alone: another same-titled note may use it.
"""
import bisect
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from anchor_check import SUBTITLE_DIR, load_subtitle, subtitle_for  # noqa: E402
from fabric_utils import video_id  # noqa: E402

N = 6
CUT_MIN = 8          # an offset jump smaller than this is cue-timing jitter, not a cut
LINK_RE = re.compile(r"^\[Link\]\((\S+?)\)", re.M)
CUE = re.compile(r"^\[(\d\d):(\d\d):(\d\d)\]\s?(.*)$")
STAMP = re.compile(r"(?<![\d:])(\d{1,2}):(\d\d):(\d\d)(?![\d:])")


def hms(s):
    s = max(0, int(round(s)))
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def words_with_time(lines):
    out = []
    for t, text in lines:
        for w in re.sub(r"[^a-z0-9' ]+", " ", text.lower()).split():
            out.append((w, t))
    return out


def unique_grams(lines):
    ww = words_with_time(lines)
    seen = {}
    for i in range(len(ww) - N + 1):
        g = " ".join(w for w, _ in ww[i:i + N])
        seen.setdefault(g, []).append(ww[i][1])
    return {g: ts[0] for g, ts in seen.items() if len(ts) == 1}


def lis(pairs):
    """Longest chain strictly increasing in both coordinates (pairs sorted by old)."""
    tails, idx, prev = [], [], [None] * len(pairs)
    for i, (_, f) in enumerate(pairs):
        k = bisect.bisect_left(tails, f)
        if k == len(tails):
            tails.append(f); idx.append(i)
        else:
            tails[k] = f; idx[k] = i
        prev[i] = idx[k - 1] if k else None
    out, i = [], idx[-1] if idx else None
    while i is not None:
        out.append(pairs[i]); i = prev[i]
    return out[::-1]


def alignment(old_lines, new_lines):
    a, b = unique_grams(old_lines), unique_grams(new_lines)
    pairs = sorted({(a[g], b[g]) for g in a.keys() & b.keys()})
    dedup = {}
    for o, f in pairs:                     # one pair per old cue time
        dedup.setdefault(o, f)
    return lis(sorted(dedup.items()))


class TimeMap:
    def __init__(self, pairs, new_end):
        self.o = [p[0] for p in pairs]
        self.f = [p[1] for p in pairs]
        self.new_end = new_end

    def __call__(self, t):
        """-> (new_seconds, in_cut: bool)"""
        o, f = self.o, self.f
        i = bisect.bisect_right(o, t) - 1
        if i < 0:                          # before the first matched phrase
            n = f[0] - (o[0] - t)
            return (max(0, n), n < -CUT_MIN)
        n = f[i] + (t - o[i])
        if i + 1 < len(o):
            room = f[i + 1] - f[i]          # new-timeline span to the next pair
            if (o[i + 1] - o[i]) - room >= CUT_MIN and t - o[i] > room:
                return (f[i + 1], True)     # inside footage removed between pairs
        if n > self.new_end + CUT_MIN:
            return (self.new_end, True)     # in a trimmed outro
        return (min(n, self.new_end), False)

    def cuts(self):
        """[(old_at, seconds_removed)] where the offset jumps."""
        out = []
        for i in range(1, len(self.o)):
            d = (self.o[i] - self.f[i]) - (self.o[i - 1] - self.f[i - 1])
            if abs(d) >= CUT_MIN:
                out.append((self.o[i - 1], d))
        if self.o and self.o[0] - self.f[0] >= CUT_MIN:
            out.insert(0, (0, self.o[0] - self.f[0]))
        return out


def description_span(text):
    """(start, end) of the YouTube description block, or None.

    Layout: header links, ---, [TOC], ---, description, ---, generated body. The
    description is the last '---'-delimited chunk before the first '# ' heading
    that is not the TOC.
    """
    seps = [m.start() for m in re.finditer(r"^---$", text, re.M)]
    first_h1 = re.search(r"^# ", text, re.M)
    if not first_h1:
        return None
    bounds = [s for s in seps if s < first_h1.start()]
    if len(bounds) < 2:
        return None
    start, end = bounds[-2], bounds[-1]
    chunk = text[start:end]
    if "### TOC" in chunk or "[[#" in chunk:
        return None
    return start, end


def retime_text(text, tmap):
    """Rewrite generated stamps; -> (new_text, changed, in_cut_list)."""
    fm_end = text.find("\n---\n", 4) + 5 if text.startswith("---\n") else 0
    desc = description_span(text)
    changed, in_cut, out, pos = 0, [], [], 0
    for m in STAMP.finditer(text):
        s = m.start()
        if s < fm_end or (desc and desc[0] <= s < desc[1]):
            continue
        if len(m.group(1)) == 1 and text[max(0, s - 1)] != "[":
            continue                       # bare H:MM:SS is description-style, not ours
        t = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
        n, cut = tmap(t)
        new = hms(n)
        if cut:
            line_start = text.rfind("\n", 0, s) + 1
            in_cut.append(f"{m.group()} -> {new}  {text[line_start:text.find(chr(10), s)][:90]}")
        out.append(text[pos:s]); out.append(new); pos = m.end()
        changed += new != m.group()
    out.append(text[pos:])
    return "".join(out), changed, in_cut


def retime_subtitle(path, tmap):
    out, dropped = [], 0
    for raw in path.read_text(errors="replace").splitlines():
        m = CUE.match(raw.strip())
        if not m:
            continue
        t = int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3])
        n, cut = tmap(t)
        if cut:
            dropped += 1
            continue
        out.append(f"[{hms(n)}] {m[4]}")
    return "\n".join(out) + "\n", dropped


def main(note, fresh, write):
    note, fresh = Path(note), Path(fresh)
    text = note.read_text(encoding="utf-8")
    vid = video_id(LINK_RE.search(text).group(1))
    old_sub = subtitle_for(note, text)
    old_lines, old_end = load_subtitle(old_sub)
    new_lines, new_end = load_subtitle(fresh)
    # Auto captions on long streams can stop early; the video runs to its duration.
    m = re.search(r'^duration: "(\d\d):(\d\d):(\d\d)"', text, re.M)
    if m:
        new_end = max(new_end, int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]))
    pairs = alignment(old_lines, new_lines)
    if len(pairs) < 10:
        print(f"SKIP {note.name}: only {len(pairs)} shared phrases -- different video?")
        return 2
    tmap = TimeMap(pairs, new_end)
    cuts = tmap.cuts()
    new_text, changed, in_cut = retime_text(text, tmap)
    sub_text, dropped = retime_subtitle(old_sub, tmap)
    print(f"{note.name}\n  subtitle {old_sub.name}: {len(old_lines)} cues, ends {hms(old_end)}"
          f" -> fresh ends {hms(new_end)}; {len(pairs)} anchors")
    for at, d in cuts:
        print(f"  cut: {'+' if d > 0 else ''}{d}s removed at old {hms(at)}")
    print(f"  note stamps changed: {changed}; subtitle cues dropped (in cuts): {dropped}")
    for x in in_cut:
        print(f"  IN-CUT {x}")
    if write:
        dest = SUBTITLE_DIR / f"{vid}.txt"
        if dest.exists() and dest != old_sub:
            print(f"  ! {dest.name} exists and is not the source; not overwriting")
            return 1
        dest.write_text(sub_text, encoding="utf-8")
        if changed:
            note.write_text(new_text, encoding="utf-8")
        print(f"  wrote {dest.name}" + (" + note" if changed else ""))
    return 0


def selftest():
    old = [(t, f"word{t} alpha{t} beta{t} gamma{t}") for t in range(0, 600, 5)]
    # creator cut 100 s of old footage starting at old 200
    new = [((t if t < 200 else t - 100), txt) for t, txt in old if not 200 <= t < 300]
    tm = TimeMap(alignment(old, new), new[-1][0])
    assert tm(100) == (100, False)
    assert tm(400) == (300, False)
    n, cut = tm(250)
    assert cut and n == 200, (n, cut)
    assert [(a, d) for a, d in tm.cuts()] == [(190, 100)]  # last phrase wholly before the cut
    note = ("---\npublished: 2025-01-01\n---\n[C](https://www.youtube.com/@c)\n"
            "[Link](https://youtu.be/aaaaaaaaaaa)\n\n---\n\n### TOC\n- [[#X]]\n\n---\n\n"
            "Chapters 00:06:40 Outro 1:02:03\n\n---\n\n# X\n\n### [00:06:40] Late\n"
            "- point (00:01:40)\n| a | Bob, 00:06:40 |\n### [00:03:20 - 00:06:40] Range\n")
    out, changed, in_cut = retime_text(note, tm)
    assert "Chapters 00:06:40 Outro 1:02:03" in out          # description untouched
    assert "### [00:05:00] Late" in out and "Bob, 00:05:00" in out
    assert "(00:01:40)" in out and "[00:03:20 - 00:05:00]" in out
    assert changed == 3 and not in_cut
    print("selftest ok")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--selftest"]:
        selftest(); sys.exit(0)
    write = "--write" in a
    i = a.index("--fresh")
    fresh = a[i + 1]
    notes = [x for j, x in enumerate(a) if x not in ("--write", "--fresh") and j != i + 1]
    sys.exit(max(main(n, fresh, write) for n in notes))
