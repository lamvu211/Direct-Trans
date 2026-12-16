"""
clipboard_util.py - Clipboard operations with RTF support for DirectTrans.
Handles reading/writing clipboard, simulating Ctrl+C/V, and RTF manipulation.
"""

import time
import re
import win32clipboard
import win32con
import win32api
import logging
import ctypes

from win32_clipboard_alloc import set_clipboard_data_owned

CF_RTF = win32clipboard.RegisterClipboardFormat("Rich Text Format")

# Wait after Ctrl+V before restoring the user's clipboard (slow apps need more time).
CLIPBOARD_PASTE_SETTLE_DELAY = 0.65


class ClipboardReplaceError(Exception):
    """Replace-mode paste failed before or during clipboard write/paste."""

    def __init__(self, message: str, code: str | None = None):
        super().__init__(message)
        self.code = code


# Poll after synthetic copy: 30 × 20ms ≈ 600ms max (matches QTranslate-style cadence).
_CLIPBOARD_SEQUENCE_POLL_INTERVAL = 0.02
_CLIPBOARD_SEQUENCE_POLL_ATTEMPTS = 30

# Substrings of registered clipboard format names that indicate Excel / spreadsheet copy.
_EXCEL_CLIPBOARD_NAME_FRAGMENTS = (
    "biff",
    "excel",
    "sheet",
    "worksheet",
    "workbook",
)


