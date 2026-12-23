"""Issue #103: numbered list markers must not shift during L5 layout heal."""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

from translation.layout import (
    _split_logical_lines,
    align_translated_line_structure_with_meta,
    finalize_translation_output,
    split_into_sentences,
)

SOURCE = """수신 : 김진홍 수석님
 
안녕하세요. 품질팀 원홍주입니다.
업무 도움주심에 감사드리며
 
메일 주신 중량 상이 사유 관련 히스토리는 이해했습니다만,
PR Test plan 항목 중 "제품 중량" 관련항목은 아래와 같습니다. 대응방안 추가 검토 요청드립니다.
 
1. MRT verification Test : Net/Gross 중량 사양
2. OQC Report : 제품 실측값 관리 → NG Report 발행
3. CS Verification / Specification Inspection Report : 사양 정합 → 사양정합 불합격
4. Outward Prints Check List : 사양 정합 → 사양정합 불합격
5. Users Manual Evaluation(QA Only) : 메뉴얼/실물 정합 → 실물정합 불합격
 
이상입니다."""

# Gemini-shaped Vietnamese: numbered items intact, but two source lines merged.
MERGED_GEMINI_VI = """Kính gửi: Chuyên viên cao cấp Kim Jin-hong

Xin chào anh. Tôi là Won Hong-joo thuộc Đội Quản lý Chất lượng.
Cảm ơn anh đã hỗ trợ công việc.

Tôi đã hiểu lịch sử liên quan đến nguyên nhân sai lệch trọng lượng mà anh đã đề cập trong email, tuy nhiên, mục "Trọng lượng sản phẩm" trong các hạng mục của Kế hoạch Kiểm tra PR (PR Test plan) bao gồm các nội dung dưới đây. Đề nghị anh xem xét bổ sung phương án đối phó.

1. MRT verification Test: Thông số kỹ thuật trọng lượng Net/Gross
2. OQC Report: Quản lý giá trị đo thực tế của sản phẩm → Phát hành Báo cáo NG (NG Report)
3. CS Verification / Specification Inspection Report: Khớp thông số kỹ thuật → Không đạt do không khớp thông số
4. Outward Prints Check List: Khớp thông số kỹ thuật → Không đạt do không khớp thông số
5. Users Manual Evaluation(QA Only): Khớp sách hướng dẫn/sản phẩm thực tế → Không đạt do không khớp sản phẩm thực tế

Trân trọng."""


class TestNumberedListSentenceSplit(unittest.TestCase):
    def test_numbered_markers_stay_with_item_text(self):
        text = (
            "Please review. 1. MRT verification Test: Net/Gross "
            "2. OQC Report: measured values 3. CS Verification: spec match"
        )
        self.assertEqual(
            split_into_sentences(text),
            [
                "Please review.",
                "1. MRT verification Test: Net/Gross",
                "2. OQC Report: measured values",
                "3. CS Verification: spec match",
            ],
        )

    def test_plain_sentences_still_split(self):
        self.assertEqual(
            split_into_sentences("Line one. Line two. Line three."),
            ["Line one.", "Line two.", "Line three."],
        )

    def test_decimal_numbers_are_not_markers(self):
        self.assertEqual(
            split_into_sentences("Deploy version 2.0 on Wednesday. Notify support."),
            ["Deploy version 2.0 on Wednesday.", "Notify support."],
        )


class TestNumberedListLayoutHeal(unittest.TestCase):
    def test_issue_103_merged_gemini_keeps_markers_at_line_start(self):
        aligned, mismatch = align_translated_line_structure_with_meta(
            SOURCE, MERGED_GEMINI_VI
        )
        self.assertTrue(mismatch)
        lines = aligned.split("\n")
        numbered = [
            line
            for line in lines
            if line.strip()[:2] in {"1.", "2.", "3.", "4.", "5."}
        ]
        self.assertEqual(len(numbered), 5)
        self.assertTrue(numbered[0].startswith("1. MRT verification Test"))
        self.assertTrue(numbered[1].startswith("2. OQC Report"))
        self.assertTrue(numbered[2].startswith("3. CS Verification"))
        self.assertTrue(numbered[3].startswith("4. Outward Prints Check List"))
        self.assertTrue(numbered[4].startswith("5. Users Manual Evaluation"))
        self.assertNotRegex(aligned, r"(?m)^1\.\s*$")
        self.assertNotRegex(aligned, r"(?m).+\s[2-5]\.\s*$")

    def test_finalize_translation_output_issue_103(self):
        text, *_ = finalize_translation_output(
            SOURCE,
            text=MERGED_GEMINI_VI,
            provider="gemini",
        )
        self.assertIn("\n1. MRT verification Test", text)
        self.assertNotIn("Net/Gross 2.", text)
        self.assertNotIn("NG Report) 3.", text)

    def _orig_blank_indices(self) -> list[int]:
        return [
            i
            for i, line in enumerate(_split_logical_lines(SOURCE))
            if not line.strip()
        ]

    def test_issue_107_blank_lines_match_source_for_merged_gemini(self):
        """Blank lines must not drift around a 1..N list when the header is merged."""
        aligned, _ = align_translated_line_structure_with_meta(
            SOURCE, MERGED_GEMINI_VI
        )
        aligned_blanks = [
            i
            for i, line in enumerate(_split_logical_lines(aligned))
            if not line.strip()
        ]
        self.assertEqual(aligned_blanks, self._orig_blank_indices())
        lines = _split_logical_lines(aligned)
        self.assertTrue(lines[8].startswith("1. MRT verification Test"))
        self.assertTrue(lines[12].startswith("5. Users Manual Evaluation"))
        self.assertEqual(lines[14].strip(), "Trân trọng.")
        self.assertNotIn("\n\n2. OQC", aligned)

    def test_issue_107_single_merged_header_line_maps_on_wrapped_source(self):
        """Comma-wrapped Korean lines map to one model line without shifting list blanks."""
        trans = """Kính gửi: Chuyên viên cấp cao Kim Jin-hong

Xin chào anh/chị, tôi là Won Hong-joo thuộc bộ phận Quản lý Chất lượng.
Cảm ơn anh/chị đã hỗ trợ công việc.

Tôi đã hiểu về diễn biến liên quan đến nguyên nhân lệch trọng lượng mà anh/chị đã đề cập trong email, tuy nhiên, các hạng mục liên quan đến "trọng lượng sản phẩm" trong danh mục Kế hoạch Kiểm tra PR (PR Test plan) bao gồm các nội dung dưới đây. Tôi xin đề nghị xem xét bổ sung phương án ứng phó.

1. MRT verification Test: Thông số kỹ thuật trọng lượng Net/Gross
2. OQC Report: Quản lý giá trị đo thực tế của sản phẩm → Phát hành NG Report
3. CS Verification / Specification Inspection Report: Khớp thông số kỹ thuật → Không đạt do không khớp thông số kỹ thuật
4. Outward Prints Check List: Khớp thông số kỹ thuật → Không đạt do không khớp thông số kỹ thuật
5. Users Manual Evaluation(QA Only): Khớp giữa sách hướng dẫn và sản phẩm thực tế → Không đạt do sản phẩm thực tế không khớp

Trân trọng."""
        aligned, _ = align_translated_line_structure_with_meta(SOURCE, trans)
        aligned_blanks = [
            i
            for i, line in enumerate(_split_logical_lines(aligned))
            if not line.strip()
        ]
        self.assertEqual(aligned_blanks, self._orig_blank_indices())


if __name__ == "__main__":
    unittest.main()
