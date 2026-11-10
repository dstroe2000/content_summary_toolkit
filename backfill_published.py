#!/usr/bin/env python3
"""Add ``published: YYYY-MM-DD`` frontmatter to existing YouTube vault notes.

New notes get it at generation time (``youtube_meta`` -> ``published_frontmatter``);
this backfills notes ingested before that. The date comes from the note's own
``[Link](url)``, so a note without a YouTube link is reported, never guessed.

    python3 backfill_published.py NOTE.md ...            # dry run: report only
    python3 backfill_published.py --write NOTE.md ...    # edit in place
    python3 backfill_published.py --selftest

Notes that already carry ``published:`` are skipped, so re-runs only fetch the rest.
"""
import re
import sys
import time

from fabric_utils import published_date, video_id, ytdlp_meta_opts

LINK_RE = re.compile(r"^\[Link\]\((\S+?)\)", re.M)


def note_video_id(text):
    m = LINK_RE.search("\n".join(text.split("\n")[:15]))
    return video_id(m.group(1)) if m else None


def with_published(text, published):
    """Return ``text`` with ``published:`` added to (or a new) frontmatter block."""
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            if re.search(r"^published:", text[4:end], re.M):
                return text
            return f"{text[:end]}\npublished: {published}{text[end:]}"
    return f"---\npublished: {published}\n---\n{text}"


def fetch(vid):
    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "skip_download": True, **ytdlp_meta_opts()}
    with yt_dlp.YoutubeDL(opts) as ydl:
        return published_date(ydl.extract_info(f"https://www.youtube.com/watch?v={vid}",
                                               download=False) or {})


def main(paths, write):
    stats = {"updated": 0, "already": 0, "no_link": [], "failed": []}
    for p in paths:
        text = open(p, encoding="utf-8").read()
        if with_published(text, "x") == text:  # frontmatter already has published:
            stats["already"] += 1
            continue
        vid = note_video_id(text)
        if not vid:
            stats["no_link"].append(p)
            continue
        try:
            date = fetch(vid)
        except Exception as e:  # private/deleted video, rate limit
            date, err = "", str(e).splitlines()[0][:120]
        else:
            err = "no upload_date in metadata"
        if not date:
            stats["failed"].append(f"{vid}  {err}  {p}")
            continue
        print(f"{date}  {vid}  {p.rsplit('/', 1)[-1]}")
        if write:
            open(p, "w", encoding="utf-8").write(with_published(text, date))
        stats["updated"] += 1
        time.sleep(0.5)  # ponytail: fixed pacing; add backoff if YouTube starts throttling
    print(f"\n{'updated' if write else 'would update'}: {stats['updated']}  "
          f"already dated: {stats['already']}  no YouTube link: {len(stats['no_link'])}  "
          f"fetch failed: {len(stats['failed'])}")
    for line in stats["no_link"]:
        print(f"  no link: {line}")
    for line in stats["failed"]:
        print(f"  failed:  {line}")
    return 1 if stats["failed"] else 0


def selftest():
    body = "[Chan](https://www.youtube.com/@c)\n[Link](https://youtu.be/8wSH4XukcH8)\n\n#AI\n"
    assert note_video_id(body) == "8wSH4XukcH8"
    assert with_published(body, "2024-04-08") == "---\npublished: 2024-04-08\n---\n" + body
    fm = "---\ntags: [a]\n---\n" + body
    assert with_published(fm, "2024-04-08") == "---\ntags: [a]\npublished: 2024-04-08\n---\n" + body
    dated = with_published(body, "2024-04-08")
    assert with_published(dated, "2099-01-01") == dated  # never overwrites
    assert note_video_id("no link here") is None
    print("selftest ok")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["--selftest"]:
        selftest()
        sys.exit(0)
    write = "--write" in args
    sys.exit(main([a for a in args if a != "--write"], write))