class ClipboardUtil:

    @staticmethod
    def _is_suspect_stray_c_copy(text: str) -> bool:
        """Lone 'c' often means Ctrl+C degraded to typing 'c' in CEF editors (WeChat)."""
        return len(text) == 1 and text in ("c", "C")

    @staticmethod
    def _copy_selection_to_clipboard() -> None:
        """
        Copy selected text to clipboard.
        1. Try WM_COPY first (preserves selection in RichEdit/Edit controls without keystrokes).
        2. Fallback to synthetic Ctrl+C after ensuring physical hotkey keys are released.
        """
        from selection_util import (
            _foreground_focus_hwnd,
            foreground_process_basename,
            hwnd_process_basename,
            is_em_edit_hwnd,
            is_office_process,
        )
        import win32gui
        focus_hwnd = _foreground_focus_hwnd()
        fg_proc = foreground_process_basename()
        focus_proc = hwnd_process_basename(focus_hwnd)
        office_fg = is_office_process(fg_proc) or is_office_process(focus_proc)

        if (
            focus_hwnd
            and win32gui.IsWindow(focus_hwnd)
            and is_em_edit_hwnd(focus_hwnd)
            and not office_fg
        ):
            from selection_util import _send_message_timeout

            user32 = ctypes.windll.user32
            user32.GetClipboardSequenceNumber.restype = ctypes.c_ulong
            seq_before = user32.GetClipboardSequenceNumber()
            try:
                _send_message_timeout(focus_hwnd, win32con.WM_COPY, 0, 0)
                time.sleep(0.04)
                if user32.GetClipboardSequenceNumber() != seq_before:
                    # WM_COPY succeeded! Zero keystrokes sent, selection perfectly preserved!
                    return
            except Exception:
                pass

        # Fallback: wait briefly for physical hotkey keys to release so they don't leak as typed chars
        from input_util import (
            release_modifier_keys,
            send_ctrl_c_keybd,
            send_ctrl_c_sendinput,
        )
        from selection_util import is_wechat_foreground

        start = time.time()
        while time.time() - start < 0.2:
            ctrl_down = win32api.GetAsyncKeyState(win32con.VK_CONTROL) & 0x8000
            shift_down = win32api.GetAsyncKeyState(win32con.VK_SHIFT) & 0x8000
            alt_down = win32api.GetAsyncKeyState(win32con.VK_MENU) & 0x8000
            if not (ctrl_down or shift_down or alt_down):
                break
            time.sleep(0.02)

        # Release modifiers first so Shift/Alt don't contaminate the synthetic Ctrl+C chord
        release_modifier_keys()
        time.sleep(0.02)

        if is_wechat_foreground():
            send_ctrl_c_keybd()
            return

        send_ctrl_c_sendinput()

    @staticmethod
    def _poll_clipboard_after_copy(sentinel: str) -> tuple[str, dict | None, bytes | None]:
        selected_text = ""
        selected_rtf = None
        clipboard_hints = {"excel": False}
        for _ in range(_CLIPBOARD_SEQUENCE_POLL_ATTEMPTS):
            time.sleep(_CLIPBOARD_SEQUENCE_POLL_INTERVAL)
            current_dict, clipboard_hints = ClipboardUtil._read_clipboard()
            if current_dict is None:
                continue
            txt = current_dict.get(win32con.CF_UNICODETEXT, "")
            if isinstance(txt, str) and txt != sentinel:
                selected_text = ClipboardUtil._normalize_selected_plain_text(
                    txt, excel=clipboard_hints.get("excel", False)
                )
                selected_rtf = current_dict.get(CF_RTF)
                break
        return selected_text, clipboard_hints, selected_rtf

    @staticmethod
    def _format_name_indicates_excel(name: str) -> bool:
        lower = name.lower()
        return any(frag in lower for frag in _EXCEL_CLIPBOARD_NAME_FRAGMENTS)

    @staticmethod
    def _excel_hint_from_format_id(fmt: int) -> bool:
        try:
            name = win32clipboard.GetClipboardFormatName(fmt)
        except Exception:
            return False
        if not name:
            return False
        return ClipboardUtil._format_name_indicates_excel(name)

    @staticmethod
    def _extract_clipboard_hints(data_dict: dict) -> dict:
        """Detect source app traits from formats present after Ctrl+C."""
        excel = False
        for fmt in data_dict:
            if ClipboardUtil._excel_hint_from_format_id(fmt):
                excel = True
                break
        return {"excel": excel}

    @staticmethod
    def _split_logical_lines(text: str) -> list[str]:
        return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")

    @staticmethod
    def align_translated_line_structure(
        original_text: str, translated_text: str
    ) -> str:
        """
        Pad or merge translated lines so line count matches the original selection.
        Preserves intentional blank lines from the source for RTF / Word paste.
        """
        from translation.layout import align_translated_line_structure_with_meta

        aligned, _ = align_translated_line_structure_with_meta(
            original_text, translated_text
        )
        return aligned

    @staticmethod
    def align_translated_line_structure_with_meta(
        original_text: str, translated_text: str
    ) -> tuple[str, bool]:
        from translation.layout import align_translated_line_structure_with_meta

        return align_translated_line_structure_with_meta(
            original_text, translated_text
        )

    @staticmethod
    def should_prefer_unicode_paste(
        clipboard_hints: dict | None,
        original_text: str | None,
        translated_text: str,
        original_rtf: bytes | None = None,
        fg_process: str | None = None,
    ) -> bool:
        """
        Excel (and similar) mishandles RTF: each \\par becomes a new row, and \\uN
        escapes often render as '?'. Paste plain Unicode for in-cell / spreadsheet content.
        """
        if (fg_process or "").lower() == "powerpnt.exe":
            return True
        hints = clipboard_hints or {}
        if hints.get("excel"):
            return True
        text = original_text or ""
        if "\t" in text:
            return False
        normalized = text.replace("\r\n", "\n").replace("\x0b", "\n")
        nonempty = [ln for ln in normalized.split("\n") if ln.strip()]
        if len(nonempty) > 1:
            return True
        if original_rtf and any(ord(c) > 127 for c in translated_text):
            if RTFManipulator._rtf_likely_excel(original_rtf):
                return True
        return False

    @staticmethod
    def _normalize_selected_plain_text(txt: str, excel: bool) -> str:
        """
        Excel uses LF (\\n) inside a cell and CRLF (\\r\\n) between rows.
        Do not collapse CRLF to LF for Excel or row boundaries are lost.
        """
        text = txt.replace("\x0b", "\n")
        if excel:
            return text
        return text.replace("\r\n", "\n")

    @staticmethod
    def parse_excel_clipboard(text: str) -> list[list[str]]:
        """
        Parse Excel CF_UNICODETEXT (tab-separated, CRLF rows, quoted fields).
        """
        if not text:
            return [[""]]
        grid: list[list[str]] = []
        row: list[str] = []
        cell: list[str] = []
        in_quotes = False
        i = 0
        n = len(text)
        while i < n:
            ch = text[i]
            if in_quotes:
                if ch == '"':
                    if i + 1 < n and text[i + 1] == '"':
                        cell.append('"')
                        i += 2
                        continue
                    in_quotes = False
                    i += 1
                    continue
                cell.append(ch)
                i += 1
                continue
            if ch == '"':
                in_quotes = True
                i += 1
                continue
            if ch == "\t":
                row.append("".join(cell))
                cell = []
                i += 1
                continue
            if ch == "\r":
                if i + 1 < n and text[i + 1] == "\n":
                    row.append("".join(cell))
                    cell = []
                    grid.append(row)
                    row = []
                    i += 2
                    continue
                cell.append(ch)
                i += 1
                continue
            if ch == "\n":
                row.append("".join(cell))
                cell = []
                grid.append(row)
                row = []
                i += 1
                continue
            cell.append(ch)
            i += 1
        row.append("".join(cell))
        grid.append(row)
        return grid

    @staticmethod
    def serialize_excel_clipboard(grid: list[list[str]], quote_all_cells: bool = True) -> str:
        """Serialize grid for Excel paste; quote fields so in-cell newlines stay in one cell."""
        lines: list[str] = []
        for row in grid:
            fields = [
                ClipboardUtil._excel_quote_cell(cell, force=quote_all_cells)
                for cell in row
            ]
            lines.append("\t".join(fields))
        return "\r\n".join(lines)

    @staticmethod
    def _excel_quote_cell(cell: str, force: bool = True) -> str:
        normalized = cell.replace("\r\n", "\n").replace("\r", "\n")
        if not force and "\t" not in normalized and "\n" not in normalized and '"' not in normalized:
            return normalized
        escaped = normalized.replace('"', '""')
        return f'"{escaped}"'

    @staticmethod
    def excel_grid_shape(grid: list[list[str]]) -> tuple[int, int]:
        rows = len(grid)
        cols = max((len(r) for r in grid), default=1)
        return rows, cols

    @staticmethod
    def excel_grid_to_display(grid: list[list[str]]) -> str:
        """Human-readable text for popup (CRLF between rows, tab between columns)."""
        row_parts: list[str] = []
        for row in grid:
            cells = [c.replace("\r\n", "\n").replace("\r", "\n") for c in row]
            row_parts.append("\t".join(cells))
        return "\r\n".join(row_parts)

    @staticmethod
    def excel_display_to_grid(display_text: str, shape: tuple[int, int]) -> list[list[str]]:
        """Map edited popup text back to a grid with the same row/column shape."""
        rows, cols = shape
        if "\r\n" in display_text:
            raw_rows = display_text.split("\r\n")
        else:
            text = display_text.replace("\r", "\n")
            raw_rows = text.split("\n")
            if len(raw_rows) > rows:
                merged_tail = "\n".join(raw_rows[rows - 1 :])
                raw_rows = raw_rows[: rows - 1] + [merged_tail]
        if len(raw_rows) < rows:
            raw_rows.extend([""] * (rows - len(raw_rows)))
        elif len(raw_rows) > rows:
            raw_rows = raw_rows[:rows]
        grid: list[list[str]] = []
        for r in range(rows):
            line = raw_rows[r] if r < len(raw_rows) else ""
            parts = line.split("\t") if cols > 1 else [line]
            if len(parts) < cols:
                parts.extend([""] * (cols - len(parts)))
            elif len(parts) > cols:
                parts = parts[: cols - 1] + ["\t".join(parts[cols - 1 :])]
            grid.append(parts)
        return grid

    @staticmethod
    def coerce_excel_paste_text(translated_text: str, original_text: str | None) -> str:
        """
        Excel paste: use model output as-is when quotes are preserved.
        If the model dropped quotes but the source was one quoted cell, re-wrap.
        """
        translated = translated_text
        original = original_text or ""
        if '"' in translated or '"' not in original:
            return translated
        grid = ClipboardUtil.parse_excel_clipboard(original)
        if len(grid) == 1 and len(grid[0]) == 1:
            inner = grid[0][0].replace("\r\n", "\n").replace("\r", "\n")
            body = translated.replace("\r\n", "\n").replace("\r", "\n")
            if body == inner:
                return original
            escaped = body.replace('"', '""')
            return f'"{escaped}"'
        return translated

    @staticmethod
    def _format_clipboard_paste_text(
        translated_text: str,
        original_text: str | None,
        clipboard_hints: dict | None,
        use_unicode_only: bool,
        fg_process: str | None = None,
    ) -> str:
        hints = clipboard_hints or {}
        if hints.get("excel"):
            return ClipboardUtil.coerce_excel_paste_text(
                translated_text, original_text
            )
        if use_unicode_only:
            if (fg_process or "").lower() == "powerpnt.exe":
                norm = translated_text.replace("\r\n", "\n").replace("\r", "\n")
                return norm.replace("\n", "\r\n")
            return translated_text.replace("\r\n", "\n")
        return translated_text.replace("\n", "\r\n").replace("\r\r\n", "\r\n")

    @staticmethod
    def get_selected_text() -> tuple:
        """
        Get the currently selected text from the active application.
        Returns: (plain_text, rtf_data_or_None, clipboard_hints, selection_state)
        """
        from selection_util import (
            capture_focus_hint,
            capture_selection,
            foreground_process_basename,
        )

        selection_state = capture_selection() or capture_focus_hint()
        fg_process = foreground_process_basename()

        user32 = ctypes.windll.user32
        user32.GetClipboardSequenceNumber.restype = ctypes.c_ulong
        seq_before = user32.GetClipboardSequenceNumber()

        # Backup current clipboard (safe formats only)
        backup_dict, _ = ClipboardUtil._read_clipboard(fg_process=fg_process)

        ClipboardUtil._copy_selection_to_clipboard()

        # Poll clipboard sequence number: if unchanged, nothing was selected
        changed = False
        selected_text = ""
        selected_rtf = None
        clipboard_hints = {"excel": False}

        for _ in range(_CLIPBOARD_SEQUENCE_POLL_ATTEMPTS):
            time.sleep(_CLIPBOARD_SEQUENCE_POLL_INTERVAL)
            if user32.GetClipboardSequenceNumber() != seq_before:
                changed = True
                break

        if changed:
            current_dict, clipboard_hints = ClipboardUtil._read_clipboard(
                fg_process=fg_process
            )
            txt = ""
            if current_dict is not None:
                txt = current_dict.get(win32con.CF_UNICODETEXT, "")
            if isinstance(txt, str):
                selected_text = ClipboardUtil._normalize_selected_plain_text(
                    txt, excel=clipboard_hints.get("excel", False)
                )
                if current_dict is not None:
                    selected_rtf = current_dict.get(CF_RTF)

            if ClipboardUtil._is_suspect_stray_c_copy(selected_text):
                logging.warning(
                    "Suspect stray 'c' from synthetic copy; retrying copy (fg=%s).",
                    fg_process,
                )
                seq_retry = user32.GetClipboardSequenceNumber()
                time.sleep(0.06)
                ClipboardUtil._copy_selection_to_clipboard()
                for _ in range(_CLIPBOARD_SEQUENCE_POLL_ATTEMPTS):
                    time.sleep(_CLIPBOARD_SEQUENCE_POLL_INTERVAL)
                    if user32.GetClipboardSequenceNumber() != seq_retry:
                        break
                retry_dict, clipboard_hints = ClipboardUtil._read_clipboard(
                    fg_process=fg_process
                )
                retry_txt = (
                    retry_dict.get(win32con.CF_UNICODETEXT, "")
                    if retry_dict is not None
                    else ""
                )
                if isinstance(retry_txt, str) and not ClipboardUtil._is_suspect_stray_c_copy(retry_txt):
                    selected_text = ClipboardUtil._normalize_selected_plain_text(
                        retry_txt, excel=clipboard_hints.get("excel", False)
                    )
                    if retry_dict is not None:
                        selected_rtf = retry_dict.get(CF_RTF)
                else:
                    selected_text = ""
                    selected_rtf = None

            # Restore original clipboard only if a new copy occurred and read succeeded
            if backup_dict is not None:
                ClipboardUtil._write_clipboard(backup_dict)

        if selection_state is not None:
            selection_state = dict(selection_state)
            selection_state["fg_process"] = fg_process
            selection_state["original_char_count"] = len(selected_text)
        elif fg_process:
            selection_state = {
                "fg_process": fg_process,
                "original_char_count": len(selected_text),
            }

        logging.info(
            "Clipboard read. Got text length: %s, RTF present: %s, excel_like: %s, "
            "selection_capture: %s, fg_process: %s",
            len(selected_text),
            bool(selected_rtf),
            clipboard_hints.get("excel"),
            bool(selection_state and selection_state.get("em_selection")),
            fg_process,
        )
        return selected_text, selected_rtf, clipboard_hints, selection_state

    @staticmethod
    def replace_selected_text(
        translated_text: str,
        original_rtf: bytes | None,
        target_lang: str,
        original_text: str | None = None,
        target_hwnd: int | None = None,
        clipboard_hints: dict | None = None,
        selection_state: dict | None = None,
        align_lines: bool = True,
    ):
        """
        Replace the selected text with translated text, preserving formatting.
        """
        from input_util import release_modifier_keys, send_ctrl_v_keybd
        from selection_util import (
            focus_window_for_paste,
            hwnd_log,
            prepare_text_selection_for_paste,
        )

        if original_text and align_lines and not (clipboard_hints or {}).get("excel"):
            translated_text = ClipboardUtil.align_translated_line_structure(
                original_text, translated_text
            )

        fg_process = (selection_state or {}).get("fg_process")
        if not fg_process and target_hwnd:
            from selection_util import hwnd_process_basename

            fg_process = hwnd_process_basename(target_hwnd)

        # Backup current clipboard
        backup_dict, _ = ClipboardUtil._read_clipboard(fg_process=fg_process)

        write_dict = {}
        use_unicode_only = ClipboardUtil.should_prefer_unicode_paste(
            clipboard_hints,
            original_text,
            translated_text,
            original_rtf=original_rtf,
            fg_process=fg_process,
        )
        if original_rtf and not use_unicode_only:
            new_rtf = RTFManipulator.try_replace_text_preserve_format(
                original_rtf,
                translated_text,
                target_lang,
                original_text=original_text,
                fg_process=fg_process,
            )
            if new_rtf is not None:
                write_dict[CF_RTF] = new_rtf
            else:
                logging.info(
                    "Replace paste: RTF preserve failed; using Unicode text only."
                )
                use_unicode_only = True
        elif use_unicode_only:
            logging.info(
                "Replace paste: using Unicode text only (spreadsheet / in-cell multiline)."
            )

        formatted_text = ClipboardUtil._format_clipboard_paste_text(
            translated_text,
            original_text,
            clipboard_hints,
            use_unicode_only,
            fg_process=fg_process,
        )
        write_dict[win32con.CF_UNICODETEXT] = formatted_text
        if not ClipboardUtil._write_clipboard(write_dict):
            raise ClipboardReplaceError(
                "Could not write translated text to the clipboard.",
                code="CLIPBOARD_WRITE",
            )

        release_modifier_keys()
        time.sleep(0.05)

        preferred_focus = (
            selection_state.get("focus_hwnd") if selection_state else None
        )
        fg_process = (selection_state or {}).get("fg_process")
        paste_focus = focus_window_for_paste(
            target_hwnd, preferred_focus, fg_process=fg_process
        )
        select_method = prepare_text_selection_for_paste(
            selection_state, original_text
        )
        logging.info(
            "Replace focus hwnd=%s paste_focus=%s select_method=%s",
            hwnd_log(target_hwnd),
            hwnd_log(paste_focus),
            select_method,
        )
        time.sleep(0.08)

        if target_hwnd:
            fg_ok = ClipboardUtil._foreground_hwnd_matches(target_hwnd)
            if not fg_ok and paste_focus:
                fg_ok = ClipboardUtil._foreground_hwnd_matches(paste_focus)
            if not fg_ok:
                raise ClipboardReplaceError(
                    "Target window lost focus before paste; cancelled to avoid pasting elsewhere.",
                    code="FOCUS_LOST",
                )

        user32 = ctypes.windll.user32
        user32.GetClipboardSequenceNumber.restype = ctypes.c_ulong
        seq_before_paste = user32.GetClipboardSequenceNumber()
        send_ctrl_v_keybd()
        time.sleep(CLIPBOARD_PASTE_SETTLE_DELAY)

        # Restore clipboard only if the user did not copy new data during paste
        if backup_dict is not None and user32.GetClipboardSequenceNumber() == seq_before_paste:
            ClipboardUtil._write_clipboard(backup_dict)
        logging.info(f"Clipboard replaced and restored (target lang: {target_lang}).")

    _SAFE_FORMATS = (win32con.CF_UNICODETEXT, win32con.CF_TEXT, win32con.CF_OEMTEXT)

    @staticmethod
    def _isolate_clipboard_payload(fmt: int, data) -> str | bytes | None:
        """Deep-copy clipboard bytes/strings so backup payloads never alias Win32 memory."""
        if fmt == win32con.CF_UNICODETEXT:
            if not isinstance(data, str):
                return None
            return data.replace("\x00", "")
        if fmt in (win32con.CF_TEXT, win32con.CF_OEMTEXT):
            if isinstance(data, bytes):
                return bytes(data)
            if isinstance(data, str):
                return data.encode("mbcs", errors="replace")
            return None
        if fmt == CF_RTF and isinstance(data, bytes):
            return bytes(data)
        if isinstance(data, (str, bytes)):
            return data
        return None

    @staticmethod
    def _clipboard_write_payload(fmt: int, data: str | bytes) -> bytes:
        """Build an exact-sized byte buffer for SetClipboardData (null-terminated where required)."""
        if fmt == win32con.CF_UNICODETEXT:
            if not isinstance(data, str):
                raise TypeError("CF_UNICODETEXT requires str")
            text = data.replace("\x00", "")
            return (text + "\x00").encode("utf-16-le")
        if fmt == CF_RTF:
            if not isinstance(data, bytes):
                raise TypeError("CF_RTF requires bytes")
            raw = ClipboardUtil._ensure_cf_rtf_nul(data)
            return raw
        if fmt in (win32con.CF_TEXT, win32con.CF_OEMTEXT):
            if isinstance(data, str):
                raw = data.replace("\x00", "").encode("mbcs", errors="replace")
            elif isinstance(data, bytes):
                raw = bytes(data).rstrip(b"\x00")
            else:
                raise TypeError("CF_TEXT/OEMTEXT require str or bytes")
            return raw + b"\x00"
        raise ValueError(f"unsupported clipboard format {fmt}")

    @staticmethod
    def _slim_clipboard_backup(data_dict: dict) -> dict:
        """Prefer Unicode for backup/restore; avoid multi-format heap issues in browsers."""
        if win32con.CF_UNICODETEXT in data_dict:
            out = {
                win32con.CF_UNICODETEXT: data_dict[win32con.CF_UNICODETEXT],
            }
            if CF_RTF in data_dict:
                out[CF_RTF] = data_dict[CF_RTF]
            return out
        return dict(data_dict)

    @staticmethod
    def _is_safe_clipboard_format(fmt: int, data: any) -> bool:
        """Strict whitelist: only standard plain text and RTF bytes. Reject all OLE, COM handles, or custom formats."""
        if not isinstance(data, (str, bytes)):
            return False
        if fmt in ClipboardUtil._SAFE_FORMATS or fmt == CF_RTF:
            return True
        return False

    @staticmethod
    def _clipboard_format_label(fmt: int) -> str:
        try:
            name = win32clipboard.GetClipboardFormatName(fmt)
            if name:
                return name
        except Exception:
            pass
        if fmt == CF_RTF:
            return "Rich Text Format"
        if fmt == win32con.CF_UNICODETEXT:
            return "CF_UNICODETEXT"
        return f"fmt={fmt}"

    @staticmethod
    def _should_read_cf_rtf(fg_process: str | None, excel_like: bool) -> bool:
        """Whether to call GetClipboardData(CF_RTF).

        Excel cold-start copies publish CF_RTF that can hang ~30s and block Excel.
        Word/PowerPoint need RTF for format-preserving replace. When foreground is
        unknown, skip RTF to avoid the Excel hang; plain Unicode still translates.
        """
        if excel_like:
            return False
        proc = (fg_process or "").lower()
        if proc == "excel.exe":
            return False
        if proc in ("winword.exe", "powerpnt.exe"):
            return True
        if not proc:
            return False
        return True

    @staticmethod
    def _read_clipboard(fg_process: str | None = None) -> tuple[dict | None, dict]:
        """Read safe clipboard payloads and detect Excel-like copies from format names.

        Returns ``(None, hints)`` when the clipboard could not be opened (distinct from empty).
        """
        data_dict = {}
        excel = False
        format_ids: list[int] = []
        opened = False
        # Retry up to 5 times (total 50ms) to open clipboard if locked
        for i in range(5):
            try:
                win32clipboard.OpenClipboard()
                opened = True
                break
            except Exception as e:
                if i == 4:
                    logging.warning(f"Clipboard read failed (may be locked by another app): {e}")
                    return None, {"excel": False, "read_failed": True}
                time.sleep(0.01)

        try:
            fmt = 0
            while True:
                fmt = win32clipboard.EnumClipboardFormats(fmt)
                if fmt == 0:
                    break
                format_ids.append(fmt)
                if ClipboardUtil._excel_hint_from_format_id(fmt):
                    excel = True

            read_rtf = ClipboardUtil._should_read_cf_rtf(fg_process, excel)
            if not read_rtf and CF_RTF in format_ids:
                logging.debug(
                    "Skipping CF_RTF read (fg_process=%s, excel_like=%s).",
                    fg_process,
                    excel,
                )

            for fmt in format_ids:
                if fmt not in ClipboardUtil._SAFE_FORMATS and fmt != CF_RTF:
                    continue
                if fmt == CF_RTF and not read_rtf:
                    continue
                try:
                    data = win32clipboard.GetClipboardData(fmt)
                    if not ClipboardUtil._is_safe_clipboard_format(fmt, data):
                        continue
                    isolated = ClipboardUtil._isolate_clipboard_payload(fmt, data)
                    if isolated is not None:
                        data_dict[fmt] = isolated
                except Exception as e:
                    logging.warning(
                        "Clipboard format %s (%s) read failed: %s",
                        fmt,
                        ClipboardUtil._clipboard_format_label(fmt),
                        e,
                    )
        except Exception as e:
            logging.warning(f"Error getting clipboard data: {e}")
        finally:
            if opened:
                try:
                    win32clipboard.CloseClipboard()
                except Exception:
                    pass

        return ClipboardUtil._slim_clipboard_backup(data_dict), {
            "excel": excel,
            "read_failed": False,
        }

    @staticmethod
    def _ensure_cf_rtf_nul(data: bytes) -> bytes:
        """CF_RTF on Windows expects a null-terminated byte sequence."""
        return data if data.endswith(b"\x00") else data + b"\x00"

    @staticmethod
    def _foreground_hwnd_matches(target_hwnd: int | None) -> bool:
        if not target_hwnd:
            return True
        try:
            user32 = ctypes.windll.user32
            fg = user32.GetForegroundWindow()
            if not fg:
                return False
            return (int(fg) & 0xFFFFFFFF) == (int(target_hwnd) & 0xFFFFFFFF)
        except Exception:
            return False

    @staticmethod
    def _write_clipboard(data_dict: dict) -> bool:
        """Write safe clipboard formats; return True when at least one format was stored."""
        if not data_dict:
            return False
        opened = False
        formats_written = 0
        for i in range(5):
            try:
                win32clipboard.OpenClipboard()
                opened = True
                break
            except Exception as e:
                if i == 4:
                    logging.warning(
                        "Clipboard write failed (may be locked by another app): %s", e
                    )
                    return False
                time.sleep(0.01)

        try:
            win32clipboard.EmptyClipboard()
            for fmt, data in data_dict.items():
                if not isinstance(data, (str, bytes)):
                    continue
                try:
                    payload = ClipboardUtil._clipboard_write_payload(fmt, data)
                    set_clipboard_data_owned(fmt, payload)
                    formats_written += 1
                except Exception:
                    logging.debug(
                        "Skipped clipboard format %s during write",
                        fmt,
                        exc_info=True,
                    )
            if formats_written == 0:
                logging.warning("Clipboard write produced no formats from %s", list(data_dict))
                return False
            return True
        except Exception as e:
            logging.warning("Error setting clipboard data: %s", e)
            return False
        finally:
            if opened:
                try:
                    win32clipboard.CloseClipboard()
                except Exception:
                    pass


