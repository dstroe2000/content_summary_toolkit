"""
Batch Processor for YouTube and Blog Entry Summaries

This module processes batch files containing multiple entries and routes them to
the appropriate generator (YouTube or blog) based on entry type.

Entry Types:
    - YouTube entries: [title](youtube-url) → routed to process_youtube_entry()
    - Blog entries: [title](blog-url) → routed to process_blog_entry()
    - Bare URLs (no [title] wrapper) → routed by domain; the generator fetches
      the title itself (yt-dlp for YouTube, the page's og:title for blogs)
    - Empty lines → skipped
    - Markdown headers (lines starting with #) → skipped
    - Commentary (lines starting with \\#) → skipped
    - Separators (lines with ---) → skipped

External Dependencies:
    - youtube_summary_generator: Provides process_youtube_entry() function
    - blog_summary_generator: Provides process_blog_entry() function

Example:
    python content_summary_toolkit.py batch_entries.txt
    python content_summary_toolkit.py batch_entries.txt --cookies browser
    python content_summary_toolkit.py batch_entries.txt --cookies-file /tmp/c.txt
"""

import sys
import re
import os
import time
from youtube_summary_generator import (
    process_youtube_entry,
    FABRIC_ERROR,
    INCOMPLETE,
    LIVE_SKIP,
    OVERSIZED_ERROR,
    SUBTITLE_ERROR,
)
from fabric_utils import FabricTimeout
from blog_summary_generator import process_blog_entry

# A line that is nothing but a URL: no title, so the generator fetches one.
BARE_URL_RE = re.compile(r'^https?://\S+$')


def _classify_entry(line):
    """
    Classify a batch file line into entry type.

    Classifies lines into one of the following categories:
    - SKIP: Empty lines, markdown headers (#), commentary (\\#), or separators (---)
    - YOUTUBE: Markdown-formatted YouTube URL entries
    - BLOG: Markdown-formatted non-YouTube URL entries
    - INVALID: Lines that don't match any expected format

    A bare URL line is accepted with title=None; the generator fetches the
    title from the source and names the note with it.

    Args:
        line (str): Single line from batch file

    Returns:
        tuple: (entry_type, title, url) where:
            - entry_type (str): One of 'SKIP', 'YOUTUBE', 'BLOG', 'INVALID'
            - title (str or None): Extracted title from [title] or None
            - url (str or None): Extracted URL from (url) or None

    Examples:
        >>> _classify_entry("")
        ('SKIP', None, None)

        >>> _classify_entry("# Section Header")
        ('SKIP', None, None)

        >>> _classify_entry("---")
        ('SKIP', None, None)

        >>> _classify_entry("[Video](https://youtube.com/watch?v=123)")
        ('YOUTUBE', 'Video', 'https://youtube.com/watch?v=123')

        >>> _classify_entry("[Article](https://example.com/article)")
        ('BLOG', 'Article', 'https://example.com/article')

        >>> _classify_entry("https://www.youtube.com/watch?v=yC9cd3gKaIc")
        ('YOUTUBE', None, 'https://www.youtube.com/watch?v=yC9cd3gKaIc')
    """
    stripped = line.strip()

    # Skip conditions: empty lines, markdown headers, commentary, or separators
    if not stripped or stripped.startswith('#') or stripped.startswith('\\#') or stripped == '---':
        return ('SKIP', None, None)

    # Parse markdown format [title](url), or accept a bare URL and let the
    # generator fetch the title from the source (yt-dlp / the page's og:title).
    match = re.match(r'\[([^\]]+)\]\(([^)]+)\)', stripped)
    if match:
        title = match.group(1).strip()
        url = match.group(2).strip()
    elif BARE_URL_RE.match(stripped):
        title = None
        url = stripped
    else:
        return ('INVALID', None, None)

    # Classify by URL domain
    if 'youtube.com' in url or 'youtu.be' in url:
        return ('YOUTUBE', title, url)
    else:
        return ('BLOG', title, url)


