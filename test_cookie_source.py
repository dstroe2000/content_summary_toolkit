"""Cookie source selection: file (default) / browser / none."""
import tempfile
import fabric_utils as f


def run():
    with tempfile.NamedTemporaryFile(suffix=".txt") as jar:
        f.YTDLP_COOKIES_FILE = jar.name
        f.YTDLP_COOKIES_SOURCE = "file"
        assert f.ytdlp_cookie_opts() == {"cookiefile": jar.name}
        assert f.ytdlp_cookie_cli() == f"--cookies {jar.name}"

    f.YTDLP_COOKIES_FILE = "/nonexistent/cookies.txt"   # missing file -> anonymous
    assert f.ytdlp_cookie_opts() == {} and f.ytdlp_cookie_cli() == ""

    f.YTDLP_COOKIES_SOURCE, f.YTDLP_COOKIES_BROWSER = "browser", "chrome"
    assert f.ytdlp_cookie_opts() == {"cookiesfrombrowser": ("chrome",)}
    assert f.ytdlp_cookie_cli() == "--cookies-from-browser chrome"

    f.YTDLP_COOKIES_SOURCE = "none"
    assert f.ytdlp_cookie_opts() == {} and f.ytdlp_cookie_cli() == ""

    f.YTDLP_COOKIES_SOURCE = "bogus"
    try:
        f.ytdlp_cookie_cli()
        raise AssertionError("bogus source accepted")
    except ValueError:
        pass
    print("ok")


if __name__ == "__main__":
    run()
