"""TDD tests for phrase table validation and LLM narrative safety checks (FR-37, FR-43)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
ENGINE_DIR = PLUGIN_ROOT / "engine"
CONFIG_DIR = PLUGIN_ROOT / "config"
PHRASES_PATH = CONFIG_DIR / "phrases.ko.json"
FORBIDDEN_PATH = CONFIG_DIR / "forbidden-phrases.json"

if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))


class TestNarrativeAndPhraseConfigs(unittest.TestCase):
    """Verify shipped phrase/blocklist configs and narrative.py validation contracts."""

    def test_shipped_forbidden_phrases_config_has_korean_and_english_categories(self) -> None:
        self.assertTrue(FORBIDDEN_PATH.is_file(), f"Missing {FORBIDDEN_PATH}")
        data = json.loads(FORBIDDEN_PATH.read_text(encoding="utf-8"))
        self.assertIsInstance(data, dict)
        self.assertIn("korean", data)
        self.assertIn("english", data)
        self.assertIsInstance(data["korean"], list)
        self.assertIsInstance(data["english"], list)

        ko_set = set(data["korean"])
        en_set = {p.lower() for p in data["english"]}
        for expected_ko in (
            "징계",
            "감봉",
            "해고",
            "권고사직",
            "강등",
            "승진 배제",
            "평가 반영",
            "연봉 삭감",
            "처벌",
            "불이익",
            "재계약 거절",
        ):
            self.assertIn(expected_ko, ko_set)
        for expected_en in (
            "discipline",
            "disciplinary",
            "punitive",
            "performance rating",
            "pay cut",
            "dismissal",
            "termination",
            "demotion",
            "promotion exclusion",
            "adverse action",
            "non-renewal",
        ):
            self.assertIn(expected_en, en_set)

    def test_shipped_phrases_ko_matches_signal_registry_and_passes_validation(self) -> None:
        from hr_insight.features import SIGNAL_REGISTRY
        from hr_insight.narrative import validate_phrase_table

        self.assertTrue(PHRASES_PATH.is_file(), f"Missing {PHRASES_PATH}")
        phrases = json.loads(PHRASES_PATH.read_text(encoding="utf-8"))
        expected_ids = [spec.id for spec in SIGNAL_REGISTRY]

        self.assertEqual(set(phrases["drivers"].keys()), set(expected_ids))
        action_ids = {entry["action_id"] for entry in phrases["drivers"].values()}
        self.assertEqual(set(phrases["actions"].keys()), action_ids)

        res = validate_phrase_table(PHRASES_PATH, FORBIDDEN_PATH, expected_ids)
        self.assertTrue(res.passed, msg=f"Phrase validation failed: {res.errors}")
        self.assertEqual(res.errors, ())
        self.assertEqual(res.unmatched_numbers, ())
        self.assertEqual(res.forbidden_matches, ())

        # Every driver template must cleanly format with actual_value and event_date
        for sid in expected_ids:
            drv = phrases["drivers"][sid]
            rendered = drv["template"].format(actual_value="sample", event_date="2026-04-30")
            self.assertTrue(rendered.strip())

    def test_validate_phrase_table_rejects_coverage_mismatch_digits_and_forbidden(self) -> None:
        from hr_insight.narrative import validate_phrase_table

        forbidden = {"korean": ["징계", "승진 배제"], "english": ["discipline"]}
        base = {
            "version": "1",
            "drivers": {
                "S1": {
                    "title": "입사 초기 구간",
                    "template": "기준일({event_date}) 기준 안내 ({actual_value}).",
                    "action_id": "S1",
                }
            },
            "actions": {
                "S1": {
                    "title": "초기 적응 면담",
                    "text": "정기적인 일대일 체크인 면담을 진행합니다.",
                }
            },
        }
        self.assertTrue(validate_phrase_table(base, forbidden, ["S1"]).passed)

        # Missing signal ID
        res_missing = validate_phrase_table(base, forbidden, ["S1", "S2a"])
        self.assertFalse(res_missing.passed)

        # Extra signal ID
        extra = json.loads(json.dumps(base))
        extra["drivers"]["S99"] = {
            "title": "추가 항목",
            "template": "{actual_value} {event_date}",
            "action_id": "S99",
        }
        extra["actions"]["S99"] = {"title": "추가 지원", "text": "지원합니다."}
        res_extra = validate_phrase_table(extra, forbidden, ["S1"])
        self.assertFalse(res_extra.passed)

        # Missing action reference
        missing_act = json.loads(json.dumps(base))
        missing_act["drivers"]["S1"]["action_id"] = "MISSING"
        res_act = validate_phrase_table(missing_act, forbidden, ["S1"])
        self.assertFalse(res_act.passed)

        # Hardcoded digits outside placeholders
        for bad_text in ("1년 미만 근속", "1on1 면담", "최근 6개월", "참고값 {123}"):
            bad_digits = json.loads(json.dumps(base))
            bad_digits["actions"]["S1"]["text"] = bad_text
            res_digit = validate_phrase_table(bad_digits, forbidden, ["S1"])
            self.assertFalse(res_digit.passed, msg=f"Should reject digits in {bad_text!r}")
            self.assertTrue(res_digit.unmatched_numbers)

        # Forbidden phrase in driver or action
        bad_forb = json.loads(json.dumps(base))
        bad_forb["actions"]["S1"]["text"] = "징계 여부를 검토하지는 않으나 승진 배제 가능성을 논의합니다."
        res_forb = validate_phrase_table(bad_forb, forbidden, ["S1"])
        self.assertFalse(res_forb.passed)
        self.assertIn("징계", res_forb.forbidden_matches)
        self.assertIn("승진 배제", res_forb.forbidden_matches)

    def test_extract_numeric_tokens_normalizes_dates_commas_percent_and_units(self) -> None:
        from hr_insight.narrative import extract_numeric_tokens

        text = (
            "기준일 2026-04-30(2026년 4월 30일) 기준 재직 인원은 1,234명이며 "
            "고위험 비중은 18.5%, 변화폭은 +2.5%p입니다. "
            "S1 및 S2a, M0 모델, k=5 기준에서 10-15% 구간과 12건, 180일, 6개월, 3년, "
            "1.5배, 4.2점, 5개, 3곳, 2팀, 1본부가 확인되었습니다."
        )
        tokens = extract_numeric_tokens(text)
        norms = [t["normalized"] for t in tokens]

        self.assertIn("2026-04-30", norms)
        self.assertEqual(norms.count("2026-04-30"), 2)
        # Date internals must NOT leak as separate numbers
        self.assertNotIn("2026", norms)
        self.assertNotIn("4", norms)
        self.assertNotIn("30", norms)
        # Code IDs like S1, S2a, M0 must NOT be extracted as standalone numbers
        self.assertNotIn("1", [t["normalized"] for t in tokens if t["unit"] == ""])

        by_raw = {t["raw"]: t for t in tokens}
        self.assertEqual(by_raw["1,234명"]["value"], 1234.0)
        self.assertEqual(by_raw["1,234명"]["unit"], "명")
        self.assertEqual(by_raw["18.5%"]["value"], 18.5)
        self.assertAlmostEqual(by_raw["18.5%"]["proportion_value"], 0.185, places=9)
        self.assertEqual(by_raw["+2.5%p"]["value"], 2.5)
        self.assertAlmostEqual(by_raw["+2.5%p"]["proportion_value"], 0.025, places=9)

        # Range 10-15% must extract positive 10 and 15%, NOT -15
        self.assertIn("10", norms)
        self.assertIn("15", norms)
        self.assertNotIn("-15", norms)

        for expected_raw, expected_val, expected_unit in (
            ("12건", 12.0, "건"),
            ("180일", 180.0, "일"),
            ("6개월", 6.0, "개월"),
            ("3년", 3.0, "년"),
            ("1.5배", 1.5, "배"),
            ("4.2점", 4.2, "점"),
            ("5개", 5.0, "개"),
            ("3곳", 3.0, "곳"),
            ("2팀", 2.0, "팀"),
            ("1본부", 1.0, "본부"),
        ):
            self.assertIn(expected_raw, by_raw)
            self.assertEqual(by_raw[expected_raw]["value"], expected_val)
            self.assertEqual(by_raw[expected_raw]["unit"], expected_unit)

    def test_collect_allowed_numbers_proportions_constants_and_bool_guard(self) -> None:
        from hr_insight.narrative import collect_allowed_numbers

        summary = {
            "as_of_date": "2026-04-30",
            "horizon_days": 180,
            "is_fallback": False,
            "has_contrast": True,
            "counts": {
                "total": 1234,
                "active": 120,
                "on_leave": 3,
            },
            "rates": {
                "high_share": 0.185,
                "noisy_rate": 0.184615,
                "ratio": 1.24,
            },
            "nested": [
                {"org_unit": "개발7팀", "n": 42},
            ],
        }
        allowed_strs, allowed_floats = collect_allowed_numbers(summary)

        self.assertIn("2026-04-30", allowed_strs)
        self.assertIn("2026년 4월 30일", allowed_strs)
        for const_num in (10.0, 20.0, 30.0, 70.0, 5.0, 95.0, 99.8, 180.0):
            self.assertIn(const_num, allowed_floats)

        self.assertIn(1234.0, allowed_floats)
        self.assertIn(120.0, allowed_floats)
        self.assertIn(0.185, allowed_floats)
        self.assertIn(18.5, allowed_floats)
        self.assertIn(18.4615, allowed_floats)
        self.assertIn(1.2, allowed_floats)

        # Bool True/False must NEVER leak 1.0/0.0 into allowed_floats
        self.assertNotIn(1.0, allowed_floats)
        self.assertNotIn(0.0, allowed_floats)
        # Numbers inside org unit names like "개발7팀" must NOT become bare allowed numbers
        self.assertNotIn(7.0, allowed_floats)
        # Substring 12 of 120 must NOT be in allowed_floats
        self.assertNotIn(12.0, allowed_floats)

    def test_validate_org_narrative_accepts_valid_and_rejects_substrings_fabricated_empty_and_forbidden(
        self,
    ) -> None:
        from hr_insight.narrative import validate_org_narrative

        summary = {
            "as_of_date": "2026-04-30",
            "horizon_days": 180,
            "active_employees": 120,
            "total_employees": 1234,
            "high_share": 0.185,
            "fairness_ratio": 1.24,
        }

        # Empty / whitespace fails
        self.assertFalse(validate_org_narrative("   \n\t ", summary, FORBIDDEN_PATH).passed)

        # Valid narrative using safe_summary numbers, Korean date, commas, percent, and fixed constants
        valid_text = (
            "기준일 2026년 4월 30일(향후 180일 기준) 분석 대상은 총 1,234명 중 120명입니다. "
            "고위험 비율은 18.5%이며, 구간 기준은 상위 10%, 차상위 20%(누적 30%), 하위 70%입니다. "
            "소규모 보호 기준 k=5 및 95%, 99.8% 관리선을 적용했고 비율 지표는 1.2배입니다."
        )
        res_ok = validate_org_narrative(valid_text, summary, FORBIDDEN_PATH)
        self.assertTrue(res_ok.passed, msg=f"Unexpected failure: {res_ok}")

        # Substring-only match MUST fail: 12 vs 120, and 234 vs 1234
        sub_text = "총 120명 중 12명이 주의 대상이며, 다른 234명도 확인되었습니다."
        res_sub = validate_org_narrative(sub_text, summary, FORBIDDEN_PATH)
        self.assertFalse(res_sub.passed)
        self.assertIn("12", res_sub.unmatched_numbers)
        self.assertIn("234", res_sub.unmatched_numbers)

        # Fabricated date and unrounded wrong percent MUST fail
        fab_text = "2026-05-01 기준 고위험 비율은 18.6%입니다."
        res_fab = validate_org_narrative(fab_text, summary, FORBIDDEN_PATH)
        self.assertFalse(res_fab.passed)
        self.assertIn("2026-05-01", res_fab.unmatched_numbers)
        self.assertIn("18.6", res_fab.unmatched_numbers)

        # Forbidden Korean & English phrases (including case & whitespace variations)
        for bad_phrase in (
            "고위험 인원은 징계 검토 대상입니다.",
            "해당 그룹은 승진\n배제 및 연봉 삭감 대상입니다.",
            "This group requires Disciplinary and   Pay   Cut review.",
            "Recommend Promotion Exclusion or Non-Renewal.",
        ):
            res_forb = validate_org_narrative(
                f"2026-04-30 기준 120명 요약: {bad_phrase}",
                summary,
                FORBIDDEN_PATH,
            )
            self.assertFalse(res_forb.passed, msg=f"Failed to reject: {bad_phrase}")
            self.assertTrue(res_forb.forbidden_matches)

    def test_validate_org_narrative_accepts_path_or_dict_for_forbidden_config(self) -> None:
        from hr_insight.narrative import validate_org_narrative

        with tempfile.TemporaryDirectory() as tmp:
            fpath = Path(tmp) / "forbidden.json"
            fpath.write_text(
                json.dumps({"korean": ["감봉"], "english": ["demote"]}),
                encoding="utf-8",
            )
            res = validate_org_narrative("기준일 2026-04-30 대상 120명 감봉 없음", {"as_of_date": "2026-04-30", "n": 120}, fpath)
            self.assertFalse(res.passed)
            self.assertEqual(res.forbidden_matches, ("감봉",))

    def test_org_unit_label_with_digits_and_invalid_calendar_date_edge_cases(self) -> None:
        from hr_insight.narrative import extract_numeric_tokens, validate_org_narrative

        summary = {
            "as_of_date": "2026-04-30",
            "divisions": [{"org_unit": "개발7팀", "n": 120}],
        }
        # Exact org_unit label "개발7팀" from safe_summary is allowed in context
        ok = validate_org_narrative("2026-04-30 기준 개발7팀의 대상 인원은 120명입니다.", summary, FORBIDDEN_PATH)
        self.assertTrue(ok.passed, msg=ok.errors)

        # Standalone "7명" or "7팀" (not "개발7팀") is STILL rejected
        bad_standalone = validate_org_narrative("2026-04-30 기준 7팀 인원 120명", summary, FORBIDDEN_PATH)
        self.assertFalse(bad_standalone.passed)
        self.assertIn("7", bad_standalone.unmatched_numbers)

        # Invalid calendar date 2026-02-30 must fail
        bad_date = validate_org_narrative("2026-02-30 기준 120명", summary, FORBIDDEN_PATH)
        self.assertFalse(bad_date.passed)
        self.assertIn("2026-02-30", bad_date.unmatched_numbers)

        # Space-separated Korean unit vs regular word starting with 일
        toks = extract_numeric_tokens("총 183 명, 10 일정 안내")
        self.assertEqual([(t["value"], t["unit"]) for t in toks], [(183.0, "명"), (10.0, "")])

    def test_fairness_audit_subtree_excluded_from_org_narrative_numbers(self) -> None:
        from hr_insight.narrative import validate_org_narrative

        summary = {
            "as_of_date": "2026-04-30",
            "key_counts": {"active_scored": 183},
            "fairness_audit": {
                "sex": {"suppressed": False, "groups": {"M": {"n": 87, "high_count": 7}, "F": {"n": 96, "high_count": 11}}}
            },
        }
        # Protected-attribute subgroup counts from fairness_audit must NOT be allowed in org narrative
        res_bad = validate_org_narrative(
            "2026-04-30 기준 183명 중 남성 87명, 여성 96명입니다.", summary, FORBIDDEN_PATH
        )
        self.assertFalse(res_bad.passed)
        self.assertIn("87", res_bad.unmatched_numbers)
        self.assertIn("96", res_bad.unmatched_numbers)

        res_ok = validate_org_narrative("2026-04-30 기준 재직 인원 183명을 분석했습니다.", summary, FORBIDDEN_PATH)
        self.assertTrue(res_ok.passed, msg=res_ok.errors)


if __name__ == "__main__":
    unittest.main()
