"""Self-check for transcript fetching. Run: python test_fetch_transcript.py

Offline by default (SRT parsing only). Pass --live to also hit YouTube.
"""
import os
import shlex
import subprocess
import sys
import time
from fabric_utils import (
    CHARS_PER_TOKEN,
    FABRIC_TIMEOUT,
    FABRIC_TIMEOUT_MAX,
    FabricTimeout,
    _fabric_env,
    _overlap_words,
    _srt_to_timestamped,
    fetch_transcript,
    MAX_INPUT_TOKENS,
    context_check,
    read_stripped,
    run_command,
    run_fabric_with_retry,
    stripped_input,
    timeout_for,
)

SRT = """1
00:00:00,080 --> 00:00:02,000
Well guys, semiconductor stocks

2
00:00:02,000 --> 00:00:04,120
Well guys, semiconductor stocks
completely crashed this week

3
00:01:05,500 --> 00:01:07,000
<c.colorE5E5E5>and investors are</c> wondering
"""


def test_srt_to_timestamped():
    lines = _srt_to_timestamped(SRT)
    assert lines == [
        "[00:00:00] Well guys, semiconductor stocks",
        "[00:00:02] completely crashed this week",
        "[00:01:05] and investors are wondering",
    ], lines
    assert _srt_to_timestamped("") == []


ROLLING_SRT = """1
00:00:02,000 --> 00:00:04,000
If you're coding with Cloud or CodeX

2
00:00:04,000 --> 00:00:06,000
If you're coding with Cloud or CodeX today, there's a new paradigm

3
00:00:06,000 --> 00:00:08,000
today, there's a new paradigm you're going to love
"""


def test_rolling_captions_are_merged_not_duplicated():
    """A cue repeating the previous cue's TAIL, not the whole previous cue.

    Trimming only exact duplicates leaves such a transcript at double length,
    and lets "paradigm" read as two separate mentions to a keyword search.
    """
    lines = _srt_to_timestamped(ROLLING_SRT)
    assert lines == [
        "[00:00:02] If you're coding with Cloud or CodeX",
        "[00:00:04] today, there's a new paradigm",
        "[00:00:06] you're going to love",
    ], lines
    # word-level: a shared trailing "a" must not eat the next cue's "and"
    assert _overlap_words("this is a", "and then") == 0


def test_timeout_raises_without_retrying():
    """A stalled pattern must abort at once, not burn max_attempts x timeout."""
    started = time.time()
    try:
        run_fabric_with_retry("sleep 30", "fake_pattern", timeout=1)
    except FabricTimeout as e:
        elapsed = time.time() - started
        assert e.pattern_label == "fake_pattern", e.pattern_label
        assert e.limit == 1, e.limit
        assert elapsed < 3, f"retried instead of failing fast: {elapsed:.1f}s"
    else:
        raise AssertionError("expected FabricTimeout")


def test_timeout_kills_the_whole_pipeline():
    """No pipe stage may outlive the timeout -- an orphan holds the backend."""
    import os
    import subprocess
    marker = "/tmp/_orphan_check.pid"
    if os.path.exists(marker):
        os.remove(marker)
    # Second stage of the pipe: the one subprocess.run(timeout=) used to orphan.
    ok, _ = run_command(f"echo x | (echo $$ > {marker}; sleep 30)", timeout=1)
    assert not ok
    with open(marker) as f:
        pid = int(f.read().strip())
    os.remove(marker)
    alive = subprocess.run(["ps", "-p", str(pid)],
                           capture_output=True).returncode == 0
    assert not alive, f"pid {pid} survived the timeout"


def test_default_timeout_comes_from_fabric_env():
    """FABRIC_TIMEOUT lives in fabric's .env; the toolkit must honour it."""
    path = "/tmp/_fabric_env_check"
    with open(path, "w") as f:
        f.write("# comment\nDEFAULT_MODEL=x\nFABRIC_TIMEOUT=1200\n")
    assert _fabric_env("FABRIC_TIMEOUT", path) == "1200"
    assert _fabric_env("MISSING", path) is None
    assert _fabric_env("FABRIC_TIMEOUT", "/nonexistent") is None
    os.remove(path)
    expected = int(os.environ.get("FABRIC_TIMEOUT")
                   or _fabric_env("FABRIC_TIMEOUT") or 420)
    assert FABRIC_TIMEOUT == expected, (FABRIC_TIMEOUT, expected)


