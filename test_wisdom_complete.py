"""Self-check: a looped extract_wisdom output is retried, not written as complete.

A repetition loop exhausts the output budget before RECOMMENDATIONS, so the
note looks fine but has no tail. wisdom_validator makes run_fabric_with_retry
regenerate it; if every attempt loops, the last output is still kept.
"""
import sys
sys.path.insert(0, '/Users/danielstroe/work/content_summary_toolkit')
import fabric_utils as fu

COMPLETE = ("# SUMMARY\nx\n\n# FACTS\n- a\n\n# ONE-SENTENCE TAKEAWAY\nDo it.\n\n"
            "# RECOMMENDATIONS\n- try it\n")
LOOPED = "# SUMMARY\nx\n\n# FACTS\n" + "- the same fact again\n" * 50


def _fake_runs(outputs):
    it = iter(outputs)
    calls = []

    def run(command, verbose=False, timeout=None):
        calls.append(command)
        return True, next(it)
    return run, calls


def test_validator():
    assert fu.wisdom_validator(COMPLETE) == (True, "")
    ok, reason = fu.wisdom_validator(LOOPED)
    assert not ok and "RECOMMENDATIONS" in reason
    # Mentioned in a bullet is not the section.
    assert not fu.wisdom_is_complete("# FACTS\n- see RECOMMENDATIONS below\n")
    # The grounded pattern once dropped the takeaway; that must retry too.
    ok, reason = fu.wisdom_validator(COMPLETE.replace("# ONE-SENTENCE TAKEAWAY\nDo it.\n\n", ""))
    assert not ok and "TAKEAWAY" in reason


def test_retry_recovers_then_keeps_last():
    orig = fu.run_command
    try:
        fu.run_command, calls = _fake_runs([LOOPED, COMPLETE])
        ok, out, _ = fu.run_fabric_with_retry("x", "extract_wisdom",
                                              validate=fu.wisdom_validator)
        assert ok and fu.wisdom_is_complete(out) and len(calls) == 2

        fu.run_command, calls = _fake_runs([LOOPED] * 3)
        ok, out, header = fu.run_fabric_with_retry("x", "extract_wisdom",
                                                   validate=fu.wisdom_validator)
        assert ok and header == "SUMMARY" and len(calls) == 3
        assert not fu.wisdom_is_complete(out)
    finally:
        fu.run_command = orig


if __name__ == "__main__":
    test_validator()
    test_retry_recovers_then_keeps_last()
    print("ok")
