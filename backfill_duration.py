#!/usr/bin/env python3
"""Add ``duration: "HH:MM:SS"`` frontmatter to existing YouTube vault notes.

New notes get it at generation time (``youtube_meta`` -> ``published_frontmatter``);
this backfills notes ingested before that.

Asking YouTube once per video would be ~40k requests for this vault -- exactly what
gets a batch rate-limited. Instead notes are grouped by the channel in their first
line, and each channel's /videos, /streams and /shorts tabs are listed flat: each
~30-entry page carries every listed video's duration, and listing stops once the
channel's wanted videos are found (see ``channel_durations``). Only videos the
listing misses (old ones past the scan cap, unlisted, removed from the channel, a
channel link that is not the uploader) fall back to a per-video lookup;
``--no-fallback`` skips those.

The duration always comes from YouTube, never from the subtitle's last cue: that
is when the last caption *starts*, and a truncated transcript would bake its own
defect into the property meant to expose it.

    python3 backfill_duration.py NOTE.md DIR ...           # dry run: report only
    python3 backfill_duration.py --write NOTE.md DIR ...   # edit in place
    python3 backfill_duration.py --no-fallback ...         # channel listings only
    python3 backfill_duration.py --selftest

Directories are searched for ``*.md``. Notes that already carry ``duration:`` are
skipped, so re-runs only fetch the rest.
"""
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

from fabric_utils import duration_hms, video_id, ytdlp_meta_opts

HEAD_LINES = 15
LINK_RE = re.compile(r"^\[Link\]\((\S+?)\)", re.M)
CHANNEL_RE = re.compile(r"^\[[^\]\n]*\]\((https?://(?:www\.)?youtube\.com/(?:@[^/)\s]+|channel/[\w-]+|c/[^/)\s]+|user/[^/)\s]+))(?:/[\w-]*)?\)", re.M)
TABS = ("videos", "streams", "shorts")
SCAN_PER_WANTED = 150


def head(text):
    return "\n".join(text.split("\n")[:HEAD_LINES])


def note_video_id(text):
    m = LINK_RE.search(head(text))
    return video_id(m.group(1)) if m else None


def note_channel(text):
    m = CHANNEL_RE.search(head(text))
    return m.group(1) if m else None


def has_duration(text):
    if not text.startswith("---\n"):
        return False
    end = text.find("\n---\n", 4)
    return end != -1 and re.search(r"^duration:", text[4:end], re.M) is not None


def with_duration(text, duration):
    """Return ``text`` with ``duration:`` added to (or a new) frontmatter block.

    Lands right after ``published:`` when there is one, so the two stay together.
    """
    line = f'duration: "{duration}"'
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            fm = text[4:end]
            if re.search(r"^duration:", fm, re.M):
                return text
            m = re.search(r"^published:.*$", fm, re.M)
            at = 4 + m.end() if m else end
            return f"{text[:at]}\n{line}{text[at:]}"
    return f"---\n{line}\n---\n{text}"


def channel_durations(ydl, channel, wanted):
    """video id -> seconds for the ``wanted`` ids found in the channel's tabs.

    Tabs are read lazily (one ~30-entry page per request) and reading stops once
    every wanted id is found. A big channel listed in full is dozens of pages for a
    vault that holds two of its videos, so each tab also stops after
    ``SCAN_PER_WANTED`` entries per still-missing id; those few then cost one
    per-video lookup each instead of a crawl of the whole back catalogue.
    A missing tab is not an error.
    """
    out, left = {}, set(wanted)
    for tab in TABS:
        if not left:
            break
        try:
            info = ydl.extract_info(f"{channel}/{tab}", download=False, process=False) or {}
            budget = SCAN_PER_WANTED * len(left)
            for n, e in enumerate(info.get("entries") or ()):
                if e and e.get("id") in left and e.get("duration"):
                    out[e["id"]] = e["duration"]
                    left.discard(e["id"])
                if not left or n >= budget:
                    break
        except Exception as e:
            msg = str(e).splitlines()[0]
            if "does not have a" not in msg:  # "This channel does not have a streams tab"
                print(f"  ! {channel}/{tab}: {msg[:120]}")
    return out


def video_duration(ydl, vid):
    info = ydl.extract_info(f"https://www.youtube.com/watch?v={vid}", download=False) or {}
    return info.get("duration")


def collect(args):
    for a in args:
        p = Path(a)
        if p.is_dir():
            yield from sorted(p.rglob("*.md"))
        else:
            yield p


