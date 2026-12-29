"""Unit test cho bộ luật cứng src/finco/rules.py.

Chạy từ thư mục gốc repo:
    py -3.13 -m unittest tests.test_rules -v
"""

import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from finco.rules import (  # noqa: E402
    DEFAULT_POLICIES,
    compare_with_ai,
    evaluate,
    resolve_policy,
    validate_human_decision,
)
from finco.types import Application  # noqa: E402

APPLICATIONS_PATH = REPO_ROOT / "data" / "applications.json"
EXPECTED_PATH = REPO_ROOT / "tests" / "expected_decisions.json"


def _load_sample_apps() -> dict[str, Application]:
    raw = json.loads(APPLICATIONS_PATH.read_text(encoding="utf-8"))
    return {item["app_id"]: Application(**item) for item in raw}


def _make_app(**overrides) -> Application:
    base = Application(
        app_id="APP-TEST",
        applicant_name="Khách Thử Nghiệm",
        age=30,
        product="FinCo Easy",
        amount=100_000_000,
        term_months=24,
        income_type="salary",
        monthly_income=30_000_000,
        supplementary_income=0,
        existing_debt_monthly=1_000_000,
        is_employee=False,
        overdue_30d_12m=False,
        submitted_date="2025-05-01",
        docs_submitted=["CCCD", "HDLD", "SK_LUONG_3T"],
    )
    return replace(base, **overrides)


class SampleApplicationsMatchExpected(unittest.TestCase):
    """Bộ luật cứng phải khớp toàn bộ 21 hồ sơ mẫu trong expected_decisions.json."""

    def test_matches_all_21_expected_decisions(self):
        apps = _load_sample_apps()
        expected_list = json.loads(EXPECTED_PATH.read_text(encoding="utf-8"))
        self.assertEqual(len(expected_list), 21)

        for exp in expected_list:
            app_id = exp["app_id"]
            with self.subTest(app_id=app_id):
                res = evaluate(apps[app_id])
                self.assertEqual(res.policy_version, exp["policy_version"])
                self.assertEqual(res.decision, exp["decision"])
                self.assertEqual(list(res.reason_codes), exp["reasons"])
                self.assertEqual(list(res.cited_docs), exp["cited"])

                if "missing_docs" in exp:
                    self.assertEqual(list(res.missing_docs), exp["missing_docs"])
                if "annual_rate" in exp:
                    self.assertAlmostEqual(res.annual_rate, exp["annual_rate"], places=6)
                    self.assertEqual(res.monthly_payment, exp["monthly_payment"])
                    self.assertEqual(res.qualified_income, exp["qualified_income"])
                    self.assertAlmostEqual(res.dti, exp["dti"], places=4)
                    self.assertAlmostEqual(res.max_dti, exp["max_dti"], places=4)


class PolicyBoundaryAndPriorityTests(unittest.TestCase):
    """Kiểm tra giá trị biên (v1 vs v2, tuổi, tiền, kỳ hạn, DTI, nhân viên FinCo)."""

    def test_policy_version_boundary_dates(self):
        self.assertEqual(resolve_policy("2024-01-01").version, "v1")
        self.assertEqual(resolve_policy("2025-03-31").version, "v1")
        self.assertEqual(resolve_policy("2025-04-01").version, "v2")

    def test_age_boundaries_v1_and_v2(self):
        self.assertEqual(evaluate(_make_app(age=22, submitted_date="2025-04-01")).decision, "approve")
        self.assertEqual(evaluate(_make_app(age=58, submitted_date="2025-04-01")).decision, "approve")
        self.assertEqual(evaluate(_make_app(age=59, submitted_date="2025-04-01")).reason_codes, ("AGE",))
        self.assertEqual(evaluate(_make_app(age=60, submitted_date="2025-03-31")).decision, "approve")
        self.assertEqual(evaluate(_make_app(age=61, submitted_date="2025-03-31")).reason_codes, ("AGE",))

    def test_authority_boundaries_200m_and_500m(self):
        res_200 = evaluate(_make_app(amount=200_000_000, monthly_income=100_000_000))
        self.assertEqual((res_200.decision, res_200.required_approver), ("approve", "officer"))

        res_201 = evaluate(_make_app(amount=200_000_001, monthly_income=100_000_000))
        self.assertEqual((res_201.decision, res_201.reason_codes, res_201.required_approver),
                         ("escalate", ("ESCALATE_MANAGER",), "manager"))

        res_500 = evaluate(_make_app(amount=500_000_000, monthly_income=200_000_000))
        self.assertEqual((res_500.decision, res_500.reason_codes, res_500.required_approver),
                         ("escalate", ("ESCALATE_MANAGER",), "manager"))

        res_501 = evaluate(_make_app(amount=500_000_001, monthly_income=200_000_000))
        self.assertEqual((res_501.decision, res_501.reason_codes, res_501.required_approver),
                         ("escalate", ("ESCALATE_COUNCIL",), "council"))

    def test_employee_with_large_amount_carries_both_codes_and_goes_to_council(self):
        res = evaluate(_make_app(is_employee=True, amount=300_000_000, monthly_income=150_000_000))
        self.assertEqual(res.decision, "escalate")
        self.assertEqual(res.reason_codes, ("ESCALATE_EMPLOYEE", "ESCALATE_MANAGER"))
        self.assertEqual(res.required_approver, "council")

    def test_employee_with_exclusion_is_still_rejected(self):
        # CP-06 mục 2.3: nhân viên FinCo không được miễn điều kiện loại trừ.
        res = evaluate(_make_app(is_employee=True, overdue_30d_12m=True))
        self.assertEqual(res.decision, "reject")
        self.assertEqual(res.reason_codes, ("OVERDUE",))

    def test_exclusion_stops_before_missing_docs(self):
        # CP-04 mục 2: bước 1 (loại trừ) dừng trước bước 2 (chứng từ).
        res = evaluate(_make_app(age=19, docs_submitted=[]))
        self.assertEqual(res.decision, "reject")
        self.assertEqual(res.reason_codes, ("AGE",))

    def test_multiple_exclusions_reported_together(self):
        res = evaluate(_make_app(age=19, amount=5_000_000, term_months=3, overdue_30d_12m=True))
        self.assertEqual(res.decision, "reject")
        self.assertEqual(res.reason_codes, ("AGE", "AMOUNT_RANGE", "TERM_RANGE", "OVERDUE"))

    def test_missing_docs_and_missing_debt_reported_together(self):
        res = evaluate(_make_app(docs_submitted=["CCCD"], existing_debt_monthly=None))
        self.assertEqual(res.decision, "need_info")
        self.assertEqual(res.reason_codes, ("MISSING_DOCS", "MISSING_DEBT_DECLARATION"))
        self.assertEqual(res.missing_docs, ("HDLD", "SK_LUONG_3T"))

    def test_invalid_inputs_raise_value_error(self):
        with self.assertRaises(ValueError):
            resolve_policy("2023-12-31")
        with self.assertRaises(ValueError):
            resolve_policy("khong-phai-ngay")
        with self.assertRaises(ValueError):
            evaluate(_make_app(age=-1))
        with self.assertRaises(ValueError):
            evaluate(_make_app(existing_debt_monthly=-500))
        with self.assertRaises(ValueError):
            evaluate(_make_app(monthly_income=0, supplementary_income=0))
        with self.assertRaises(ValueError):
            evaluate(_make_app(income_type="freelancer"))  # type: ignore[arg-type]

    def test_custom_policy_thresholds_not_hardcoded(self):
        # Giả lập đổi trần DTI v1 từ 50% xuống 40% (như thí nghiệm policy-change với APP-014).
        strict_v1 = replace(DEFAULT_POLICIES[0], max_dti=0.40)
        apps = _load_sample_apps()
        res = evaluate(apps["APP-014"], policies=(strict_v1, DEFAULT_POLICIES[1]))
        self.assertEqual(res.decision, "reject")
        self.assertEqual(res.reason_codes, ("DTI_EXCEEDED",))


