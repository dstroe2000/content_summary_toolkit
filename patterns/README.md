# Patched fabric patterns

Copies of the three patterns this toolkit drives, with the fixes below applied.
`~/.config/fabric/patterns/` is re-synced from `PATTERNS_LOADER_GIT_REPO_URL`
whenever `fabric -U` runs, which silently reverts these edits — and the failures
they cause are quiet (extra retries, invented timestamps), not loud. Re-apply with:

    cp -R patterns/* ~/.config/fabric/patterns/

## What changed and why

| Pattern | Change | Defect it removes |
|---|---|---|
| all three | "Title every section with a markdown ATX heading… first line must be `# `" | Upstream patterns say "a section called SUMMARY" and never name the markdown syntax, so a model titling sections `**Bold**` is compliant while the toolkit's H1 validator rejects it — 3 retries (~40s each) then raw output. |
| `youtube_summary` | removed both `[HH:MM:SS]` instructions + the IDENTITY line promising timestamps | `stripped_input()` deletes every timestamp before piping, so the pattern ordered timestamps the model could not know. It interpolated them (7–27 per note), then `strip_fabricated_timestamps()` deleted them again. |
| `youtube_summary` | "Never use bold text as a section title" | The pattern encouraged bold one line below the heading instruction. |

Verified against `escha-w2-moe`; the heading gap is model-independent —
`promote_pseudo_header` has been repairing it since 2026-04-19.
