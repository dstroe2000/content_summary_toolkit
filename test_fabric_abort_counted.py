"""Self-check: a fabric abort is counted as a failure. Run: python test_fabric_abort_counted.py

2026-12-12: six entries hit 502 Bad Gateway on every retry, the generator
printed "aborting" and did a bare ``return`` -- which the batch runner read as
success. The summary said ``Errors: 0`` / 100% while six notes were missing.
"""
import contextlib
import inspect
import io
import os
import re
import tempfile

import blog_summary_generator
import content_summary_toolkit as cst
import youtube_summary_generator
from youtube_summary_generator import FABRIC_ERROR

YT = "https://www.youtube.com/watch?v=uK-SFM2mpHk"
BLOG = "https://example.com/post"


def _run_batch(lines):
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
        f.write("\n".join(lines) + "\n")
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            cst.process_batch_file(f.name)
    finally:
        os.unlink(f.name)
    return out.getvalue()


def _count(report, label):
    return int(re.search(rf"^{label}:\s+(\d+)", report, re.M).group(1))


def test_youtube_fabric_abort_is_an_error():
    orig = cst.process_youtube_entry
    cst.process_youtube_entry = lambda entry: FABRIC_ERROR
    try:
        report = _run_batch([f"[A talk]({YT})"])
    finally:
        cst.process_youtube_entry = orig
    assert _count(report, "YouTube processed") == 0
    assert _count(report, "Fabric failures") == 1
    assert _count(report, "Errors") == 1
    assert "FABRIC FAILED" in report


def test_blog_abort_is_an_error():
    orig = cst.process_blog_entry
    cst.process_blog_entry = lambda entry: False
    try:
        report = _run_batch([f"[A post]({BLOG})"])
    finally:
        cst.process_blog_entry = orig
    assert _count(report, "Blog processed") == 0
    assert _count(report, "Errors") == 1


def test_no_abort_path_returns_bare():
    """Every 'aborting' print must be followed by a return that carries a status."""
    for mod in (youtube_summary_generator, blog_summary_generator):
        lines = inspect.getsource(mod).splitlines()
        for i, line in enumerate(lines):
            if "aborting" in line or "!!! TOO LARGE" in line:
                nxt = next(l.strip() for l in lines[i + 1:] if l.strip().startswith("return"))
                assert nxt != "return", (mod.__name__, i + 1, line.strip())


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
