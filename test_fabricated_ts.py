"""Self-check: fabric's invented [HH:MM:SS] citations must not reach a note.

fabric is always fed a de-timestamped transcript (stripped_input), so any stamp in
its output is interpolated from position in the text -- the tell is even spacing that
stops short of the real runtime. Observed in the wild: 00:00:00, 00:01:00, 00:02:00 ...
on a 38:58 video, and 02:30/06:30/10:30/13:30/17:30 on a 40:21 one.
"""
import sys
sys.path.insert(0, '/Users/danielstroe/work/content_summary_toolkit')
import fabric_utils as fu

# The shape actually ingested into the vault (commit aae9b6c2), condensed.
INGESTED = """# Overview

- [00:00:00] Toxic people gain power through your reaction.
- [00:01:00] Lower the emotional intensity instead of matching it.

### [00:02:00] Use silence to observe

## [00:03:00]
"""


def test():
    clean, n = fu.strip_fabricated_timestamps(INGESTED)
    assert n == 4, f"removed {n}, want 4"
    assert "[00:" not in clean, f"stamp survived:\n{clean}"

    # Heading and bullet TEXT must survive -- we drop the citation, not the content.
    for keep in ("# Overview", "Toxic people gain power", "### Use silence to observe"):
        assert keep in clean, f"lost content: {keep!r}\n{clean}"
    # A heading whose only content was a stamp leaves no bare marker behind.
    assert not any(l.strip() in {"#", "##", "###", "-", "*"} for l in clean.split("\n")), clean

    # Must NOT eat things that merely look like stamps. A bare "3:16" or a ratio
    # has no brackets-with-three-parts, and fabric has never emitted the (MM:SS) form.
    for safe in ("ratio [7:1]", "verse (3:16)", "at 2:30 today", "scored 10:05 overall"):
        out, k = fu.strip_fabricated_timestamps(safe)
        assert k == 0 and out == safe, f"over-stripped {safe!r} -> {out!r}"

    # Empty / None input must not explode.
    assert fu.strip_fabricated_timestamps("") == ("", 0)
    assert fu.strip_fabricated_timestamps(None) == (None, 0)

    # The guard has to sit in the shared choke point, or only one generator is covered.
    import inspect
    src = inspect.getsource(fu.run_fabric_with_retry)
    assert "strip_fabricated_timestamps" in src, "guard not wired into run_fabric_with_retry"

    print("ok")


test()