class RTFManipulator:
    """RTF manipulation: replace text while preserving formatting, change font per target language."""

    @staticmethod
    def _rtf_likely_excel(rtf: bytes) -> bool:
        """Heuristic: compact RTF without Word stylesheet (typical Excel cell copy)."""
        try:
            sample = rtf[:4000].decode("latin-1", errors="ignore").lower()
        except Exception:
            return False
        if "\\stylesheet" in sample:
            return False
        if "msftedit word" in sample or "microsoft word" in sample:
            return False
        if "\\fonttbl" not in sample:
            return False
        return len(rtf) < 12000

    @staticmethod
    def _align_translation_lines(translated_lines: list, num_text_paragraphs: int) -> list:
        """Map translation lines to text paragraphs; merge overflow into the last paragraph."""
        if num_text_paragraphs <= 0:
            return []
        if len(translated_lines) == num_text_paragraphs:
            return list(translated_lines)
        if len(translated_lines) > num_text_paragraphs:
            merged = translated_lines[: num_text_paragraphs - 1]
            merged.append('\n'.join(translated_lines[num_text_paragraphs - 1 :]))
            return merged
        # Fewer lines than paragraphs: map early lines 1:1, last line on the last paragraph
        result = [''] * num_text_paragraphs
        for i in range(len(translated_lines) - 1):
            result[i] = translated_lines[i]
        if translated_lines:
            result[num_text_paragraphs - 1] = translated_lines[-1]
        return result

    @staticmethod
    def _nonempty_lines(text: str) -> list:
        return [
            line.strip()
            for line in text.replace('\r\n', '\n').split('\n')
            if line.strip()
        ]

    @staticmethod
    def _normalize_for_match(s: str) -> str:
        return re.sub(r'\s+', ' ', s.strip())

    @staticmethod
    def _map_via_original_lines(text_paragraphs, original_lines, translated_lines):
        """
        Group consecutive RTF text paragraphs to match plain-text lines, then assign translations.
        """
        result = {}
        rtf_i = 0
        for oi, orig_line in enumerate(original_lines):
            if rtf_i >= len(text_paragraphs):
                return None
            target = RTFManipulator._normalize_for_match(orig_line)
            acc = ''
            first_idx = None
            start_rtf_i = rtf_i
            matched = False
            while rtf_i < len(text_paragraphs):
                idx, p_text = text_paragraphs[rtf_i]
                if first_idx is None:
                    first_idx = idx
                acc += p_text
                acc_norm = RTFManipulator._normalize_for_match(acc)
                if acc_norm == target or (
                    target in acc_norm and len(acc_norm) <= len(target) + 40
                ):
                    result[first_idx] = translated_lines[oi]
                    for merge_j in range(start_rtf_i + 1, rtf_i + 1):
                        result[text_paragraphs[merge_j][0]] = ''
                    rtf_i += 1
                    matched = True
                    break
                if len(acc_norm) > len(target) + 80:
                    return None
                rtf_i += 1
            if not matched:
                return None
        if rtf_i < len(text_paragraphs):
            return None
        return result

    @staticmethod
    def _build_paragraph_translation_map(text_paragraphs, translated_lines, original_text=None):
        n_para = len(text_paragraphs)
        if n_para == 0:
            return {}
        if n_para == len(translated_lines):
            return {text_paragraphs[i][0]: translated_lines[i] for i in range(n_para)}

        if original_text:
            original_lines = RTFManipulator._nonempty_lines(original_text)
            if len(original_lines) == len(translated_lines):
                mapped = RTFManipulator._map_via_original_lines(
                    text_paragraphs, original_lines, translated_lines
                )
                if mapped is not None:
                    return mapped

        aligned = RTFManipulator._align_translation_lines(translated_lines, n_para)
        # Fewer translation lines than RTF paragraphs: middle slots become '' and erase content.
        if len(translated_lines) < n_para and any(
            not aligned[i] for i in range(n_para - 1)
        ):
            return None
        return {text_paragraphs[i][0]: aligned[i] for i in range(n_para)}

    @staticmethod
    def try_replace_text_preserve_format(
        original_rtf: bytes,
        new_text: str,
        target_lang: str,
        original_text: str | None = None,
        fg_process: str | None = None,
    ) -> bytes | None:
        from font_mapper import FontMapper
        new_font = FontMapper.get_font(target_lang)
        if original_text:
            new_text = ClipboardUtil.align_translated_line_structure(original_text, new_text)
        rtf_str = original_rtf.decode("latin-1", errors="replace").replace("\x00", "")
        strip_markers = (fg_process or "").lower() == "winword.exe"
        try:
            result = RTFManipulator._do_rtf_replace(
                rtf_str,
                new_text,
                new_font,
                original_text=original_text,
                target_lang=target_lang,
                strip_word_list_markers=strip_markers,
            )
            return result.encode("latin-1", errors="replace")
        except (ValueError, Exception):
            return None

    @staticmethod
    def replace_text_preserve_format(original_rtf: bytes, new_text: str,
                                     target_lang: str,
                                     original_text: str | None = None) -> bytes:
        """
        Replace text in RTF while preserving formatting.
        Falls back to simple RTF if parsing fails.
        """
        rtf_str = original_rtf.decode('latin-1', errors='replace')

        from font_mapper import FontMapper
        new_font = FontMapper.get_font(target_lang)

        if original_text:
            new_text = ClipboardUtil.align_translated_line_structure(
                original_text, new_text
            )

        out = RTFManipulator.try_replace_text_preserve_format(
            original_rtf, new_text, target_lang, original_text=original_text
        )
        if out is not None:
            return out
        from font_mapper import FontMapper
        new_font = FontMapper.get_font(target_lang)
        return RTFManipulator._create_simple_rtf(new_text, new_font).encode('latin-1', errors='replace')


    @staticmethod
    def _rtf_needs_control_text_delimiter(prev_fragment: str, escaped_text: str) -> bool:
        if not prev_fragment or not escaped_text:
            return False
        if escaped_text[0] in ("\\", "{", "}"):
            return False
        return re.search(r"\\[a-zA-Z]+-?\d*$", prev_fragment) is not None

    @staticmethod
    def _rtf_default_visual_state() -> dict:
        return {
            "b": False,
            "i": False,
            "ul": False,
            "strike": False,
            "cf": None,
            "fs": None,
            "highlight": None,
            "cb": None,
            "super": False,
            "sub": False,
        }

    @staticmethod
    def _rtf_visual_style_key(state: dict) -> tuple:
        return (
            state["b"],
            state["i"],
            state["ul"],
            state["strike"],
            state["cf"],
            state["fs"],
            state["highlight"],
            state["cb"],
            state["super"],
            state["sub"],
        )

    @staticmethod
    def _rtf_apply_control_to_visual_state(state: dict, control_val: str) -> None:
        """Update character-level visual state; ignore script/revision/font noise."""
        val = control_val.strip()
        low = val.lower()
        if low in (r"\ulnone", "\\ulnone"):
            state["ul"] = False
            return
        m_toggle = re.match(r"\\(b|i|ul|strike|striked)(-?\d+)?$", low)
        if m_toggle:
            key_map = {
                "b": "b",
                "i": "i",
                "ul": "ul",
                "strike": "strike",
                "striked": "strike",
            }
            key = key_map[m_toggle.group(1)]
            param = m_toggle.group(2)
            state[key] = True if param is None else param != "0"
            return
        if low in (r"\super", "\\super"):
            state["super"] = True
            state["sub"] = False
            return
        if low in (r"\sub", "\\sub"):
            state["sub"] = True
            state["super"] = False
            return
        if low in (r"\nosupersub", "\\nosupersub"):
            state["super"] = False
            state["sub"] = False
            return
        if low in (r"\plain", "\\plain"):
            state.update(RTFManipulator._rtf_default_visual_state())
            return
        m = re.match(r"\\cf(-?\d+)$", low)
        if m:
            state["cf"] = int(m.group(1))
            return
        m = re.match(r"\\fs(-?\d+)$", low)
        if m:
            state["fs"] = int(m.group(1))
            return
        m = re.match(r"\\highlight(-?\d+)$", low)
        if m:
            state["highlight"] = int(m.group(1))
            return
        m = re.match(r"\\cb(-?\d+)$", low)
        if m:
            state["cb"] = int(m.group(1))
            return

    @staticmethod
    def _rtf_snap_split_to_word_boundary(text: str, ideal: int) -> int:
        if ideal <= 0 or ideal >= len(text):
            return ideal
        if text[ideal - 1].isspace() or (ideal < len(text) and text[ideal].isspace()):
            return ideal
        for j in range(ideal, len(text)):
            if text[j].isspace():
                while j + 1 < len(text) and text[j + 1].isspace():
                    j += 1
                return j
        for j in range(ideal - 1, -1, -1):
            if text[j].isspace():
                return j + 1
        return ideal

    @staticmethod
    def _rtf_build_paragraph_style_runs(p_tokens: list) -> list[dict]:
        state_stack = [RTFManipulator._rtf_default_visual_state()]
        runs: list[dict] = []
        current: dict | None = None
        substantive_idxs = [
            t_idx
            for t_idx, item in enumerate(p_tokens)
            if item[0] == "text" and item[1].strip()
        ]
        first_sub = substantive_idxs[0] if substantive_idxs else None
        last_sub = substantive_idxs[-1] if substantive_idxs else None

        for t_idx, item in enumerate(p_tokens):
            t_type = item[0]
            t_val = item[1]
            in_skip = item[2] if len(item) > 2 else False
            if t_type == "control" and not in_skip:
                brace = t_val.strip()
                if brace == "{":
                    state_stack.append(state_stack[-1].copy())
                elif brace == "}":
                    if len(state_stack) > 1:
                        state_stack.pop()
                else:
                    RTFManipulator._rtf_apply_control_to_visual_state(
                        state_stack[-1], t_val
                    )
            elif t_type == "text":
                if first_sub is not None and (
                    t_idx < first_sub or t_idx > last_sub
                ):
                    continue
                state = state_stack[-1]
                key = RTFManipulator._rtf_visual_style_key(state)
                if current is None or current["key"] != key:
                    if current is not None:
                        runs.append(current)
                    current = {"key": key, "token_indices": [t_idx], "orig_len": 0}
                else:
                    current["token_indices"].append(t_idx)
                stripped = t_val.strip()
                if stripped:
                    current["orig_len"] += len(stripped)
        if current is not None:
            runs.append(current)
        return runs

    @staticmethod
    def _rtf_clear_orphan_whitespace_chunks(
        runs: list[dict], substantive: list[dict], token_chunks: dict[int, str]
    ) -> None:
        if not substantive:
            return
        first_sub = min(min(r["token_indices"]) for r in substantive)
        last_sub = max(max(r["token_indices"]) for r in substantive)
        for run in runs:
            if run["orig_len"] > 0:
                continue
            for t_idx in run["token_indices"]:
                if first_sub < t_idx < last_sub:
                    token_chunks[t_idx] = ""

    @staticmethod
    def _rtf_split_translation_by_style_runs(trans_line: str, runs: list[dict]) -> dict[int, str]:
        """Map paragraph text token index -> replacement chunk (merged style runs)."""
        substantive = [r for r in runs if r["orig_len"] > 0]
        if not substantive:
            return {}
        token_chunks: dict[int, str] = {}
        if len(substantive) == 1:
            run = substantive[0]
            first_text = True
            for t_idx in run["token_indices"]:
                token_chunks[t_idx] = trans_line if first_text else ""
                first_text = False
            RTFManipulator._rtf_clear_orphan_whitespace_chunks(
                runs, substantive, token_chunks
            )
            return token_chunks

        orig_lens = [r["orig_len"] for r in substantive]
        total_orig = sum(orig_lens) or 1
        boundaries = [0]
        consumed = 0
        for i, length in enumerate(orig_lens[:-1]):
            remaining_runs = len(orig_lens) - i - 1
            take = max(1, round(len(trans_line) * length / total_orig))
            take = min(take, max(0, len(trans_line) - consumed - remaining_runs))
            pos = consumed + take
            pos = RTFManipulator._rtf_snap_split_to_word_boundary(trans_line, pos)
            pos = max(consumed + 1, min(pos, len(trans_line) - remaining_runs))
            boundaries.append(pos)
            consumed = pos
        boundaries.append(len(trans_line))

        for run, start, end in zip(substantive, boundaries[:-1], boundaries[1:]):
            slice_text = trans_line[start:end]
            first_text = True
            for t_idx in run["token_indices"]:
                token_chunks[t_idx] = slice_text if first_text else ""
                first_text = False
        RTFManipulator._rtf_clear_orphan_whitespace_chunks(
            runs, substantive, token_chunks
        )
        return token_chunks


    _RTF_VISIBLE_CONTROL_CHARS = {
        "emdash": "—",
        "endash": "–",
        "lquote": "‘",
        "rquote": "’",
        "ldblquote": "“",
        "rdblquote": "”",
        "emspace": " ",
        "enspace": " ",
        "qmspace": " ",
        "bullet": "•",
        "tab": "	",
    }
    _RTF_VISIBLE_SYMBOL_CHARS = {
        r"\~": " ",
        r"\_": "‑",
        r"\-": "­",
    }

    @staticmethod
    def _rtf_visible_control_to_text(control_val: str) -> str | None:
        raw = control_val.strip()
        if raw in RTFManipulator._RTF_VISIBLE_SYMBOL_CHARS:
            return RTFManipulator._RTF_VISIBLE_SYMBOL_CHARS[raw]
        low = raw.lower()
        m = re.match(r"\\([a-z]+)(-?\d+)?\s*$", low)
        if not m or m.group(2) is not None:
            return None
        return RTFManipulator._RTF_VISIBLE_CONTROL_CHARS.get(m.group(1))

    @staticmethod
    def _rtf_fcharset_for_lang(target_lang: str) -> int:
        if not target_lang:
            return 0
        norm = target_lang.lower().replace("_", "-")
        if norm in ("zh-tw", "zh-hk", "zh-hant"):
            return 136
        if norm.startswith("zh"):
            return 134
        base = norm.split("-")[0]
        return {"en": 0, "vi": 163, "ko": 129, "ja": 128, "zh": 134}.get(base, 0)

    _WORD_LIST_MARKER_PREFIX_RE = re.compile(
        r"^\s*(?:"
        r"[•·▪◦‣⁃●○■□\*\-+]\s*"
        r"|\d{1,3}[.)]\s*"
        r"|[a-zA-Z][.)]\s+"
        r"|[ivxlcdmIVXLCDM]+[.)]\s*"
        r")"
    )
    _WORD_LIST_LITERAL_LEAK_RE = re.compile(
        r"^\s*(?:"
        r"[•·▪◦‣⁃●○■□\*\-+]\t"
        r"|\d{1,3}[.)]\t"
        r"|[a-zA-Z][.)]\t"
        r"|[ivxlcdmIVXLCDM]+[.)]\t"
        r")"
    )

    @staticmethod
    def _strip_leading_list_marker(line: str) -> str:
        """Remove a leading plain-text list marker when Word list RTF already supplies one."""
        m = RTFManipulator._WORD_LIST_MARKER_PREFIX_RE.match(line)
        if m:
            return line[m.end() :]
        return line

    @staticmethod
    def _paragraph_visible_plain_text(p_tokens: list) -> str:
        """Plain text for a paragraph, including visible controls like \\tab and \\bullet."""
        parts: list[str] = []
        for item in p_tokens:
            t_type, t_val = item[0], item[1]
            in_skip = item[2] if len(item) > 2 else False
            if in_skip:
                continue
            if t_type == "text":
                parts.append(t_val)
            elif t_type == "control":
                val = t_val.strip().lower()
                if val == "\\tab":
                    parts.append("\t")
                    continue
                visible = RTFManipulator._rtf_visible_control_to_text(t_val)
                if visible is not None:
                    parts.append(visible)
        return "".join(parts)

    @staticmethod
    def _should_strip_word_list_markers(para_is_list: bool, p_tokens: list) -> bool:
        if para_is_list:
            return True
        plain = RTFManipulator._paragraph_visible_plain_text(p_tokens)
        return bool(RTFManipulator._WORD_LIST_LITERAL_LEAK_RE.match(plain))

    @staticmethod
    def _should_strip_from_original_plain_line(orig_line: str | None) -> bool:
        """True when clipboard plain text had a list marker + tab (not typed '1. Intro')."""
        if not orig_line:
            return False
        return bool(RTFManipulator._WORD_LIST_LITERAL_LEAK_RE.match(orig_line))

    @staticmethod
    def _map_paragraphs_to_original_lines(
        text_paragraphs: list, original_text: str | None
    ) -> dict[int, str]:
        if not original_text:
            return {}
        original_lines = RTFManipulator._nonempty_lines(original_text)
        if not original_lines or not text_paragraphs:
            return {}
        if len(original_lines) == len(text_paragraphs):
            return {
                text_paragraphs[i][0]: original_lines[i]
                for i in range(len(text_paragraphs))
            }
        mapped: dict[int, str] = {}
        rtf_i = 0
        for orig_line in original_lines:
            if rtf_i >= len(text_paragraphs):
                break
            target = RTFManipulator._normalize_for_match(orig_line)
            acc = ""
            first_idx = None
            matched = False
            while rtf_i < len(text_paragraphs):
                idx, p_text = text_paragraphs[rtf_i]
                if first_idx is None:
                    first_idx = idx
                acc += p_text
                acc_norm = RTFManipulator._normalize_for_match(acc)
                if acc_norm == target or (
                    target in acc_norm and len(acc_norm) <= len(target) + 40
                ) or (
                    acc_norm and acc_norm in target
                ):
                    mapped[first_idx] = orig_line
                    rtf_i += 1
                    matched = True
                    break
                if len(acc_norm) > len(target) + 80:
                    break
                rtf_i += 1
            if not matched:
                break
        return mapped

    @staticmethod
    def _drop_leading_list_marker_tokens(p_tokens: list) -> list:
        """Drop literal \\bullet/\\tab or leading marker chars leaked into paragraph body."""
        result = list(p_tokens)
        while result:
            item = result[0]
            t_type, t_val = item[0], item[1]
            in_skip = item[2] if len(item) > 2 else False
            if in_skip:
                break
            if t_type == "control":
                val = t_val.strip().lower()
                if val == "\\tab" or val.startswith("\\bullet"):
                    result.pop(0)
                    continue
            if t_type == "text":
                stripped = RTFManipulator._strip_leading_list_marker(t_val)
                if stripped != t_val:
                    if stripped:
                        result[0] = (item[0], stripped, *item[2:])
                    else:
                        result.pop(0)
                        continue
                break
            break
        return result

    @staticmethod
    def _do_rtf_replace(rtf_str: str, new_text: str, new_font: str,
                         original_text: str | None = None,
                         target_lang: str = "",
                         strip_word_list_markers: bool = False) -> str:
        """
        Replace text content in RTF while preserving control words and paragraph structure.
        """
        rtf_str = rtf_str.replace("\x00", "")
        # Find the start of the font table
        fonttbl_start = rtf_str.find(r'{\fonttbl')
        if fonttbl_start == -1:
            raise ValueError("No font table found in RTF")

        # Use brace counting to find the end of the font table
        brace_count = 0
        fonttbl_end = -1
        for i in range(fonttbl_start, len(rtf_str)):
            if rtf_str[i] == '{':
                brace_count += 1
            elif rtf_str[i] == '}':
                brace_count -= 1
                if brace_count == 0:
                    fonttbl_end = i + 1
                    break

        if fonttbl_end == -1:
            raise ValueError("Malformed font table in RTF")

        fonttbl_content = rtf_str[fonttbl_start:fonttbl_end]

        # Find the highest font index
        font_indices = re.findall(r'\\f(\d+)', fonttbl_content)
        max_font_idx = max(int(idx) for idx in font_indices) if font_indices else 0
        new_font_idx = max_font_idx + 1

        # Create new font entry and insert before closing brace of fonttbl
        charset = RTFManipulator._rtf_fcharset_for_lang(target_lang)
        new_font_entry = '{\\f' + str(new_font_idx) + ' \\fnil\\fcharset' + str(charset) + ' ' + new_font + ';}'
        new_fonttbl = fonttbl_content[:-1] + new_font_entry + '}'

        # Replace font table safely without breaking body_start
        body_start = fonttbl_end
        body = rtf_str[body_start:]
        prefix = rtf_str[:fonttbl_start] + new_fonttbl

        # Tokenize the body (codepage from full header before fonttbl slice)
        header_prefix = rtf_str[:fonttbl_start]
        rtf_encoding = RTFManipulator._ansicpg_encoding(rtf_str)
        uc_fallback = RTFManipulator._default_uc_fallback(header_prefix)
        tokens = RTFManipulator._tokenize_rtf(body, hex_encoding=rtf_encoding, initial_uc=uc_fallback)

        # 1. Group tokens into paragraphs by control words containing 'par' or 'line'
        paragraphs = []
        current_paragraph = []
        current_para_is_list = False

        group_depth = 0
        skip_depth = -1
        uc_stack = [uc_fallback]

        root_closed = False
        for token_type, token_value in tokens:
            if root_closed:
                break
            if token_type == 'control':
                if token_value == '{':
                    group_depth += 1
                    uc_stack.append(uc_stack[-1])
                elif token_value == '}':
                    if skip_depth != -1 and group_depth <= skip_depth:
                        skip_depth = -1
                    group_depth -= 1
                    if group_depth < 0:
                        root_closed = True
                    if len(uc_stack) > 1:
                        uc_stack.pop()
                else:
                    val = token_value.strip().lower()
                    m_uc = re.match(r'\\uc(-?\d+)\s?', val)
                    if m_uc:
                        try:
                            uc_stack[-1] = max(0, int(m_uc.group(1)))
                        except ValueError:
                            pass
                    if val.startswith('\\colortbl') or val.startswith('\\stylesheet') or val.startswith('\\info') or val.startswith('\\*') or val.startswith('\\pntext') or val.startswith('\\listtext'):
                        if skip_depth == -1:
                            skip_depth = group_depth
                        if val.startswith('\\pntext') or val.startswith('\\listtext'):
                            current_para_is_list = True

            in_skip = skip_depth != -1
            active_uc = uc_stack[-1]
            out_type = token_type
            out_value = token_value
            if token_type == 'text' and in_skip:
                out_type = 'control'
            elif token_type == 'control' and not in_skip:
                visible_char = RTFManipulator._rtf_visible_control_to_text(token_value)
                if visible_char is not None:
                    out_type = 'text'
                    out_value = visible_char

            is_break = False
            if out_type == 'control':
                val = out_value.strip().lower()
                if RTFManipulator._is_rtf_paragraph_break(val):
                    is_break = True

            if is_break:
                paragraphs.append((current_paragraph, token_value, current_para_is_list))
                current_paragraph = []
                current_para_is_list = False
            else:
                current_paragraph.append((out_type, out_value, in_skip, active_uc))

        paragraphs.append((current_paragraph, None, current_para_is_list))

        # 2. Extract original text lines that contain non-whitespace text
        text_paragraphs = []
        for idx, (p_tokens, _, _list_item) in enumerate(paragraphs):
            p_text_parts = []
            for item in p_tokens:
                t_type = item[0]
                t_val = item[1]
                if t_type == 'text':
                    p_text_parts.append(t_val)
            p_text = ''.join(p_text_parts)
            if p_text.strip():
                text_paragraphs.append((idx, p_text))

        # 3. Split translated text into lines (ignore empty lines to match text_paragraphs)
        translated_lines = RTFManipulator._nonempty_lines(new_text)

        trans_by_text_para = RTFManipulator._build_paragraph_translation_map(
            text_paragraphs, translated_lines, original_text
        )
        if trans_by_text_para is None:
            raise ValueError("Cannot align translation lines to RTF paragraphs safely")

        orig_line_by_para = RTFManipulator._map_paragraphs_to_original_lines(
            text_paragraphs, original_text
        )

        # 4. Map translated lines to original text-containing paragraphs
        new_paragraphs = []

        for idx, (p_tokens, p_break, para_is_list) in enumerate(paragraphs):
            # Check if this paragraph contains text in original
            has_text = idx in trans_by_text_para
            
            if has_text:
                trans_line = trans_by_text_para[idx]
                strip_from_rtf = RTFManipulator._should_strip_word_list_markers(
                    para_is_list, p_tokens
                )
                strip_from_plain = RTFManipulator._should_strip_from_original_plain_line(
                    orig_line_by_para.get(idx)
                )
                should_strip = strip_word_list_markers and (
                    strip_from_rtf or strip_from_plain
                )
                work_tokens = p_tokens
                if should_strip:
                    trans_line = RTFManipulator._strip_leading_list_marker(trans_line)
                    if strip_from_rtf:
                        work_tokens = RTFManipulator._drop_leading_list_marker_tokens(
                            p_tokens
                        )

                # Replace plain text tokens in this paragraph (merge by visual style)
                new_p_tokens = []
                style_runs = RTFManipulator._rtf_build_paragraph_style_runs(work_tokens)
                span_to_chunk = RTFManipulator._rtf_split_translation_by_style_runs(
                    trans_line, style_runs
                )
                font_applied_in_para = False

                for t_idx, item in enumerate(work_tokens):
                    t_type, t_val = item[0], item[1]
                    in_skip = item[2] if len(item) > 2 else False
                    active_uc = item[3] if len(item) > 3 else uc_fallback
                    if t_type == 'text' and t_idx in span_to_chunk:
                        chunk = span_to_chunk[t_idx]
                        if chunk and not font_applied_in_para:
                            new_p_tokens.append(('control', f'\\f{new_font_idx} '))
                            font_applied_in_para = True
                        if chunk:
                            if (
                                new_p_tokens
                                and new_p_tokens[-1][0] == 'control'
                                and RTFManipulator._rtf_needs_control_text_delimiter(
                                    new_p_tokens[-1][1], chunk
                                )
                            ):
                                chunk = " " + chunk
                            escaped = RTFManipulator._escape_rtf_text(
                                chunk, uc_fallback=active_uc
                            )
                            new_p_tokens.append(("text", escaped))
                        else:
                            new_p_tokens.append(("text", ""))
                    elif t_type == 'text':
                        escaped = RTFManipulator._escape_rtf_text(
                            t_val, uc_fallback=active_uc
                        )
                        if (
                            new_p_tokens
                            and new_p_tokens[-1][0] == 'control'
                            and RTFManipulator._rtf_needs_control_text_delimiter(
                                new_p_tokens[-1][1], escaped
                            )
                        ):
                            escaped = " " + escaped
                        new_p_tokens.append((t_type, escaped))
                    elif t_type == 'control':
                        stripped = t_val.strip()
                        if not in_skip:
                            if re.match(r'\\f\d+$', stripped):
                                new_p_tokens.append(('control', f'\\f{new_font_idx} '))
                            elif re.match(r'\\af\d+$', stripped):
                                new_p_tokens.append(('control', f'\\af{new_font_idx} '))
                            else:
                                new_p_tokens.append((t_type, t_val))
                        else:
                            new_p_tokens.append((t_type, t_val))
                    else:
                        new_p_tokens.append((t_type, t_val))
                
                new_paragraphs.append((new_p_tokens, p_break))
            else:
                new_p_tokens = []
                for item in p_tokens:
                    t_type, t_val = item[0], item[1]
                    in_skip = item[2] if len(item) > 2 else False
                    active_uc = item[3] if len(item) > 3 else uc_fallback
                    if t_type == 'text' and not in_skip:
                        escaped = RTFManipulator._escape_rtf_text(
                            t_val, uc_fallback=active_uc
                        )
                        if (
                            new_p_tokens
                            and new_p_tokens[-1][0] == 'control'
                            and RTFManipulator._rtf_needs_control_text_delimiter(
                                new_p_tokens[-1][1], escaped
                            )
                        ):
                            escaped = " " + escaped
                        new_p_tokens.append(('text', escaped))
                    else:
                        new_p_tokens.append((t_type, t_val))
                new_paragraphs.append((new_p_tokens, p_break))

        # Reconstruct body
        reconstructed = []
        for p_tokens, p_break in new_paragraphs:
            for item in p_tokens:
                reconstructed.append(item[1])
            if p_break:
                reconstructed.append(p_break)
                
        return prefix + ''.join(reconstructed)

    @staticmethod
    def _is_rtf_paragraph_break(control: str) -> bool:
        """True for \\par / \\line but not \\pard, \\pararsidN, etc."""
        val = control.strip().lower()
        return re.match(r'\\(?:par|line|cell|nestcell)(?![a-z])', val) is not None

    @staticmethod
    def _default_uc_fallback(rtf_header: str) -> int:
        """Top-level \\ucN in the full header; ignore \\uc inside nested groups."""
        depth = 0
        last_uc = 1
        i = 0
        n = len(rtf_header)
        while i < n:
            ch = rtf_header[i]
            if ch == "{":
                depth += 1
                i += 1
                continue
            if ch == "}":
                depth = max(0, depth - 1)
                i += 1
                continue
            if ch == "\\" and depth <= 1:
                m = re.match(r"\\uc(-?\d+)\s?", rtf_header[i:])
                if m:
                    try:
                        last_uc = max(0, int(m.group(1)))
                    except ValueError:
                        last_uc = 1
                    word_len = len(m.group(0))
                    i += word_len
                    continue
                word = re.match(r"\\[a-zA-Z]+-?\d*\s?", rtf_header[i:])
                if word:
                    i += len(word.group(0))
                    continue
                i += 2
                continue
            i += 1
        return last_uc

    @staticmethod
    def _ansicpg_encoding(rtf_body: str) -> str:
        match = re.search(r'\\ansicpg(\d+)', rtf_body[:2048])
        cp = int(match.group(1)) if match else 1252
        mapping = {
            1252: "cp1252",
            1258: "cp1258",
            936: "gbk",
            932: "cp932",
            949: "cp949",
        }
        return mapping.get(cp, "cp1252")

    @staticmethod
    def _skip_uc_fallback_chars(rtf_body: str, i: int, count: int) -> int:
        """Skip ``count`` ANSI fallback symbols after \\uN without consuming group ``}``."""
        skipped = 0
        length = len(rtf_body)
        while skipped < count and i < length:
            ch = rtf_body[i]
            if ch == '}':
                break
            if ch == '\\':
                if i + 1 < length and rtf_body[i + 1] == "'":
                    i += 4
                    skipped += 1
                    continue
                word_match = re.match(r'\\[a-zA-Z]+-?\d*\s?', rtf_body[i:])
                if word_match:
                    i += len(word_match.group(0))
                    skipped += 1
                    continue
                if i + 1 < length:
                    i += 2
                    skipped += 1
                    continue
                break
            i += 1
            skipped += 1
        return i

    @staticmethod
    def _tokenize_rtf(rtf_body: str, hex_encoding: str | None = None, initial_uc: int | None = None) -> list:
        """
        Tokenize RTF body into (type, value) tuples.
        Types: 'control' (control words/symbols), 'group_open', 'group_close', 'text'
        Special character control words like \\uN and \\'XX are converted to plain 'text' tokens.
        """
        tokens = []
        i = 0
        length = len(rtf_body)
        uc_stack = [initial_uc if initial_uc is not None else RTFManipulator._default_uc_fallback(rtf_body)]
        if hex_encoding is None:
            hex_encoding = RTFManipulator._ansicpg_encoding(rtf_body)

        while i < length:
            ch = rtf_body[i]
            if ch == "\x00":
                i += 1
                continue

            if ch == '{':
                tokens.append(('control', '{'))
                uc_stack.append(uc_stack[-1])
                i += 1
            elif ch == '}':
                tokens.append(('control', '}'))
                if len(uc_stack) > 1:
                    uc_stack.pop()
                i += 1
            elif ch == '\\':
                if i + 1 < length:
                    next_ch = rtf_body[i + 1]
                    if next_ch.isalpha():
                        match = re.match(r'\\([a-zA-Z]+)(-?\d+)?\s?', rtf_body[i:])
                        if match:
                            word = match.group(1).lower()
                            full_match = match.group(0)

                            if word == 'u' and match.group(2):
                                val = int(match.group(2))
                                char = chr(val) if val >= 0 else chr(val + 65536)
                                i += len(full_match)
                                i = RTFManipulator._skip_uc_fallback_chars(
                                    rtf_body, i, uc_stack[-1]
                                )
                                tokens.append(('text', char))
                            elif word == 'uc' and match.group(2):
                                uc_stack[-1] = int(match.group(2))
                                tokens.append(('control', full_match))
                                i += len(full_match)
                            else:
                                tokens.append(('control', full_match))
                                i += len(full_match)
                        else:
                            tokens.append(('control', rtf_body[i:i+2]))
                            i += 2
                    elif next_ch in '\\{}':
                        tokens.append(('text', next_ch))
                        i += 2
                    elif next_ch == "'":
                        hex_buf = bytearray()
                        j = i
                        while j + 3 < length and rtf_body[j] == "\\" and rtf_body[j + 1] == "'":
                            pair = rtf_body[j + 2 : j + 4]
                            if len(pair) != 2 or not all(c in "0123456789abcdefABCDEF" for c in pair):
                                break
                            try:
                                hex_buf.append(int(pair, 16))
                            except ValueError:
                                break
                            j += 4
                        if hex_buf:
                            try:
                                char = hex_buf.decode(hex_encoding, errors="replace")
                            except Exception:
                                char = "?"
                            tokens.append(("text", char))
                            i = j
                        else:
                            tokens.append(("text", "?"))
                            i += 4
                    elif next_ch == '\n' or next_ch == '\r':
                        tokens.append(('control', rtf_body[i:i+2]))
                        i += 2
                    else:
                        tokens.append(('control', rtf_body[i:i+2]))
                        i += 2
                else:
                    tokens.append(('control', '\\'))
                    i += 1
            elif ch in '\r\n':
                i += 1
            else:
                text_start = i
                while i < length and rtf_body[i] not in '\\{}' and rtf_body[i] not in '\r\n':
                    i += 1
                tokens.append(('text', rtf_body[text_start:i]))

        return tokens

    @staticmethod
    def _escape_rtf_text(text: str, uc_fallback: int = 1) -> str:
        """Escape special RTF characters and encode non-ASCII as Unicode escapes."""
        result = []
        for ch in text:
            if ch == '\\':
                result.append('\\\\')
            elif ch == '{':
                result.append('\\{')
            elif ch == '}':
                result.append('\\}')
            elif ch == '\n':
                result.append('\\par ')
            elif ch == '\r':
                continue
            elif ch == '\t':
                result.append('\\tab ')
            elif ord(ch) > 127:
                code = ord(ch)
                repl = ('?' * uc_fallback) if uc_fallback > 0 else ''
                if uc_fallback > 1:
                    result.append(f'\\uc{uc_fallback} ')
                if code > 0xFFFF:
                    code -= 0x10000
                    high = 0xD800 + ((code >> 10) & 0x3FF)
                    low = 0xDC00 + (code & 0x3FF)
                    for surrogate in (high, low):
                        signed = surrogate if surrogate <= 32767 else surrogate - 65536
                        if uc_fallback == 0:
                            result.append(f'\\u{signed} ')
                        else:
                            result.append(f'\\u{signed}{repl}')
                else:
                    signed = code if code <= 32767 else code - 65536
                    if uc_fallback == 0:
                        result.append(f'\\u{signed} ')
                    else:
                        result.append(f'\\u{signed}{repl}')
            else:
                result.append(ch)
        return ''.join(result)

    @staticmethod
    def _create_simple_rtf(text: str, font_name: str) -> str:
        """Create simple RTF when original parsing fails."""
        escaped = RTFManipulator._escape_rtf_text(text)
        return (
            r'{\rtf1\ansi\deff0'
            r'{\fonttbl{\f0 ' + font_name + r';}}'
            r' ' + escaped +
            r'}'
        )