def main(paths, write, fallback):
    import yt_dlp
    base = {"quiet": True, "no_warnings": True, "skip_download": True, **ytdlp_meta_opts()}
    flat = yt_dlp.YoutubeDL({**base, "extract_flat": "in_playlist"})
    full = yt_dlp.YoutubeDL(base)

    stats = {"updated": 0, "already": 0, "not_youtube": 0, "failed": [], "skipped": 0}
    by_channel = defaultdict(list)          # channel url (or None) -> [(path, vid, text)]
    for p in paths:
        text = p.read_text(encoding="utf-8")
        if has_duration(text):
            stats["already"] += 1
            continue
        vid = note_video_id(text)
        if not vid:
            stats["not_youtube"] += 1
            continue
        by_channel[note_channel(text)].append((p, vid, text))

    def apply(p, vid, text, secs, how):
        d = duration_hms(secs)
        if not d:
            return False
        print(f"{d}  {how:7}  {vid}  {p.name}")
        if write:
            p.write_text(with_duration(text, d), encoding="utf-8")
        stats["updated"] += 1
        return True

    todo = sum(len(v) for v in by_channel.values())
    print(f"{todo} notes across {len(by_channel)} channels need a duration\n")
    for channel, notes in sorted(by_channel.items(), key=lambda kv: kv[0] or ""):
        listing = channel_durations(flat, channel, {v for _, v, _ in notes}) if channel else {}
        if channel:
            print(f"# {channel}: {len(listing)}/{len(notes)} found in listing")
            time.sleep(0.5)
        for p, vid, text in notes:
            if vid in listing and apply(p, vid, text, listing[vid], "channel"):
                continue
            if not fallback:
                stats["skipped"] += 1
                continue
            try:
                secs, err = video_duration(full, vid), "no duration in metadata"
            except Exception as e:      # private/deleted video, rate limit
                secs, err = None, str(e).splitlines()[0][:120]
            time.sleep(0.5)
            if not apply(p, vid, text, secs, "video"):
                stats["failed"].append(f"{vid}  {err}  {p}")

    print(f"\n{'updated' if write else 'would update'}: {stats['updated']}  "
          f"already had duration: {stats['already']}  no YouTube link: {stats['not_youtube']}  "
          f"not in listing (--no-fallback): {stats['skipped']}  failed: {len(stats['failed'])}")
    for line in stats["failed"]:
        print(f"  failed:  {line}")
    return 1 if stats["failed"] else 0


def selftest():
    body = "[Chan](https://www.youtube.com/@c)\n[Link](https://youtu.be/8wSH4XukcH8)\n\n#AI\n"
    assert note_video_id(body) == "8wSH4XukcH8"
    assert note_channel(body) == "https://www.youtube.com/@c"
    assert note_channel("[X](https://www.youtube.com/channel/UCabc_-1/)\n") == \
        "https://www.youtube.com/channel/UCabc_-1"
    assert note_channel("[X](https://www.youtube.com/@TheDuran/videos)\n") == \
        "https://www.youtube.com/@TheDuran"         # a tab suffix still groups by channel
    assert note_channel("[X](https://www.youtube.com/@a%C3%A5/featured)\n") == \
        "https://www.youtube.com/@a%C3%A5"
    assert note_channel("[X]()\n") is None
    assert with_duration(body, "00:11:45") == '---\nduration: "00:11:45"\n---\n' + body
    pub = "---\npublished: 2024-04-08\ntags: [a]\n---\n" + body
    assert with_duration(pub, "01:02:03") == \
        '---\npublished: 2024-04-08\nduration: "01:02:03"\ntags: [a]\n---\n' + body
    fm = "---\ntags: [a]\n---\n" + body
    assert with_duration(fm, "00:00:59") == '---\ntags: [a]\nduration: "00:00:59"\n---\n' + body
    done = with_duration(body, "00:11:45")
    assert has_duration(done) and not has_duration(body)
    assert with_duration(done, "09:09:09") == done  # never overwrites
    assert duration_hms(705) == "00:11:45" and duration_hms(5025.4) == "01:23:45"
    assert duration_hms(None) == duration_hms(0) == duration_hms("x") == ""
    print("selftest ok")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["--selftest"]:
        selftest()
        sys.exit(0)
    write = "--write" in args
    fallback = "--no-fallback" not in args
    rest = [a for a in args if a not in ("--write", "--no-fallback")]
    sys.exit(main(list(collect(rest)), write, fallback))
