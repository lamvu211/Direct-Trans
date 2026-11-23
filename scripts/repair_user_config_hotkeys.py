"""Back up and repair corrupted hotkeys in the real %APPDATA%\\DirectTrans\\config.json."""

from __future__ import annotations

import copy
import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from config import Config  # noqa: E402

_TEST_HOTKEY_IDS = frozenset({"hk-0", "hk-1", "hk-2"})


def main() -> int:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        print("APPDATA not set", file=sys.stderr)
        return 1
    cfg_path = Path(appdata) / "DirectTrans" / "config.json"
    if not cfg_path.is_file():
        print(f"No config at {cfg_path}")
        return 0

    backup = cfg_path.with_suffix(".json.pre-p0-fix.bak")
    if not backup.is_file():
        shutil.copy2(cfg_path, backup)
        print(f"Backed up to {backup}")
    else:
        print(f"Backup already exists: {backup}")

    with open(cfg_path, encoding="utf-8") as f:
        data = json.load(f)

    hotkeys = data.get("hotkeys") or []
    if any(isinstance(hk, dict) and hk.get("id") in _TEST_HOTKEY_IDS for hk in hotkeys):
        data["hotkeys"] = copy.deepcopy(Config.DEFAULT_CONFIG["hotkeys"])
        print("Replaced test hotkey IDs with default hotkeys.")
    else:
        data["hotkeys"] = Config._sanitize_hotkeys_list(hotkeys)
        print("Sanitized hotkey list.")

    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    print("Hotkeys repaired; API keys and other settings preserved.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())