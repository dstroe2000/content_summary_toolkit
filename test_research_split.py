"""Self-check for research_split.py. Run: python test_research_split.py

Builds a tiny vault with one Research note and splits it. Pins the traps found
on the first real split (building-software-factories-with-ai, 2026-12-12):
`#` comment lines inside code fences are not headings, and links inside table
rows escape the alias pipe as `\\|`, so a rewritten link there must too.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
NOTE = """---
title: "Tiny Topic"
type: research
tags:
  - research
---

> **Tiny Topic**

## Table of Contents

- [[#Overview]]
- [[#Glossary]]

## Overview

See [[#Term A|the first term]] and [[#Details]].

### Details

```bash
# not a heading
## not a section either
```

## Glossary

| Term | Where |
|---|---|
| A | [[#Details\\|details]] and [[#Overview]] |

### Term A

Back to [[#Glossary]].
"""


def split(vault: Path):
    research = vault / "Research"
    research.mkdir(parents=True)
    (research / "tiny.md").write_text(NOTE)
    (vault / "other.md").write_text("See [[tiny#Term A]].\n")
    r = subprocess.run([sys.executable, str(HERE / "research_split.py"), str(research / "tiny.md")],
                       capture_output=True, text=True)
    return r, research


def test_split_round_trips_and_rewrites_links():
    with tempfile.TemporaryDirectory() as d:
        r, research = split(Path(d))
        assert r.returncode == 0, r.stdout + r.stderr
        assert "verify OK" in r.stdout
        files = sorted(p.name for p in (research / "tiny").iterdir())
        assert files == ["01 Overview - Tiny Topic.md", "02 Glossary - Tiny Topic.md"], files

        overview = (research / "tiny" / files[0]).read_text()
        assert "[[02 Glossary - Tiny Topic#Term A|the first term]]" in overview
        assert "[[#Details]]" in overview  # same file: untouched
        assert "## not a section either" in overview  # fenced: stays in its section

        glossary = (research / "tiny" / files[1]).read_text()
        assert "[[01 Overview - Tiny Topic#Details\\|details]]" in glossary
        assert "[[01 Overview - Tiny Topic\\|Overview]]" in glossary  # table row: escaped
        assert "[[#Glossary]]" in glossary

        hub = (research / "tiny.md").read_text()
        assert "layout: split" in hub and "## Overview" not in hub
        assert "[[02 Glossary - Tiny Topic|Glossary]]" in hub

        assert (Path(d) / "other.md").read_text() == "See [[02 Glossary - Tiny Topic#Term A|Term A]].\n"


def test_refuses_to_split_twice():
    with tempfile.TemporaryDirectory() as d:
        r, research = split(Path(d))
        again = subprocess.run([sys.executable, str(HERE / "research_split.py"), str(research / "tiny.md")],
                               capture_output=True, text=True)
        assert again.returncode != 0 and "already split" in again.stderr


if __name__ == "__main__":
    test_split_round_trips_and_rewrites_links()
    test_refuses_to_split_twice()
    print("ok")