def test_timeout_scales_with_input_size():
    """The 375 KB transcript that blew the flat 420s must now get more room."""
    path = "/tmp/_timeout_scale_check.txt"
    with open(path, "w") as f:
        f.write("x" * 10 * 1024)          # 10 KB -- below the floor
    assert timeout_for(path) == FABRIC_TIMEOUT, timeout_for(path)
    with open(path, "w") as f:
        f.write("x" * 375 * 1024)         # the transcript from the failing run
    assert timeout_for(path) == max(FABRIC_TIMEOUT, 750), timeout_for(path)
    with open(path, "w") as f:
        f.write("x" * 4000 * 1024)        # absurd input stays capped
    assert timeout_for(path) == FABRIC_TIMEOUT_MAX, timeout_for(path)
    os.remove(path)
    # A missing file must not crash the caller before fabric even runs.
    assert timeout_for(path) == FABRIC_TIMEOUT


def test_strip_removes_timing_noise_and_nothing_else():
    """What we measure must be exactly what gets piped to fabric."""
    path = "/tmp/_strip_check.srt"
    with open(path, "w") as f:
        f.write("1\n00:00:00,080 --> 00:00:02,000\nsemiconductor stocks\n\n"
                "[00:01:05] and investors are wondering\n"
                "a line mentioning 2026 survives\n")
    text = read_stripped(path)
    assert "-->" not in text, text
    assert "00:00:00,080" not in text, text
    assert "semiconductor stocks" in text, text
    assert "and investors are wondering" in text, text
    assert "[00:01:05]" not in text, text
    assert "a line mentioning 2026 survives" in text, text
    # The pipe command must feed that same text, not the raw file.
    with stripped_input(path) as cmd:
        piped = subprocess.run(cmd, shell=True, capture_output=True,
                               text=True).stdout
        assert piped == text, repr(piped)
        tmp = shlex.split(cmd)[1]
    assert not os.path.exists(tmp), "temp input leaked"
    os.remove(path)


def test_oversized_input_is_rejected_not_truncated():
    """Silent backend truncation is the failure this guard exists to prevent."""
    path = "/tmp/_oversize_check.txt"
    with open(path, "w") as f:
        f.write("word " * int(MAX_INPUT_TOKENS * CHARS_PER_TOKEN / 5) * 2)
    fits, tokens = context_check(path)
    assert not fits, tokens
    assert tokens > MAX_INPUT_TOKENS, tokens
    with open(path, "w") as f:
        f.write("[00:00:01] short transcript\n")
    fits, tokens = context_check(path)
    assert fits and tokens < 20, (fits, tokens)
    os.remove(path)


def test_timeout_is_reportable_without_enrichment():
    """The batch reporter formats these fields; unset ones killed the run."""
    e = FabricTimeout("extract_wisdom", 420, 421.0)
    assert e.transcript_kb == 0.0, e.transcript_kb
    assert e.title == "", e.title
    # Exactly the interpolation content_summary_toolkit does per timeout.
    line = (f"TIMEOUT ({e.pattern_label}, {e.elapsed:.0f}s, "
            f"{e.transcript_kb:.0f} KB) - {e.title}")
    assert line == "TIMEOUT (extract_wisdom, 421s, 0 KB) - ", line
    enriched = FabricTimeout("summarize", 420, 500.0, "Some Video", 229.4)
    assert (enriched.title, round(enriched.transcript_kb)) == ("Some Video", 229)


