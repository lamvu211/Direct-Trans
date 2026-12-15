"""Office clipboard, Word RTF, and PowerPoint paste regressions."""

from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import patch

import win32con

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

from clipboard_util import ClipboardUtil, RTFManipulator


def _rtf_body_visible_text(rtf_str: str) -> str:
    fonttbl_start = rtf_str.find(r"{\fonttbl")
    if fonttbl_start == -1:
        return ""
    brace_count = 0
    fonttbl_end = -1
    for i in range(fonttbl_start, len(rtf_str)):
        if rtf_str[i] == "{":
            brace_count += 1
        elif rtf_str[i] == "}":
            brace_count -= 1
            if brace_count == 0:
                fonttbl_end = i + 1
                break
    header_prefix = rtf_str[:fonttbl_start]
    body = rtf_str[fonttbl_end:]
    uc = RTFManipulator._default_uc_fallback(header_prefix)
    enc = RTFManipulator._ansicpg_encoding(rtf_str)
    tokens = RTFManipulator._tokenize_rtf(body, hex_encoding=enc, initial_uc=uc)
    return "".join(v for t, v in tokens if t == "text")


class TestReadClipboardSafeFormats(unittest.TestCase):
    @patch("win32clipboard.CloseClipboard")
    @patch("win32clipboard.OpenClipboard")
    @patch("win32clipboard.GetClipboardData")
    @patch("win32clipboard.GetClipboardFormatName", return_value="")
    @patch("win32clipboard.EnumClipboardFormats")
    def test_no_get_clipboard_data_on_unsafe_formats(
        self, enum_fmt, _name, get_data, _open, _close
    ):
        cf_enhmeta = 14
        cf_metafilepict = 3
        ole_fmt = 49999
        formats = [win32con.CF_UNICODETEXT, cf_enhmeta, cf_metafilepict, ole_fmt]

        def enum_side_effect(prev: int) -> int:
            if prev == 0:
                return formats[0]
            try:
                idx = formats.index(prev)
                return formats[idx + 1] if idx + 1 < len(formats) else 0
            except ValueError:
                return 0

        enum_fmt.side_effect = enum_side_effect
        get_data.return_value = "safe"

        data, _hints = ClipboardUtil._read_clipboard()
        self.assertIn(win32con.CF_UNICODETEXT, data)
        get_data.assert_called_once_with(win32con.CF_UNICODETEXT)


class TestWmCopyOnlyEmEdit(unittest.TestCase):
    @patch("input_util.send_ctrl_c_sendinput")
    @patch("selection_util.is_wechat_foreground", return_value=False)
    @patch("input_util.release_modifier_keys")
    @patch("selection_util.is_em_edit_hwnd", return_value=False)
    @patch("selection_util._foreground_focus_hwnd", return_value=0x1000)
    def test_skips_wm_copy_for_word_excel_ppt(
        self, _fg, _em, _rel, _wc, sendinput
    ):
        with patch("selection_util._send_message_timeout") as wm_copy:
            ClipboardUtil._copy_selection_to_clipboard()
        wm_copy.assert_not_called()
        sendinput.assert_called_once()

    @patch("input_util.send_ctrl_c_sendinput")
    @patch("selection_util.is_wechat_foreground", return_value=False)
    @patch("input_util.release_modifier_keys")
    @patch("selection_util.is_em_edit_hwnd", return_value=True)
    @patch("selection_util._foreground_focus_hwnd", return_value=0x1000)
    def test_skips_wm_copy_when_office_edit_hwnd(
        self, _fg, _em, _rel, _wc, sendinput
    ):
        """Excel in-cell editor is class Edit — WM_COPY must not run (printer dialog)."""
        for proc in ("excel.exe", "winword.exe", "powerpnt.exe"):
            with self.subTest(proc=proc):
                with patch(
                    "selection_util.foreground_process_basename",
                    return_value=proc,
                ):
                    with patch(
                        "selection_util.hwnd_process_basename", return_value=proc
                    ):
                        with patch("selection_util._send_message_timeout") as wm_copy:
                            ClipboardUtil._copy_selection_to_clipboard()
                wm_copy.assert_not_called()
        sendinput.assert_called()


