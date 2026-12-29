"""rules.py phải khớp đáp án chuẩn của 21 hồ sơ mẫu, và thresholds.json phải khớp văn bản chính sách."""

import json
import re
import sys
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from finco import rules  # noqa: E402
from finco.rag.loader import load_all_policies  # noqa: E402
from finco.types import Application  # noqa: E402

APPS = {a["app_id"]: Application(**a) for a in json.loads((ROOT / "data/applications.json").read_text(encoding="utf-8"))}
EXPECTED = json.loads((ROOT / "tests/expected_decisions.json").read_text(encoding="utf-8"))
GOOD = replace(APPS["APP-001"], submitted_date="2026-01-05")  # lương 20 triệu, vay 60 triệu trong 24 tháng, v2


class TestSampleApplications(unittest.TestCase):
    def test_all_21_match(self):
        self.assertEqual(len(EXPECTED), 21)
        for e in EXPECTED:
            with self.subTest(e["app_id"]):
                r = rules.evaluate(APPS[e["app_id"]])
                self.assertEqual((r.decision, sorted(r.reason_codes)), (e["decision"], sorted(e["reasons"])))
                self.assertEqual(list(r.missing_docs), e.get("missing_docs") or [])
                if r.figures:
                    self.assertEqual((r.figures.payment, r.figures.income), (e["monthly_payment"], e["qualified_income"]))
                    self.assertAlmostEqual(r.figures.total / r.figures.income, e["dti"], places=4)
                    self.assertEqual(r.max_dti_percent / 100, e["max_dti"])
                    cited = {c.replace("@", " ").split()[0] for c in e["cited"]}
                    self.assertEqual({c.split()[0] for c in r.cited_docs}, cited)
                self.assertIn(f"CP-01 {e['policy_version']}", r.cited_docs)


class TestBoundaries(unittest.TestCase):
    def check(self, decision, level, code, **over):
        r = rules.evaluate(replace(GOOD, **over))
        self.assertEqual((r.decision, r.level, r.reason_codes), (decision, level, [code]), over)

    def test_authority(self):
        rich = {"monthly_income": 200_000_000, "term_months": 48}
        self.check("approve", "officer", "APPROVED", amount=200_000_000, **rich)
        self.check("escalate", "manager", "ESCALATE_MANAGER", amount=200_000_001, **rich)
        self.check("escalate", "manager", "ESCALATE_MANAGER", amount=500_000_000, **rich)
        self.check("escalate", "council", "ESCALATE_COUNCIL", amount=500_000_001, **rich)
        self.check("escalate", "council", "ESCALATE_EMPLOYEE", amount=20_000_000, is_employee=True, **rich)

    def test_exclusions(self):
        self.check("approve", "officer", "APPROVED", age=58)
        self.check("reject", None, "AGE", age=59)
        self.check("reject", None, "AGE", age=21)
        self.check("reject", None, "AMOUNT_RANGE", amount=9_999_999)
        self.check("reject", None, "TERM_RANGE", term_months=49)
        self.check("reject", None, "OVERDUE", overdue_30d_12m=True)
        both = rules.evaluate(replace(GOOD, age=70, term_months=60))
        self.assertEqual(both.reason_codes, ["AGE", "TERM_RANGE"])

    def test_order_of_steps(self):
        # Thiếu chứng từ được xét trước DTI; loại trừ được xét trước chứng từ.
        broke = {"monthly_income": 1_000_000}
        self.check("need_info", None, "MISSING_DOCS", docs_submitted=["CCCD"], **broke)
        self.check("reject", None, "AGE", docs_submitted=[], age=80, **broke)
        self.check("need_info", None, "MISSING_DEBT_DECLARATION", existing_debt_monthly=None)
        self.check("approve", "officer", "APPROVED", existing_debt_monthly=0)

    def test_dti_equal_to_cap_passes(self):
        payment = rules.figures(GOOD, 0.155).payment
        debt = 9_000_000 - payment  # đúng 45% của 20 triệu
        self.check("approve", "officer", "APPROVED", existing_debt_monthly=debt)
        self.check("reject", None, "DTI_EXCEEDED", existing_debt_monthly=debt + 1)

    def test_no_income(self):
        self.check("reject", None, "DTI_EXCEEDED", monthly_income=0)
        self.assertIsNone(rules.evaluate(replace(GOOD, monthly_income=0)).to_dict()["figures"])

    def test_policy_version_follows_submitted_date(self):
        at60 = {"age": 60}
        self.check("approve", "officer", "APPROVED", submitted_date="2025-03-31", **at60)
        self.check("reject", None, "AGE", submitted_date="2025-04-01", **at60)
        with self.assertRaises(ValueError):
            rules.evaluate(replace(GOOD, submitted_date="2023-12-31"))


class TestThresholdsMatchPolicies(unittest.TestCase):
    """Sửa văn bản chính sách mà quên sửa thresholds.json (hoặc ngược lại) thì trượt ở đây."""

    @classmethod
    def setUpClass(cls):
        cls.docs = {(d.doc_id, d.version): d for d in load_all_policies(ROOT / "data/policies")}
        cls.table = json.loads(rules.THRESHOLDS.read_text(encoding="utf-8"))

    def test_versions_and_dates(self):
        for doc, versions in self.table.items():
            self.assertEqual({v["version"] for v in versions}, {ver for d, ver in self.docs if d == doc}, doc)
            for v in versions:
                d = self.docs[doc, v["version"]]
                self.assertEqual((v["from"], v["to"]), (str(d.effective_date), str(d.expiry_date) if d.expiry_date else None), doc)

    def test_cp01(self):
        for v in self.table["CP-01"]:
            text = (next((ROOT / "data/policies").glob(f"CP-01_{v['version']}_*.md"))).read_text(encoding="utf-8")
            pair = lambda pattern: [int(x) for x in re.search(pattern, text).groups()]  # noqa: E731
            self.assertEqual(v["age"], pair(r"từ (\d+) đến (\d+) tuổi"))
            self.assertEqual([n // 1_000_000 for n in v["amount"]], pair(r"từ (\d+) triệu đồng đến (\d+) triệu đồng"))
            self.assertEqual(v["term_months"], pair(r"từ (\d+) tháng đến (\d+) tháng"))
            self.assertEqual([v["max_dti_percent"]], pair(r"tối đa được phép là \*\*(\d+)%"))

    def test_cp03_rates(self):
        text = next((ROOT / "data/policies").glob("CP-03_v1_*.md")).read_text(encoding="utf-8")
        for r in self.table["CP-03"][0]["rates"]:
            self.assertRegex(text, rf"{r['up_to_months']} tháng[^\n]*{str(r['percent']).replace('.', '[.,]')}")

    def test_cp04(self):
        text = next((ROOT / "data/policies").glob("CP-04_v1_*.md")).read_text(encoding="utf-8")
        low, high = map(int, re.search(r"trên (\d+) triệu đến (\d+) triệu đồng", text).groups())
        self.assertEqual((self.table["CP-04"][0]["officer_max"], self.table["CP-04"][0]["manager_max"]), (low * 10**6, high * 10**6))


if __name__ == "__main__":
    unittest.main()