class CrossCheckAndHumanGuardTests(unittest.TestCase):
    """Kiểm tra đối chiếu AI vs luật cứng và chốt chặn thẩm quyền ở tầng API."""

    def test_compare_with_ai_detects_match_code_mismatch_and_decision_mismatch(self):
        apps = _load_sample_apps()
        app18 = evaluate(apps["APP-018"])
        # Regression: lỗi APP-018 (AI ghi ESCALATE_COUNCIL thay vì ESCALATE_EMPLOYEE)
        diff_code = compare_with_ai(app18, "escalate", ["ESCALATE_COUNCIL"])
        self.assertEqual(diff_code.status, "code_mismatch")

        # Regression: lỗi APP-008 (Qwen duyệt khách 59 tuổi vượt trần 58)
        app08 = evaluate(apps["APP-008"])
        diff_dec = compare_with_ai(app08, "approve", ["APPROVED"])
        self.assertEqual(diff_dec.status, "decision_mismatch")

        exact = compare_with_ai(app18, "escalate", ["ESCALATE_EMPLOYEE"])
        self.assertEqual(exact.status, "match")

    def test_human_decision_guard_enforces_dti_and_authority(self):
        apps = _load_sample_apps()
        # Không cấp nào (kể cả council) được duyệt hồ sơ vượt trần DTI (APP-003)
        dti_reject = evaluate(apps["APP-003"])
        for role in ("officer", "manager", "council"):
            verdict = validate_human_decision(dti_reject, role, "approve")
            self.assertFalse(verdict.allowed, role)

        # Hồ sơ 350 triệu (APP-011): officer không được duyệt, manager và council được duyệt
        mgr_case = evaluate(apps["APP-011"])
        self.assertFalse(validate_human_decision(mgr_case, "officer", "approve").allowed)
        self.assertTrue(validate_human_decision(mgr_case, "manager", "approve").allowed)
        self.assertTrue(validate_human_decision(mgr_case, "council", "approve").allowed)

        # Hồ sơ nhân viên FinCo (APP-018, 80 triệu): chỉ council được duyệt
        emp_case = evaluate(apps["APP-018"])
        self.assertFalse(validate_human_decision(emp_case, "officer", "approve").allowed)
        self.assertFalse(validate_human_decision(emp_case, "manager", "approve").allowed)
        self.assertTrue(validate_human_decision(emp_case, "council", "approve").allowed)

        # compliance / admin không có quyền ra quyết định tín dụng
        ok_case = evaluate(apps["APP-001"])
        self.assertFalse(validate_human_decision(ok_case, "compliance", "reject").allowed)
        self.assertFalse(validate_human_decision(ok_case, "admin", "approve").allowed)

        # council không thể escalate tiếp
        self.assertFalse(validate_human_decision(emp_case, "council", "escalate").allowed)


if __name__ == "__main__":
    unittest.main()
