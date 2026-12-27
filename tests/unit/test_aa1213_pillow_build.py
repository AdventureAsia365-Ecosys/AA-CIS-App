"""S319 (AA-1213): Pillow holds the fix of CVE-2026-137940 and every codec the photo pipeline reads or writes.

While no release has the fix, requirements.txt pins Pillow by upstream commit and it is built from source, where a missing
system library leaves a codec out without an error. Keep this file after the move back to a release: it still says which
codecs the app needs.
"""
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
CRASH = """
from PIL import Image, ImageMath
a = Image.new("I", (1, 1)); a.putpixel((0, 0), -2147483648)
b = Image.new("I", (1, 1)); b.putpixel((0, 0), -1)
ImageMath.lambda_eval(lambda x: x["a"] % x["b"], a=a, b=b)
ImageMath.lambda_eval(lambda x: x["a"] / x["b"], a=a, b=b)
"""


@pytest.mark.parametrize("codec", ["jpg", "zlib", "webp", "avif", "libtiff", "littlecms2"])
def test_pillow_has_the_codecs_the_photo_pipeline_needs(codec):
    from PIL import features
    assert features.check(codec), f"Pillow was built without {codec}"


def test_the_integer_overflow_of_cve_2026_137940_does_not_kill_the_process():
    done = subprocess.run([sys.executable, "-c", CRASH], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, f"exit {done.returncode}: {done.stderr[-300:]}"


def test_pillow_is_pinned_to_a_release_or_to_one_full_commit():
    lines = [x for x in (REPO / "requirements.txt").read_text().splitlines() if re.match(r"(?i)pillow\b(?!-)", x)]
    assert len(lines) == 1
    assert re.fullmatch(r"(?i)pillow(==\d+(\.\d+)+| @ git\+https://github\.com/python-pillow/Pillow@[0-9a-f]{40})", lines[0])
