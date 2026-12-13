import sys
sys.path.insert(0, "src")
from clipboard_util import ClipboardUtil
import win32con

text = "Chrome/facebook line\n" * 20
ok = 0
for i in range(20):
    ClipboardUtil._write_clipboard({win32con.CF_UNICODETEXT: text + str(i)})
    data, _ = ClipboardUtil._read_clipboard()
    assert data and data[win32con.CF_UNICODETEXT] == text + str(i)
    ok += 1
with open("clipboard_stress_20.txt", "w", encoding="utf-8") as f:
    f.write(f"rounds_ok={ok}/20\n")
print(f"rounds_ok={ok}/20")