class TestWordRtfOfficeBugs(unittest.TestCase):
    def test_trailing_nul_stays_inside_root_group(self):
        original = "a" * 80
        translated = "b" * 103
        rtf_str = (
            r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}"
            + r"\pard\f0 "
            + original
            + r"\par}"
            + "\x00\x00"
        )
        out = RTFManipulator._do_rtf_replace(
            rtf_str, translated, "Arial", original_text=original
        )
        self.assertEqual(translated, _rtf_body_visible_text(out).strip())
        self.assertNotIn("\x00", out)
        self.assertTrue(out.rstrip().endswith("}"))


    def test_delimiter_false_when_control_already_has_trailing_space(self):
        self.assertFalse(
            RTFManipulator._rtf_needs_control_text_delimiter(r"\f1 ", " tài liệu")
        )

    def test_b0_to_translated_phrase_with_spaces(self):
        rtf = (
            r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}"
            r"\f0\b 12345678\b0\u36039?\u26009?}"
        )
        original = _rtf_body_visible_text(rtf)
        translated = "chuẩn bị tài liệu"
        out = RTFManipulator._do_rtf_replace(
            rtf, translated, "Arial", original_text=original
        )
        self.assertEqual(_rtf_body_visible_text(out), translated)

    def test_ulnone_to_bold_docs_not_fused(self):
        rtf = (
            r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}"
            r"\f0\ul bold\ulnone\u36039?\u26009?}"
        )
        original = _rtf_body_visible_text(rtf)
        out = RTFManipulator._do_rtf_replace(
            rtf, "bold docs", "Arial", original_text=original
        )
        self.assertEqual(_rtf_body_visible_text(out), "bold docs")

    def test_f0_with_trailing_space_no_extra_leading_space(self):
        rtf = r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}\pard\f0 chào\par}"
        original = _rtf_body_visible_text(rtf)
        out = RTFManipulator._do_rtf_replace(
            rtf, "xin chào", "Arial", original_text=original
        )
        visible = _rtf_body_visible_text(out)
        self.assertEqual(visible, "xin chào")
        self.assertFalse(visible.startswith(" "))

    def test_rtf_needs_delimiter_for_leading_space_after_font(self):
        self.assertTrue(
            RTFManipulator._rtf_needs_control_text_delimiter(r"\b0", " tài liệu")
        )

    def test_translated_leading_space_after_font_control(self):
        rtf = r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}\pard\f0 Body\par}"
        out = RTFManipulator._do_rtf_replace(
            rtf, " lead", "Arial", original_text="Body"
        )
        visible = _rtf_body_visible_text(out)
        self.assertIn("lead", visible)
        self.assertIn(" ", out.split("lead")[0][-3:])

    def test_single_table_cell_replaces_one_paragraph(self):
        rtf = r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}\pard\f0 Cell1\cell}"
        out = RTFManipulator.replace_text_preserve_format(
            rtf.encode("latin-1"), "C1", "en", original_text="Cell1"
        ).decode("latin-1", errors="replace")
        self.assertEqual(_rtf_body_visible_text(out).strip(), "C1")

    def test_multi_table_cells_map_two_lines(self):
        rtf = r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}\pard\f0 A\cell B\cell\par}"
        out = RTFManipulator._do_rtf_replace(
            rtf, "A1\nB1", "Arial", original_text="A\nB"
        )
        visible = _rtf_body_visible_text(out)
        self.assertIn("A1", visible)
        self.assertIn("B1", visible)



