"""Self-check: extract_wisdom's REFERENCES is generated second but filed after FACTS.

The pattern asks for REFERENCES right after SUMMARY (in last-list position the
model stopped early or looped -- see restore_references_position). Notes keep
the old reading order, so the section is moved back after generation.
"""
import sys
sys.path.insert(0, '/Users/danielstroe/work/content_summary_toolkit')
import fabric_utils as fu

GENERATED = """# SUMMARY
Two hosts discuss loops.

# REFERENCES
- Ralph — an agent loop pattern named in the talk

# IDEAS
- one

# FACTS
- a fact

# ONE-SENTENCE TAKEAWAY
Loops win.

# RECOMMENDATIONS
- try it
"""


def heads(text):
    return [l[2:] for l in text.splitlines() if l.startswith("# ")]


def test_references_moved_after_facts():
    out = fu.restore_references_position(GENERATED)
    assert heads(out) == ["SUMMARY", "IDEAS", "FACTS", "REFERENCES",
                          "ONE-SENTENCE TAKEAWAY", "RECOMMENDATIONS"], heads(out)
    assert sorted(out.split()) == sorted(GENERATED.split()), "content changed"
    assert fu.restore_references_position(out) == out, "not idempotent"


def test_early_stop_without_trailing_newline():
    # model stopped right after FACTS, no final newline: the heading must not
    # be glued onto the last fact ("...a fact# REFERENCES").
    cut = GENERATED.split("# ONE-SENTENCE")[0].rstrip("\n")
    out = fu.restore_references_position(cut)
    assert heads(out) == ["SUMMARY", "IDEAS", "FACTS", "REFERENCES"], heads(out)
    assert "fact# REFERENCES" not in out


def test_old_order_and_other_patterns_untouched():
    old = fu.restore_references_position(GENERATED)
    assert fu.restore_references_position(old) == old
    other = "# ONE SENTENCE SUMMARY:\nx\n\n# MAIN POINTS:\n- y\n"
    assert fu.restore_references_position(other) == other


if __name__ == "__main__":
    test_references_moved_after_facts()
    test_early_stop_without_trailing_newline()
    test_old_order_and_other_patterns_untouched()
    print("references order OK")