def _process_youtube(entry):
    """
    Process a YouTube entry by calling process_youtube_entry() function.

    Calls the YouTube summary generator function directly to process the entry.

    Args:
        entry (str): Markdown-formatted entry "[title](youtube-url)"

    Returns:
        str | FabricTimeout: 'ok' on success, INCOMPLETE if the note was written
        but extract_wisdom stayed truncated, LIVE_SKIP for a live/upcoming
        stream, SUBTITLE_ERROR if the transcript couldn't be fetched, OVERSIZED_ERROR if it does not fit the model's
        context window, the FabricTimeout instance if a pattern stalled (it
        carries pattern/elapsed/transcript size for reporting), 'error' for any
        other failure.

    Side Effects:
        - Calls process_youtube_entry() which prints output and creates files
        - Prints errors to stdout if processing fails
    """
    try:
        result = process_youtube_entry(entry)
        if result in (SUBTITLE_ERROR, OVERSIZED_ERROR, LIVE_SKIP, INCOMPLETE, FABRIC_ERROR):
            return result
        if result == 'error':   # e.g. bare URL whose title could not be fetched
            return 'error'
        return 'ok'
    except FabricTimeout as e:
        return e
    except Exception as e:
        print(f"  Error: Exception processing YouTube entry: {e}")
        return 'error'


def _process_blog(entry):
    """
    Process a blog entry by calling process_blog_entry() function.

    Calls the blog summary generator function directly to process the entry.

    Args:
        entry (str): Markdown-formatted entry "[title](blog-url)"

    Returns:
        bool: True if processing succeeded, False otherwise

    Side Effects:
        - Calls process_blog_entry() which prints output and creates files
        - Prints errors to stdout if processing fails
    """
    try:
        # Explicit False means the entry was rejected (e.g. bare URL with an
        # unfetchable title); any other return keeps the legacy "no news is
        # good news" contract.
        return process_blog_entry(entry) is not False
    except Exception as e:
        print(f"  Error: Exception processing blog entry: {e}")
        return False