def test_cookie_failure_falls_back_to_anonymous_fetch():
    """PO-token gate: cookies yield no .srt, the anonymous retry must save the run.

    Observed 2026-08-17: YouTube began refusing auto-captions on the
    cookie-authenticated path ("missing subtitles languages because a PO token
    was not provided"), failing 17/18 of a batch. Anonymous fetch still worked.
    """
    import fabric_utils

    calls = []

    def fake_run_command(cmd, timeout=None):
        calls.append(cmd)
        # First call carries cookies and writes nothing; second is anonymous.
        if "--cookies-from-browser" not in cmd:
            tmpdir = shlex.split(cmd.split(" -o ")[1])[0].rsplit("/", 1)[0]
            with open(os.path.join(tmpdir, "s.en.srt"), "w") as f:
                # Padded past the 200-char "[NO SPEECH]" floor, else the track
                # reads as an empty ASR stub and the fallback looks broken.
                f.write(SRT + "".join(
                    f"\n{i}\n00:02:{i:02d},000 --> 00:02:{i + 1:02d},000\n"
                    f"and here is more of the actual spoken transcript body, part {i}\n"
                    for i in range(4, 9)))
        return True, ""

    real = fabric_utils.run_command
    real_source = fabric_utils.YTDLP_COOKIES_SOURCE
    fabric_utils.run_command = fake_run_command
    # The fake keys on --cookies-from-browser; pin the source so the default
    # ("file", when ~/.config/yt-dlp/cookies.txt exists) doesn't bypass it.
    fabric_utils.YTDLP_COOKIES_SOURCE = "browser"
    dest = "/tmp/_transcript_fallback_check.txt"
    if os.path.exists(dest):
        os.remove(dest)
    try:
        ok, reason = fabric_utils.fetch_transcript("https://www.youtube.com/watch?v=X", dest)
    finally:
        fabric_utils.run_command = real
        fabric_utils.YTDLP_COOKIES_SOURCE = real_source

    assert ok, f"fallback did not recover the fetch: {reason}"
    assert len(calls) == 2, f"expected cookie attempt then anonymous retry, got {len(calls)}"
    assert "--cookies-from-browser" in calls[0], "first attempt should use cookies"
    assert "--cookies-from-browser" not in calls[1], "retry should be anonymous"
    with open(dest) as f:
        assert f.readline().startswith("[00:00:"), "fallback wrote no timestamped transcript"
    os.remove(dest)


def test_no_captions_falls_back_to_asr():
    """Every caption client comes back empty -> parakeet transcribes the audio."""
    import fabric_utils

    calls = []

    def fake_run_command(cmd, timeout=None):
        calls.append(cmd)
        if "-f bestaudio" in cmd:
            tmpdir = shlex.split(cmd.split(" -o ")[1])[0].rsplit("/", 1)[0]
            open(os.path.join(tmpdir, "a.webm"), "w").close()
        elif cmd.startswith("parakeet-mlx"):
            tmpdir = shlex.split(cmd.split("--output-dir ")[1])[0]
            with open(os.path.join(tmpdir, "s.asr.srt"), "w") as f:
                f.write("".join(
                    f"{i}\n00:00:{i:02d},000 --> 00:00:{i + 1:02d},000\n"
                    f"spoken words transcribed locally from the audio track, part {i}\n\n"
                    for i in range(1, 6)))
        return True, ""

    real, real_which = fabric_utils.run_command, fabric_utils.shutil.which
    real_ready = fabric_utils._nemotron_ready
    fabric_utils.run_command = fake_run_command
    fabric_utils.shutil.which = lambda name: "/bin/" + name
    fabric_utils._nemotron_ready = lambda: False   # no mlx-audio venv -> parakeet
    dest = "/tmp/_transcript_asr_check.txt"
    if os.path.exists(dest):
        os.remove(dest)
    try:
        ok, reason = fabric_utils.fetch_transcript("https://www.youtube.com/watch?v=X", dest)
    finally:
        fabric_utils.run_command, fabric_utils.shutil.which = real, real_which
        fabric_utils._nemotron_ready = real_ready

    assert ok, f"ASR fallback did not recover the fetch: {reason}"
    assert calls[-1].startswith("parakeet-mlx"), calls
    with open(dest) as f:
        assert f.readline().startswith("[00:00:01] spoken words"), "ASR srt not converted"
    os.remove(dest)


