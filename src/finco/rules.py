"""Xét hồ sơ bằng luật thuần, không dùng AI, theo đúng thứ tự CP-04 mục 2.

Dùng để kiểm tra chéo đề xuất của AI và để chặn quyết định sai thẩm quyền. Các ngưỡng nằm ở
data/policies/thresholds.json theo phiên bản; tests/test_rules.py đối chiếu file đó với văn bản chính sách.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from finco.types import Application

THRESHOLDS = Path(__file__).resolve().parents[2] / "data" / "policies" / "thresholds.json"
LEVELS = ("officer", "manager", "council")  # thấp tới cao

# CP-02 mục 2.3 và 3.3
REQUIRED_DOCS = {
    "salary": ("CCCD", "HDLD", "SK_LUONG_3T"),
    "self_employed": ("CCCD", "DKKD", "SK_TK_6T"),
}
DOC_NAMES = {"CCCD": "căn cước công dân", "HDLD": "hợp đồng lao động", "SK_LUONG_3T": "sao kê lương 3 tháng",
             "DKKD": "đăng ký kinh doanh", "SK_TK_6T": "sao kê tài khoản 6 tháng"}


@dataclass(frozen=True)
class Figures:
    payment: int  # trả góp khoản mới mỗi tháng
    income: int   # thu nhập đủ điều kiện
    debt: int     # nợ đang trả mỗi tháng

    @property
    def total(self) -> int:
        return self.payment + self.debt


@dataclass(frozen=True)
class RuleResult:
    decision: str                   # quyết định đúng ở bước của chuyên viên
    reason_codes: list[str]
    summary: str
    cited_docs: list[str]
    level: Optional[str] = None     # cấp được duyệt; None = hồ sơ không đạt điều kiện, không cấp nào được duyệt
    figures: Optional[Figures] = None
    max_dti_percent: Optional[int] = None
    missing_docs: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        f = self.figures
        return {
            "decision": self.decision, "reason_codes": self.reason_codes, "summary": self.summary,
            "cited_docs": self.cited_docs, "level": self.level, "max_dti_percent": self.max_dti_percent,
            "missing_docs": list(self.missing_docs),
            "figures": {"payment": f.payment, "income": f.income, "debt": f.debt, "total": f.total,
                        "ratio": round(f.total / f.income * 100, 2)} if f and f.income > 0 else None,
        }


@lru_cache(maxsize=1)
def _policies() -> dict[str, list[dict]]:
    return json.loads(THRESHOLDS.read_text(encoding="utf-8"))


def in_force(doc: str, day: str) -> dict:
    """Phiên bản của tài liệu có hiệu lực vào ngày nộp (YYYY-MM-DD)."""
    for v in _policies()[doc]:
        if v["from"] <= day and (v["to"] is None or day <= v["to"]):
            return v
    raise ValueError(f"không có phiên bản {doc} nào hiệu lực ngày {day}")


def missing_docs(app: Application) -> list[str]:
    """Chứng từ bắt buộc còn thiếu. Loại thu nhập lạ thì báo lỗi, không coi là đủ."""
    if app.income_type not in REQUIRED_DOCS:
        raise ValueError(f"loại thu nhập '{app.income_type}' chưa có quy định chứng từ")
    return [d for d in REQUIRED_DOCS[app.income_type] if d not in app.docs_submitted]


def figures(app: Application, annual_rate: float) -> Figures:
    """Các con số của DTI theo CP-05. annual_rate dạng 0.17; hồ sơ phải đã khai báo nợ."""
    main, extra = (1.0, 0.7) if app.income_type == "salary" else (0.8, 0.5)
    r = annual_rate / 12
    return Figures(
        payment=round(app.amount * r / (1.0 - (1.0 + r) ** (-app.term_months))),
        income=round(main * app.monthly_income + extra * app.supplementary_income),
        debt=app.existing_debt_monthly)


def _million(n: int) -> str:
    return f"{n / 1_000_000:g}".replace(".", ",") + " triệu đồng"


def evaluate(app: Application) -> RuleResult:
    day = app.submitted_date
    cp01, cp04 = in_force("CP-01", day), in_force("CP-04", day)
    cap = cp01["max_dti_percent"]

    def done(decision: str, found: list[tuple[str, str]], docs: tuple[str, ...], **extra: Any) -> RuleResult:
        return RuleResult(decision=decision, reason_codes=[c for c, _ in found], summary=" ".join(t for _, t in found),
                          cited_docs=[f"{d} {in_force(d, day)['version']}" for d in docs], max_dti_percent=cap, **extra)

    overdue_doc = ("CP-06",) if app.overdue_30d_12m else ()

    # Bước 1: điều kiện loại trừ
    found = []
    for code, label, value, (low, high), show in (
            ("AGE", "Tuổi", app.age, cp01["age"], str),
            ("AMOUNT_RANGE", "Số tiền vay", app.amount, cp01["amount"], _million),
            ("TERM_RANGE", "Kỳ hạn", app.term_months, cp01["term_months"], lambda n: f"{n} tháng")):
        if not low <= value <= high:
            found.append((code, f"{label} {show(value)} nằm ngoài khoảng {show(low)} đến {show(high)}."))
    if app.overdue_30d_12m:
        found.append(("OVERDUE", "Có nợ quá hạn trên 30 ngày trong 12 tháng gần nhất."))
    if found:
        return done("reject", found, ("CP-01", *overdue_doc))

    # Bước 2: chứng từ và thông tin
    missing = missing_docs(app)
    if missing:
        found.append(("MISSING_DOCS", f"Thiếu chứng từ: {', '.join(DOC_NAMES[d] for d in missing)}."))
    if app.existing_debt_monthly is None:
        found.append(("MISSING_DEBT_DECLARATION", "Chưa khai báo số tiền đang trả nợ mỗi tháng."))
    if found:
        return done("need_info", found, ("CP-01", "CP-02"), missing_docs=tuple(missing))

    # Bước 3: DTI. So sánh bằng số nguyên để không sai do làm tròn (CP-15 mục 6.4).
    rate = next(r["percent"] for r in in_force("CP-03", day)["rates"] if app.term_months <= r["up_to_months"])
    f = figures(app, rate / 100)
    if f.total * 100 > cap * f.income:
        text = f"DTI {f.total / f.income * 100:.2f}% vượt trần {cap}%.".replace(".", ",", 1) if f.income > 0 else "Không có thu nhập được tính."
        return done("reject", [("DTI_EXCEEDED", text)], ("CP-01", "CP-02", "CP-03", "CP-05"), figures=f)

    # Bước 4: thẩm quyền
    ok = f"Đạt mọi điều kiện, DTI {f.total / f.income * 100:.2f}% không vượt trần {cap}%.".replace(".", ",", 1)
    docs = ("CP-01", "CP-02", "CP-03", "CP-04", "CP-05")
    if app.is_employee:
        return done("escalate", [("ESCALATE_EMPLOYEE", ok + " Người vay là nhân viên FinCo nên Hội đồng tín dụng quyết định.")],
                    (*docs, "CP-06"), figures=f, level="council")
    if app.amount > cp04["manager_max"]:
        return done("escalate", [("ESCALATE_COUNCIL", f"{ok} Khoản vay trên {_million(cp04['manager_max'])} nên Hội đồng tín dụng quyết định.")],
                    docs, figures=f, level="council")
    if app.amount > cp04["officer_max"]:
        return done("escalate", [("ESCALATE_MANAGER", f"{ok} Khoản vay trên {_million(cp04['officer_max'])} nên Trưởng phòng quyết định.")],
                    docs, figures=f, level="manager")
    return done("approve", [("APPROVED", ok)], docs, figures=f, level="officer")