def _print_summary_report(stats, elapsed_time):
    """
    Print a summary report of batch processing statistics.

    Args:
        stats (dict): Dictionary containing processing statistics with keys:
            - total (int): Total lines processed
            - processed_youtube (int): Successfully processed YouTube entries
            - processed_blog (int): Successfully processed blog entries
            - skipped (int): Skipped lines (empty, headers, commentary)
            - invalid (int): Invalid format lines
            - subtitle_errors (int): Entries aborted because no transcript could be fetched
            - oversized_errors (int): Entries whose transcript exceeds the model context window
            - timeout_errors (int): Entries aborted because a fabric pattern exceeded FABRIC_TIMEOUT
            - live_skips (int): Live or upcoming streams, skipped until they end
            - incomplete (list): Notes written with a truncated extract_wisdom section
            - errors (list): List of error messages
        elapsed_time (float): Total time taken for batch processing in seconds

    Side Effects:
        Prints formatted summary report to stdout
    """
    print("\n" + "=" * 50)
    print("Batch Processing Summary")
    print("=" * 50)
    print(f"Total lines:           {stats['total']}")
    print(f"YouTube processed:     {stats['processed_youtube']}")
    print(f"Blog processed:        {stats['processed_blog']}")
    print(f"Skipped:              {stats['skipped']}")
    print(f"Invalid format:       {stats['invalid']}")
    print(f"Subtitle errors:      {stats.get('subtitle_errors', 0)}")
    print(f"Oversized inputs:     {stats.get('oversized_errors', 0)}")
    print(f"Timeout errors:       {stats.get('timeout_errors', 0)}")
    print(f"Fabric failures:      {stats.get('fabric_errors', 0)}")
    print(f"Live streams:         {stats.get('live_skips', 0)}")
    print(f"Incomplete notes:     {len(stats.get('incomplete', []))}")
    print(f"Errors:               {len(stats['errors'])}")

    # Calculate success rate
    total_attempted = stats['processed_youtube'] + stats['processed_blog'] + len(stats['errors'])
    if total_attempted > 0:
        success_count = stats['processed_youtube'] + stats['processed_blog']
        success_rate = (success_count / total_attempted) * 100
        print(f"Success rate:         {success_rate:.1f}%")

    # Format and display elapsed time
    if elapsed_time < 60:
        time_str = f"{elapsed_time:.2f} seconds"
    elif elapsed_time < 3600:
        minutes = int(elapsed_time // 60)
        seconds = elapsed_time % 60
        time_str = f"{minutes} min {seconds:.2f} sec"
    else:
        hours = int(elapsed_time // 3600)
        minutes = int((elapsed_time % 3600) // 60)
        seconds = elapsed_time % 60
        time_str = f"{hours} hr {minutes} min {seconds:.2f} sec"

    print(f"Total time:           {time_str}")

    # Print errors if any
    if stats['errors']:
        print("\nErrors encountered:")
        for error in stats['errors']:
            print(f"  - {error}")

    if stats.get('incomplete'):
        print("\nWritten but truncated (regenerate these):")
        for line in stats['incomplete']:
            print(f"  - {line}")

    print("=" * 50)


def process_batch_file(batch_file_path):
    """
    Main batch processing orchestrator.

    Processes a batch file line-by-line, classifying each entry and routing it
    to the appropriate generator. Continues processing even if individual entries
    fail, collecting all errors for final reporting.

    Pipeline:
    1. Validate batch file exists and is readable
    2. Initialize statistics counters
    3. Process each line:
       - Classify entry type (SKIP, YOUTUBE, BLOG, INVALID)
       - Route to appropriate generator function (direct call)
       - Collect results and errors
    4. Print summary report with statistics

    Args:
        batch_file_path (str): Path to batch file containing entries to process

    Returns:
        bool: True if batch file was processed (may have individual entry errors),
              False if batch file couldn't be read

    Side Effects:
        - Prints progress messages during processing
        - Calls generator functions which create output files
        - Prints final summary report

    Example:
        success = process_batch_file("entries.txt")
        if not success:
            print("Failed to process batch file")
    """
    print(f"Processing batch file: {batch_file_path}\n")

    # Record start time
    start_time = time.time()

    # Initialize statistics tracking
    stats = {
        'total': 0,
        'processed_youtube': 0,
        'processed_blog': 0,
        'skipped': 0,
        'invalid': 0,
        'subtitle_errors': 0,
        'oversized_errors': 0,
        'timeout_errors': 0,
        'fabric_errors': 0,
        'live_skips': 0,
        'incomplete': [],
        'errors': []
    }

    try:
        with open(batch_file_path, 'r', encoding='utf-8') as f:
            for line_num, line in enumerate(f, 1):
                stats['total'] += 1
                entry_type, title, url = _classify_entry(line)

                if entry_type == 'SKIP':
                    stats['skipped'] += 1
                    # Silent skip - no output for cleaner logs

                elif entry_type == 'INVALID':
                    stats['invalid'] += 1
                    error_msg = f"Line {line_num}: Invalid format - {line.strip()[:50]}"
                    stats['errors'].append(error_msg)
                    print(f"Line {line_num}: Skipping - Invalid format")

                elif entry_type == 'YOUTUBE':
                    # No title on a bare-URL line: pass the URL through as-is
                    # so the generator names the note from yt-dlp metadata.
                    entry = f"[{title}]({url})" if title else url
                    print(f"Line {line_num}: Processing YouTube - \"{title or url}\"")
                    result = _process_youtube(entry)
                    if result == 'ok':
                        stats['processed_youtube'] += 1
                    elif result == INCOMPLETE:
                        # The note exists, so it counts as processed, but it
                        # needs a regeneration -- list it in the summary.
                        stats['processed_youtube'] += 1
                        stats['incomplete'].append(
                            f"Line {line_num}: INCOMPLETE (no RECOMMENDATIONS) - {title or url}")
                    elif result == LIVE_SKIP:
                        stats['live_skips'] += 1
                        stats['errors'].append(
                            f"Line {line_num}: LIVE STREAM (retry after it ends) - {title or url}")
                    elif result == SUBTITLE_ERROR:
                        stats['subtitle_errors'] += 1
                        error_msg = f"Line {line_num}: SUBTITLE ERROR - {title or url}"
                        stats['errors'].append(error_msg)
                        print(f"  Subtitle errors so far: {stats['subtitle_errors']}")
                    elif result == OVERSIZED_ERROR:
                        stats['oversized_errors'] += 1
                        error_msg = f"Line {line_num}: TOO LARGE (context window) - {title or url}"
                        stats['errors'].append(error_msg)
                        print(f"  Oversized inputs so far: {stats['oversized_errors']}")
                    elif result == FABRIC_ERROR:
                        stats['fabric_errors'] += 1
                        stats['errors'].append(
                            f"Line {line_num}: FABRIC FAILED (all retries, no note written) - {title or url}")
                    elif isinstance(result, FabricTimeout):
                        stats['timeout_errors'] += 1
                        error_msg = (
                            f"Line {line_num}: TIMEOUT ({result.pattern_label}, "
                            f"{result.elapsed:.0f}s, {result.transcript_kb:.0f} KB) - {title or url}"
                        )
                        stats['errors'].append(error_msg)
                        print(f"  Timeout errors so far: {stats['timeout_errors']}")
                    else:
                        error_msg = f"Line {line_num}: YouTube processing failed - {title or url}"
                        stats['errors'].append(error_msg)

                elif entry_type == 'BLOG':
                    # Same as YouTube: bare URL goes through untouched and the
                    # generator reads the title off the page.
                    entry = f"[{title}]({url})" if title else url
                    print(f"Line {line_num}: Processing Blog - \"{title or url}\"")
                    success = _process_blog(entry)
                    if success:
                        stats['processed_blog'] += 1
                    else:
                        error_msg = f"Line {line_num}: Blog processing failed - {title or url}"
                        stats['errors'].append(error_msg)

    except FileNotFoundError:
        print(f"Error: Batch file not found: {batch_file_path}")
        return False
    except PermissionError:
        print(f"Error: Permission denied reading batch file: {batch_file_path}")
        return False
    except Exception as e:
        print(f"Error reading batch file: {e}")
        return False

    # Calculate elapsed time
    elapsed_time = time.time() - start_time

    # Print summary report
    _print_summary_report(stats, elapsed_time)

    return True


if __name__ == "__main__":
    """
    Main entry point for the batch processor script.

    Usage:
        python fabric_backlog.py <batch_file>

    Example:
        python fabric_backlog.py batch_entries.txt

    The script expects exactly one command-line argument: the path to a batch file
    containing entries to process. Each line in the batch file should be one of:
    - [title](youtube-url) for YouTube videos
    - [title](blog-url) for blog/articles
    - Empty line (skipped)
    - Line starting with # (markdown header, skipped)
    - Line starting with \\# (commentary, skipped)
    - Line with --- (separator, skipped)

    Exit codes:
        0: Batch file processed successfully (individual entries may have failed)
        1: Batch file could not be processed (file not found, permission error, etc.)
    """
    import argparse
    import fabric_utils

    parser = argparse.ArgumentParser(description="Batch-summarize YouTube/blog entries.")
    parser.add_argument("batch_file")
    parser.add_argument("--cookies", choices=fabric_utils.COOKIE_SOURCES,
                        help="yt-dlp cookie source (default: $YTDLP_COOKIES_SOURCE or 'file')")
    parser.add_argument("--cookies-file",
                        help="cookies.txt path (default: $YTDLP_COOKIES_FILE or "
                             "~/.config/yt-dlp/cookies.txt)")
    args = parser.parse_args()
    if args.cookies:
        fabric_utils.YTDLP_COOKIES_SOURCE = args.cookies
    if args.cookies_file:
        fabric_utils.YTDLP_COOKIES_FILE = os.path.expanduser(args.cookies_file)

    success = process_batch_file(args.batch_file)
    sys.exit(0 if success else 1)
