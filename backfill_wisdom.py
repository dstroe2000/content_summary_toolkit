#!/usr/bin/env python3
"""Re-run ONLY the extract_wisdom phase for notes whose wisdom tail truncated.

The full pipeline spends most of its time on `summarize` and `youtube_summary`,
and writes a whole note. For backfilling old notes that are complete except for
their closing sections, only extract_wisdom is needed.

Writes `output/wisdom_backfill/<title>.md` containing the raw extract_wisdom
text. It never touches `output/yt_generated/` or the vault -- a merge step reads
the sections it needs and appends them to the vault note.

Usage:
    python backfill_wisdom.py --input /tmp/wisdom-backfill-input.json --workers 2
    python backfill_wisdom.py --input ... --resume        # skip finished notes
    python backfill_wisdom.py --input ... --limit 5       # smoke test
"""

import argparse
import json
import os
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed

from fabric_utils import (
    FabricTimeout,
    context_check,
    fetch_transcript,
    run_fabric_with_retry,
    stripped_input,
    timeout_for,
    wisdom_validator,
)

OUTPUT_DIR = "output/wisdom_backfill"


def backfill_one(row, resume=False):
    """Run extract_wisdom for a single row. Returns a status dict."""
    title = row["title"]
    dest = os.path.join(OUTPUT_DIR, f"{title}.md")
    result = {"title": title, "status": "error", "path": None, "chars": 0}

    if resume and os.path.exists(dest) and os.path.getsize(dest) > 0:
        result.update(status="skipped", path=dest,
                      chars=os.path.getsize(dest))
        return result

    subtitle = row.get("subtitle")
    if not subtitle or not os.path.exists(subtitle) or os.path.getsize(subtitle) == 0:
        if not row.get("url", "").startswith("http"):
            result["status"] = "no_source"
            return result
        subtitle = f"output/subtitle/{row.get('vid') or title}.txt"
        ok, reason = fetch_transcript(row["url"], subtitle)
        if not ok or os.path.getsize(subtitle) == 0:
            result.update(status="subtitle_error", error=reason)
            return result

    fits, tokens = context_check(subtitle)
    if not fits:
        result.update(status="oversized", error=f"~{tokens} tokens")
        return result

    try:
        with stripped_input(subtitle) as subtitle_in:
            cmd = f"{subtitle_in} | fabric -p extract_wisdom"
            ok, text, _header = run_fabric_with_retry(
                cmd, "extract_wisdom", timeout=timeout_for(subtitle),
                validate=wisdom_validator)
    except FabricTimeout as e:
        result.update(status="timeout", error=str(e))
        return result
    except Exception as e:  # noqa: BLE001 - report, keep the batch alive
        result.update(status="error", error=f"{type(e).__name__}: {e}")
        return result

    if not ok or not text:
        result.update(status="incomplete", error="no valid wisdom output")
        return result

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    header = f"<!-- backfill source: {row.get('url', '')} -->\n\n"
    with open(dest, "w", encoding="utf-8") as f:
        f.write(header + text.rstrip() + "\n")
    result.update(status="complete", path=dest, chars=len(text))
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True, help="JSON list of rows")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--out", default="/tmp/wisdom-backfill-result.json")
    args = ap.parse_args()

    rows = json.load(open(args.input))
    # A non-YouTube source (blog) has no transcript; the main pipeline writes
    # those from fetched text, so they are out of scope for a wisdom-only pass.
    youtube = [r for r in rows if r.get("vid")]
    skipped_non_yt = [r for r in rows if not r.get("vid")]
    if args.limit:
        youtube = youtube[: args.limit]

    print(f"{len(youtube)} YouTube notes to run, {len(skipped_non_yt)} non-YouTube skipped",
          flush=True)
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    results = []
    done = 0
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {pool.submit(backfill_one, r, args.resume): r for r in youtube}
        for fut in as_completed(futures):
            row = futures[fut]
            done += 1
            try:
                res = fut.result()
            except Exception:  # noqa: BLE001 - a worker must not kill the batch
                res = {"title": row["title"], "status": "error",
                       "error": traceback.format_exc(limit=1)}
            results.append(res)
            print(f"[{done}/{len(youtube)}] {res['status']:<14} {row['title'][:70]}"
                  + (f"  ({res.get('error', '')})" if res.get("error") else ""),
                  flush=True)

    for r in skipped_non_yt:
        results.append({"title": r["title"], "status": "non_youtube", "path": None})

    counts = {}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    json.dump({"counts": counts, "results": results}, open(args.out, "w"), indent=1)
    print(json.dumps({"counts": counts, "out": args.out}))


if __name__ == "__main__":
    sys.exit(main())
