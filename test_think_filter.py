"""Self-check: orphan </think> traces must not survive filter_think_sections."""
from fabric_utils import filter_think_sections, promote_pseudo_header

# Well-formed pair still stripped.
assert filter_think_sections("<think>noise</think>\n# TITLE\nbody") == "# TITLE\nbody"

# Orphan close tag: reasoning trace in plain text, no opener (sglang/escha-w2-moe).
raw = "Here's a thinking process:\n" + "\n".join(f"  step {i}" for i in range(200)) \
      + "\n</think>\n\nONE SENTENCE SUMMARY:\nA sentence.\n\nMAIN POINTS:\n1. x"
clean = filter_think_sections(raw)
assert clean.startswith("ONE SENTENCE SUMMARY:"), clean[:80]

# ...and the header is now inside promote_pseudo_header's 5-line window.
patched, header = promote_pseudo_header(clean)
assert header == "ONE SENTENCE SUMMARY", header
assert patched.startswith("# ONE SENTENCE SUMMARY:"), patched[:60]

# No think tags at all: unchanged.
assert filter_think_sections("# TITLE\nbody") == "# TITLE\nbody"

print("ok")