def test_empty_cookie_audio_falls_back_to_anonymous_download():
    """Ended livestream (L5PUk8Q6HRE, 2026-11-23): the cookie'd session gets a
    0-fragment DASH manifest -> "The downloaded file is empty"; the anonymous
    session gets the full 62 MB. The audio rung must retry without cookies."""
    import fabric_utils

    calls = []

    def fake_run_command(cmd, timeout=None):
        calls.append(cmd)
        if "-f bestaudio" in cmd:
            if "--cookies" in cmd:
                return False, "ERROR: The downloaded file is empty"
            tmpdir = shlex.split(cmd.split(" -o ")[1])[0].rsplit("/", 1)[0]
            open(os.path.join(tmpdir, "a.m4a"), "w").close()
        elif cmd.startswith("parakeet-mlx"):
            tmpdir = shlex.split(cmd.split("--output-dir ")[1])[0]
            with open(os.path.join(tmpdir, "s.asr.srt"), "w") as f:
                f.write("".join(
                    f"{i}\n00:00:{i:02d},000 --> 00:00:{i + 1:02d},000\n"
                    f"spoken words transcribed from the anonymous audio, part {i}\n\n"
                    for i in range(1, 6)))
        return True, ""

    real, real_which = fabric_utils.run_command, fabric_utils.shutil.which
    real_ready, real_cli = fabric_utils._nemotron_ready, fabric_utils.ytdlp_cookie_cli
    fabric_utils.run_command = fake_run_command
    fabric_utils.shutil.which = lambda name: "/bin/" + name
    fabric_utils._nemotron_ready = lambda: False
    fabric_utils.ytdlp_cookie_cli = lambda: "--cookies /x/cookies.txt"
    dest = "/tmp/_transcript_anon_audio_check.txt"
    if os.path.exists(dest):
        os.remove(dest)
    try:
        ok, reason = fabric_utils.fetch_transcript("https://www.youtube.com/watch?v=X", dest)
    finally:
        fabric_utils.run_command, fabric_utils.shutil.which = real, real_which
        fabric_utils._nemotron_ready, fabric_utils.ytdlp_cookie_cli = real_ready, real_cli

    assert ok, f"anonymous audio retry did not recover the fetch: {reason}"
    audio_calls = [c for c in calls if "-f bestaudio" in c]
    assert len(audio_calls) == 2 and "--cookies" not in audio_calls[1], audio_calls
    assert calls[-1].startswith("parakeet-mlx"), calls
    os.remove(dest)


def test_qwen_repetition_loop_falls_back_to_nemotron():
    """L5PUk8Q6HRE (2026-11-23): Qwen exited 0 on a 66-min livestream with 1,875
    cues of "oh, oh, oh" and fabric summarized the loop. A transcript one token
    dominates is a failed decode -> discard it and run Nemotron."""
    import fabric_utils

    calls = []

    def fake_run_command(cmd, timeout=None):
        calls.append(cmd)
        if "-f bestaudio" in cmd:
            tmpdir = shlex.split(cmd.split(" -o ")[1])[0].rsplit("/", 1)[0]
            open(os.path.join(tmpdir, "a.m4a"), "w").close()
        elif "qwen_srt.py" in cmd or "nemotron_srt.py" in cmd:
            tmpdir = shlex.split(cmd.split("--out-dir ")[1])[0]
            text = ("oh, " * 15 if "qwen_srt.py" in cmd
                    else "today we build a project tracker with Grok Bot, step {i}")
            with open(os.path.join(tmpdir, "s.asr.srt"), "w") as f:
                f.write("".join(
                    f"{i}\n00:00:{i:02d},000 --> 00:00:{i + 1:02d},000\n{text.format(i=i)}\n\n"
                    for i in range(1, 40)))
        elif "--probe" in cmd:
            return True, '{"verdict": "single"}'
        return True, ""

    real, real_ready = fabric_utils.run_command, fabric_utils._nemotron_ready
    fabric_utils.run_command = fake_run_command
    fabric_utils._nemotron_ready = lambda: True
    dest = "/tmp/_transcript_qwen_loop_check.txt"
    if os.path.exists(dest):
        os.remove(dest)
    try:
        ok, reason = fabric_utils.fetch_transcript("https://www.youtube.com/watch?v=X", dest)
    finally:
        fabric_utils.run_command, fabric_utils._nemotron_ready = real, real_ready

    assert ok, f"Nemotron did not replace the looped Qwen transcript: {reason}"
    assert any("nemotron_srt.py" in c for c in calls), calls
    with open(dest) as f:
        body = f.read()
    assert "oh, oh" not in body and "project tracker" in body, body[:200]
    os.remove(dest)


