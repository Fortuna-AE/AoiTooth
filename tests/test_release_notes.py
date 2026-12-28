"""scripts/release_notes.py picks one version's section for the GitHub Release body."""

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "release_notes.py"
spec = importlib.util.spec_from_file_location("release_notes", SCRIPT)
release_notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release_notes)

NOTES = """# リリースノート

　前書き。

## 0.10.0（未リリース）

- 改名した。

## 0.1.0（2026-12-09）

- 最初の版。
"""


def test_the_section_of_one_version_without_its_heading():
    assert release_notes.section(NOTES, "0.10.0") == "- 改名した。\n"
    assert release_notes.section(NOTES, "0.1.0") == "- 最初の版。\n"


def test_a_version_is_not_matched_by_its_prefix():
    assert release_notes.section(NOTES, "0.1") is None
    assert release_notes.section(NOTES, "0.10.1") is None


def test_relative_links_point_at_the_tag_on_github():
    body = "[README.md](../../README.md)、[手引き](../70-operation/user-guide.md)、[外](https://x.test/a)"

    assert release_notes.absolute_links(body, "v0.10.0") == (
        "[README.md](https://github.com/Fortuna-AE/AoiTooth/blob/v0.10.0/README.md)、"
        "[手引き](https://github.com/Fortuna-AE/AoiTooth/blob/v0.10.0/docs/70-operation/user-guide.md)、"
        "[外](https://x.test/a)"
    )


def test_the_current_version_has_a_section():
    assert release_notes.main(["release_notes.py", release_notes_version()]) == 0


def test_the_notes_are_written_as_utf8_on_any_console():
    """Windows runners default stdout to cp1252, which has no Japanese."""
    import os
    import subprocess
    import sys

    env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
    out = subprocess.run(
        [sys.executable, str(SCRIPT), release_notes_version()], env=env, capture_output=True
    )

    assert out.returncode == 0, out.stderr.decode(errors="replace")
    assert "AoiTooth" in out.stdout.decode("utf-8")


def release_notes_version() -> str:
    import tomllib

    pyproject = SCRIPT.parent.parent / "pyproject.toml"
    return tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["version"]
