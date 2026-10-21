# Patched fabric patterns

Copies of the three patterns this toolkit drives, with the fixes below applied.
`fabric -U` re-syncs `~/.config/fabric/patterns/` from upstream, so this directory
is loaded as fabric's custom patterns dir instead. Custom patterns override built-ins
of the same name, and `-U` never touches them. In `~/.config/fabric/.env`:

    CUSTOM_PATTERNS_DIRECTORY=/Users/danielstroe/work/content_summary_toolkit/patterns

If that line goes missing (e.g. `fabric --setup` rewrites `.env`), the patches
silently stop applying. The failures are quiet: extra retries, invented
timestamps, REFERENCES loops. Full history: vault note
`Configurations/fabric/fabric pattern updates.md`.

## What changed and why

| Pattern | Change | Defect it removes |
|---|---|---|
| all three | "Title every section with a markdown ATX heading… first line must be `# `" | Upstream patterns say "a section called SUMMARY" and never name the markdown syntax, so a model titling sections `**Bold**` is compliant while the toolkit's H1 validator rejects it — 3 retries (~40s each) then raw output. |
| `youtube_summary` | removed both `[HH:MM:SS]` instructions + the IDENTITY line promising timestamps | `stripped_input()` deletes every timestamp before piping, so the pattern ordered timestamps the model could not know. It interpolated them (7–27 per note), then `strip_fabricated_timestamps()` deleted them again. |
| `youtube_summary` | "Never use bold text as a section title" | The pattern encouraged bold one line below the heading instruction. |
| `extract_wisdom` | REFERENCES: "Extract **all** mentions… any and all references" → "Extract 5 to 30… only things actually named… never pad"; exempted from the "at least 20 items" minimum (2026-10-04) | REFERENCES was the only section with no upper bound, and the minimum of 20 forced short talks to pad it. With nowhere to stop, the model ran on until the output-token cap, and "do not repeat / do not start items with the same words" turned the loop into near-unique filler ("Venue No Put / Spot No Set"…). The note lost every section after REFERENCES (ONE-SENTENCE TAKEAWAY, RECOMMENDATIONS). Seen on 18–27% of notes per batch, nearly all in REFERENCES. |
| `extract_wisdom` | IDEAS: dropped "If there are less than 50 then collect all of them" → "at least 20, and stop at 50" (2026-10-04) | The other "collect all" instruction, and the other place truncated notes stopped (6 of 18 on 2026-10-01 ended at IDEAS). |
| `extract_wisdom` | Grounding rewrite (2026-10-20): IDENTITY says report only what speakers say; all "at least N" quotas → "up to N" (fewer rather than pad); INSIGHTS = the speaker's own conclusions from the raw input, at their scope and hedges, replacing "more abstracted versions… of the IDEAS"; RECOMMENDATIONS = only advice the speakers give ("None given" if none); FACTS = "stated in the content", replacing "about the greater world"; "exactly 16 words" → "under 20 words"; global "every item traceable to the input, no added numbers/names". REFERENCES position and format kept. | Blind audit of vault notes: 36% of extract_wisdom lines distorted, ~7% invented, worst in INSIGHTS and RECOMMENDATIONS. A/B on 8 transcripts: fully supported 60% → 88%, invented 11% → 0%; ~half the items. `wisdom_validator` now also requires `# ONE-SENTENCE TAKEAWAY` (v2 skipped it once in 8). |

The 2026-10-04 `extract_wisdom` change is a hypothesis fix: A/B it on the URLs known to loop
(e.g. `lQ2ihlUzlfs`, `TRe1u7dHYiA`) before trusting it. Detection stays the same: a missing
`# RECOMMENDATIONS` section or any section over 120 lines.

## Upstream base

The copies were taken from the Go-layout tree (`4004c51b`, 2025-07-09), plus `youtube_summary`'s
transcript-typo line (`55f2ff09`, 2026-03-06). Upstream `56bf2844` (2026-07-29) later normalised
`## INPUT` → `# INPUT` across 92 patterns; it is **not** applied here, so `## INPUT` in
`youtube_summary` is upstream drift, not a local edit. To audit for undocumented changes, diff against
upstream `main`; every hunk should be in the table above or be that `INPUT` line:

    curl -sL https://raw.githubusercontent.com/danielmiessler/fabric/main/data/patterns/<p>/system.md | diff - patterns/<p>/system.md

Verified against `escha-w2-moe`; the heading gap is model-independent —
`promote_pseudo_header` has been repairing it since 2026-04-19.