def test_no_captions_nemotron_diarizes_conversations():
    """No captions + mlx-audio venv -> Nemotron ASR, and a 2-voice probe makes
    the speaker-labelled srt the transcript fabric sees."""
    import fabric_utils

    calls = []

    def srt(path, label):
        with open(path, "w") as f:
            f.write("".join(
                f"{i}\n00:00:{i:02d},000 --> 00:00:{i + 1:02d},000\n"
                f"{label}spoken words transcribed locally from the audio, part {i}\n\n"
                for i in range(1, 6)))

    def fake_run_command(cmd, timeout=None):
        calls.append(cmd)
        if "-f bestaudio" in cmd:
            tmpdir = shlex.split(cmd.split(" -o ")[1])[0].rsplit("/", 1)[0]
            open(os.path.join(tmpdir, "a.webm"), "w").close()
        elif "nemotron_srt.py" in cmd:
            tmpdir = shlex.split(cmd.split("--out-dir ")[1])[0]
            open(os.path.join(tmpdir, "s.asr.wav"), "w").close()
            srt(os.path.join(tmpdir, "s.asr.srt"), "")
        elif "--probe" in cmd:
            return True, '{\n "verdict": "multi",\n "speakers": 2\n}'
        elif "diarize_srt.py" in cmd:
            srt(shlex.split(cmd.split("--out ")[1])[0], "[SPEAKER_01] ")
        return True, ""

    real, real_ready = fabric_utils.run_command, fabric_utils._nemotron_ready
    fabric_utils.run_command = fake_run_command
    fabric_utils._nemotron_ready = lambda: True
    dest = "/tmp/_transcript_nemotron_check.txt"
    try:
        ok, reason = fabric_utils.fetch_transcript("https://www.youtube.com/watch?v=X", dest)
    finally:
        fabric_utils.run_command, fabric_utils._nemotron_ready = real, real_ready

    assert ok, f"Nemotron fallback did not recover the fetch: {reason}"
    assert not any(c.startswith("parakeet-mlx") for c in calls), calls
    qwen = next(i for i, c in enumerate(calls) if "qwen_srt.py" in c)
    nemo = next(i for i, c in enumerate(calls) if "nemotron_srt.py" in c)
    assert qwen < nemo, calls
    with open(dest) as f:
        assert f.readline().startswith("[00:00:01] [SPEAKER_01] spoken"), "labelled srt not chosen"
    os.remove(dest)


def test_live():
    ok, reason = fetch_transcript(
        "https://www.youtube.com/watch?v=Oz4p0ESLJV0", "/tmp/_transcript_check.txt")
    assert ok, f"fetch failed: {reason}"
    with open("/tmp/_transcript_check.txt") as f:
        head = f.readline()
    assert head.startswith("[00:00:"), head


if __name__ == "__main__":
    test_srt_to_timestamped()
    test_rolling_captions_are_merged_not_duplicated()
    print("srt parsing OK")
    test_timeout_raises_without_retrying()
    test_timeout_kills_the_whole_pipeline()
    test_default_timeout_comes_from_fabric_env()
    test_timeout_scales_with_input_size()
    test_strip_removes_timing_noise_and_nothing_else()
    test_oversized_input_is_rejected_not_truncated()
    test_timeout_is_reportable_without_enrichment()
    print("timeout handling OK")
    test_cookie_failure_falls_back_to_anonymous_fetch()
    print("cookie fallback OK")
    test_no_captions_falls_back_to_asr()
    test_empty_cookie_audio_falls_back_to_anonymous_download()
    test_qwen_repetition_loop_falls_back_to_nemotron()
    test_no_captions_nemotron_diarizes_conversations()
    print("ASR fallback OK")
    if "--live" in sys.argv:
        test_live()
        print("live fetch OK")
