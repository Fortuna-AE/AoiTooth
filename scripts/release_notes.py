#!/usr/bin/env python3
"""Print one version's section of docs/60-release/release-notes.md, for the body
of its GitHub Release.

    python scripts/release_notes.py 0.10.0

Relative links are rewritten to the files at the tag on GitHub, since the
Release page has no directory to resolve them against.

Fails when the version has no section, or when it does not match the version in
pyproject.toml, so a tag pushed without updating either does not publish.
Pure stdlib, so it runs on the release runner before anything is installed.
"""

import posixpath
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NOTES = ROOT / "docs" / "60-release" / "release-notes.md"
REPOSITORY = "https://github.com/Fortuna-AE/AoiTooth"
_LINK = re.compile(r"\]\((?!https?://|#)([^)]+)\)")


def absolute_links(markdown: str, tag: str, base: str = "docs/60-release") -> str:
    """``[x](../../README.md)`` → ``[x](<REPOSITORY>/blob/<tag>/README.md)``."""

    def rewrite(match: re.Match[str]) -> str:
        path = posixpath.normpath(posixpath.join(base, match.group(1)))
        return f"]({REPOSITORY}/blob/{tag}/{path})"

    return _LINK.sub(rewrite, markdown)


def section(text: str, version: str) -> str | None:
    """The lines under ``## <version>`` up to the next ``## ``, without the heading.
    The heading may carry a date or a remark after the version: ``## 0.9.1（2026-12-28）``."""
    lines = text.splitlines()
    heading = re.compile(rf"^## {re.escape(version)}(?![\d.])")
    for start, line in enumerate(lines):
        if heading.match(line):
            body = []
            for rest in lines[start + 1 :]:
                if rest.startswith("## "):
                    break
                body.append(rest)
            return "\n".join(body).strip() + "\n"
    return None


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    version = argv[1].removeprefix("v")
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    if project["project"]["version"] != version:
        print(
            f"pyproject.toml has version {project['project']['version']}, not {version}",
            file=sys.stderr,
        )
        return 1
    body = section(NOTES.read_text(encoding="utf-8"), version)
    if body is None:
        print(f"{NOTES.relative_to(ROOT)} has no section for {version}", file=sys.stderr)
        return 1
    # The notes are Japanese; Windows runners default stdout to cp1252.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(absolute_links(body, f"v{version}"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
