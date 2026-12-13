"""Quick check: image refs exist, no v2.0 strings in generated manuals."""

from __future__ import annotations

import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ASSETS = os.path.join(ROOT, "src", "assets")
LANGS = ("vi", "en", "zh", "ja", "ko")


def main() -> int:
    bad = 0
    for lang in LANGS:
        path = os.path.join(ASSETS, f"user_manual.{lang}.html")
        text = open(path, encoding="utf-8").read()
        if re.search(r"\bv2\.0", text, re.I):
            print(f"FAIL {lang}: contains v2.0 reference")
            bad += 1
        for src in re.findall(r'src="([^"]+)"', text):
            if not src.startswith("manual/"):
                continue
            full = os.path.join(ASSETS, src.replace("/", os.sep))
            if not os.path.isfile(full):
                print(f"FAIL {lang}: missing image {src}")
                bad += 1
    if bad:
        return 1
    print("OK: manuals validated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())