class TestKoreanWordRtfStyleRunMerge(unittest.TestCase):
    """Word Korean paragraphs split across dbch/loch runs must not chop English mid-word."""

    def _korean_sentence_rtf(self) -> str:
        return (
            r"{\rtf1\ansi\deff0{\fonttbl{\f0\fswiss Arial;}{\f1\fmodern Malgun Gothic;}}"
            r"\pard\lang1042\insrsid123 \dbch\af1\hich\af0\loch\f0\insrsid456 "
            r"\dbch\f1\u51060?\dbch\f1\u48292?\loch\f0  "
            r"\dbch\f1\u51452?\loch\f0  "
            r"\dbch\f1\u44592?\dbch\f1\u50836?\dbch\f1\u51068?\dbch\f1\u44620?\dbch\f1\u51648?\loch\f0  "
            r"\dbch\f1\u52509?\dbch\f1\u51333?\loch\f0  "
            r"\dbch\f1\u44160?\dbch\f1\u53664?\loch\f0  "
            r"\dbch\f1\u48372?\dbch\f1\u44256?\dbch\f1\u49436?\dbch\f1\u47484?\loch\f0  "
            r"\dbch\f1\u51228?\dbch\f1\u52636?\dbch\f1\u54644?\loch\f0  "
            r"\dbch\f1\u51452?\dbch\f1\u49464?\dbch\f1\u50836?\loch\f0 .\par}"
        )

    def test_uniform_korean_dbch_loch_no_midword_spaces(self):
        rtf = self._korean_sentence_rtf()
        original = _rtf_body_visible_text(rtf)
        translated = "Please submit the final review report by this Friday."
        out = RTFManipulator._do_rtf_replace(
            rtf, translated, "Segoe UI", original_text=original
        )
        visible = _rtf_body_visible_text(out)
        self.assertEqual(visible.strip(), translated)
        self.assertNotIn("  ", visible)
        self.assertNotIn("Plea se", visible)

    def test_bold_grey_prefix_plus_korean_runs(self):
        rtf = (
            r"{\rtf1\ansi\deff0{\fonttbl{\f0\fswiss Arial;}}\pard"
            r"\b\cf2\lang1033 Korean:\b0\cf0\plain  "
            + self._korean_sentence_rtf().split(r"\pard", 1)[1]
        )
        original = _rtf_body_visible_text(rtf)
        translated = (
            "Korean: Please submit the final review report by this Friday."
        )
        out = RTFManipulator._do_rtf_replace(
            rtf, translated, "Segoe UI", original_text=original
        )
        visible = _rtf_body_visible_text(out)
        self.assertEqual(visible.strip(), translated)
        self.assertIn(r"\b", out)
        self.assertNotIn("Plea se", visible)

    def test_bold_regular_english_splits_on_word_boundary(self):
        rtf = (
            r"{\rtf1\ansi\deff0{\fonttbl{\f0 Arial;}}\pard"
            r"\b Please\b0  submit the final review report by this Friday.\par}"
        )
        original = _rtf_body_visible_text(rtf)
        translated = "Kindly deliver the complete review dossier before Friday."
        out = RTFManipulator._do_rtf_replace(
            rtf, translated, "Arial", original_text=original
        )
        visible = _rtf_body_visible_text(out)
        self.assertNotIn("Kind ly", visible)
        self.assertNotIn("deliv er", visible)
        self.assertGreater(len(visible.split()), 3)




class TestQaRtfStyleRunScoping(unittest.TestCase):
    """QA regressions for RTF group scoping and whitespace between style runs."""

    def test_bold_group_does_not_bleed_into_following_text(self):
        rtf = (
            r"{\rtf1\ansi\deff0{\fonttbl{\f0 Arial;}}\pard"
            r"{\b Bold} regular text here.\par}"
        )
        original = _rtf_body_visible_text(rtf)
        translated = "Gras regular text here."
        out = RTFManipulator._do_rtf_replace(
            rtf, translated, "Arial", original_text=original
        )
        visible = _rtf_body_visible_text(out)
        self.assertIn("regular", visible)
        parts = out.split(r"{\b")
        tail = parts[-1] if len(parts) > 1 else out
        self.assertNotIn(r"\b", tail.split("regular", 1)[0])

    def test_hello_bold_world_today_restores_regular(self):
        rtf = (
            r"{\rtf1\ansi\deff0{\fonttbl{\f0 Arial;}}\pard"
            r"Hello {\b world} today.\par}"
        )
        original = _rtf_body_visible_text(rtf)
        translated = "Hi bold piece today."
        out = RTFManipulator._do_rtf_replace(
            rtf, translated, "Arial", original_text=original
        )
        visible = _rtf_body_visible_text(out)
        self.assertIn("today", visible)
        self.assertNotIn("bold", visible.lower().replace("bold piece", ""))

    def test_bold_italic_no_double_spaces(self):
        rtf = (
            r"{\rtf1\ansi\deff0{\fonttbl{\f0 Arial;}}\pard"
            r"\b Bold\b0  \i Italic\i0\par}"
        )
        original = _rtf_body_visible_text(rtf)
        translated = "In dam In nghieng"
        out = RTFManipulator._do_rtf_replace(
            rtf, translated, "Arial", original_text=original
        )
        visible = _rtf_body_visible_text(out)
        self.assertEqual(visible.strip(), translated)
        self.assertNotIn("  ", visible)

    def test_leading_whitespace_before_korean_preserved(self):
        rtf = (
            r"{\rtf1\ansi\deff0{\fonttbl{\f0 Arial;}}\pard"
            r"\loch\f0  \dbch\f0\u51060?\dbch\f0\u48292?\loch\f0  "
            r"\dbch\f0\u51452?\par}"
        )
        original = _rtf_body_visible_text(rtf)
        translated = " this week"
        out = RTFManipulator._do_rtf_replace(
            rtf, translated, "Arial", original_text=original
        )
        visible = _rtf_body_visible_text(out)
        self.assertEqual(visible, translated)

    def test_apply_control_ignores_prefix_collision_words(self):
        state = RTFManipulator._rtf_default_visual_state()
        for ctrl in (r"\insrsid456", r"\intbl", r"\bkmkstart", r"\brdrb", r"\box"):
            s = RTFManipulator._rtf_default_visual_state()
            RTFManipulator._rtf_apply_control_to_visual_state(s, ctrl)
            self.assertEqual(s, state)

    def test_korean_insrsid_mid_sentence_single_merged_run(self):
        rtf = (
            r"{\rtf1\ansi\deff0{\fonttbl{\f0 Arial;}{\f1 Malgun Gothic;}}"
            r"\pard\dbch\f1\u51060?\loch\f0  \insrsid456 "
            r"\dbch\f1\u51452?\loch\f0  \dbch\f1\u44592?\par}"
        )
        original = _rtf_body_visible_text(rtf)
        translated = "this week by"
        out = RTFManipulator._do_rtf_replace(
            rtf, translated, "Segoe UI", original_text=original
        )
        visible = _rtf_body_visible_text(out)
        self.assertEqual(visible.strip(), translated)
        self.assertNotIn("thi s", visible)
        self.assertNotIn("  ", visible)

    def test_b1_toggle_distinct_from_regular(self):
        rtf = (
            r"{\rtf1\ansi\deff0{\fonttbl{\f0 Arial;}}\pard"
            r"\b1 Bold\b0  regular\par}"
        )
        original = _rtf_body_visible_text(rtf)
        translated = "Dam regular"
        out = RTFManipulator._do_rtf_replace(
            rtf, translated, "Arial", original_text=original
        )
        visible = _rtf_body_visible_text(out)
        self.assertEqual(visible.strip(), translated)
        self.assertIn(r"\b1", out)
        self.assertIn("regular", visible)


class TestPowerPointCrlfPaste(unittest.TestCase):
    def test_ppt_unicode_multiline_uses_crlf(self):
        out = ClipboardUtil._format_clipboard_paste_text(
            "line1\nline2",
            "l1\nl2",
            {"excel": False},
            True,
            fg_process="POWERPNT.EXE",
        )
        self.assertEqual(out, "line1\r\nline2")

    def test_excel_unicode_multiline_stays_lf(self):
        out = ClipboardUtil._format_clipboard_paste_text(
            "one\ntwo", "one\ntwo", {"excel": True}, True, fg_process="excel.exe"
        )
        self.assertEqual(out, "one\ntwo")


if __name__ == "__main__":
    unittest.main()



