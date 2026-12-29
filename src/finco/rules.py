"""Bộ kiểm tra nghiệp vụ thẩm định bằng code thuần (không gọi LLM).

Triển khai đúng thứ tự 4 bước của CP-04 mục 2:
    1. Điều kiện loại trừ (CP-01 theo phiên bản ngày nộp, CP-06 nợ quá hạn) -> reject
    2. Chứng từ bắt buộc & khai báo nợ (CP-02, CP-05) -> need_info
    3. Lãi suất (CP-03) & tính DTI (CP-05, CP-01) -> reject nếu vượt trần
    4. Thẩm quyền phê duyệt (CP-04, CP-06 nhân viên FinCo) -> approve | escalate

Các ngưỡng chính sách được truyền qua `PolicyRules` (mặc định là `DEFAULT_POLICIES`
khớp `data/policies/CP-01` v1/v2, CP-02, CP-03, CP-04) để khi có bảng `policy_versions`
trong PostgreSQL có thể nạp động mà không phải sửa logic đánh giá.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal, Optional, Sequence

from finco.types import Application, REASON_CODES_BY_DECISION

DecisionKind = Literal["approve", "reject", "escalate", "need_info"]
ApproverRole = Literal["officer", "manager", "council"]
CrossCheckStatus = Literal["match", "code_mismatch", "decision_mismatch"]

APPROVER_ROLES: tuple[str, ...] = ("officer", "manager", "council")
ALL_ROLES: tuple[str, ...] = ("officer", "manager", "council", "compliance", "admin")
_APPROVAL_RANK: dict[str, int] = {"officer": 1, "manager": 2, "council": 3}


@dataclass(frozen=True)
class RateTier:
    """Một bậc lãi suất cố định theo kỳ hạn vay (CP-03)."""

    min_months: int
    max_months: int
    annual_rate: float  # dạng thập phân, ví dụ 0.155 = 15.5%/năm


@dataclass(frozen=True)
class PolicyRules:
    """Tập ngưỡng cấu hình cho một phiên bản chính sách cho vay."""

    version: str
    effective_date: str  # YYYY-MM-DD (bao gồm)
    expiry_date: Optional[str]  # YYYY-MM-DD (bao gồm), None = còn hiệu lực
    min_age: int
    max_age: int
    min_amount: int
    max_amount: int
    min_term_months: int
    max_term_months: int
    max_dti: float
    officer_max_amount: int
    manager_max_amount: int
    salary_docs: tuple[str, ...]
    self_employed_docs: tuple[str, ...]
    rate_tiers: tuple[RateTier, ...]
    salary_main_weight: float = 1.0
    salary_supp_weight: float = 0.7
    self_employed_main_weight: float = 0.8
    self_employed_supp_weight: float = 0.5

    def required_docs_for(self, income_type: str) -> tuple[str, ...]:
        """Trả về danh sách mã chứng từ bắt buộc theo nhóm thu nhập (CP-02)."""
        if income_type == "salary":
            return self.salary_docs
        if income_type == "self_employed":
            return self.self_employed_docs
        raise ValueError(f"Loại thu nhập không hợp lệ: {income_type!r}.")

    def annual_rate_for(self, term_months: int) -> float:
        """Tra lãi suất cố định theo kỳ hạn vay (CP-03)."""
        for tier in self.rate_tiers:
            if tier.min_months <= term_months <= tier.max_months:
                return tier.annual_rate
        raise ValueError(f"Không có mức lãi suất cho kỳ hạn {term_months} tháng ở chính sách {self.version}.")


_CP03_RATES: tuple[RateTier, ...] = (
    RateTier(6, 12, 0.14),
    RateTier(13, 24, 0.155),
    RateTier(25, 36, 0.17),
    RateTier(37, 60, 0.185),
)

_SALARY_DOCS: tuple[str, ...] = ("CCCD", "HDLD", "SK_LUONG_3T")
_SELF_EMPLOYED_DOCS: tuple[str, ...] = ("CCCD", "DKKD", "SK_TK_6T")

DEFAULT_POLICIES: tuple[PolicyRules, ...] = (
    PolicyRules(
        version="v1",
        effective_date="2024-01-01",
        expiry_date="2025-03-31",
        min_age=22,
        max_age=60,
        min_amount=10_000_000,
        max_amount=800_000_000,
        min_term_months=6,
        max_term_months=60,
        max_dti=0.50,
        officer_max_amount=200_000_000,
        manager_max_amount=500_000_000,
        salary_docs=_SALARY_DOCS,
        self_employed_docs=_SELF_EMPLOYED_DOCS,
        rate_tiers=_CP03_RATES,
    ),
    PolicyRules(
        version="v2",
        effective_date="2025-04-01",
        expiry_date=None,
        min_age=22,
        max_age=58,
        min_amount=10_000_000,
        max_amount=700_000_000,
        min_term_months=6,
        max_term_months=48,
        max_dti=0.45,
        officer_max_amount=200_000_000,
        manager_max_amount=500_000_000,
        salary_docs=_SALARY_DOCS,
        self_employed_docs=_SELF_EMPLOYED_DOCS,
        rate_tiers=_CP03_RATES,
    ),
)


@dataclass(frozen=True)
class RuleResult:
    """Kết quả đánh giá thuần code cho một hồ sơ vay."""

    app_id: str
    policy_version: str
    decision: DecisionKind
    reason_codes: tuple[str, ...]
    cited_docs: tuple[str, ...]
    required_approver: Optional[ApproverRole] = None
    missing_docs: tuple[str, ...] = ()
    annual_rate: Optional[float] = None
    monthly_payment: Optional[int] = None
    qualified_income: Optional[int] = None
    dti: Optional[float] = None
    max_dti: Optional[float] = None


@dataclass(frozen=True)
class CrossCheckResult:
    """Kết quả so sánh chéo giữa đề xuất của AI và kết quả tính bằng luật cứng."""

    status: CrossCheckStatus
    rule_decision: DecisionKind
    ai_decision: str
    rule_codes: tuple[str, ...]
    ai_codes: tuple[str, ...]
    summary: str


@dataclass(frozen=True)
class GuardVerdict:
    """Kết quả kiểm tra hợp lệ khi con người bấm ra quyết định chính thức trên API."""

    allowed: bool
    reason: Optional[str] = None
    code: Optional[str] = None


def _parse_iso_date(value: str, field_name: str) -> date:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} không được để trống.")
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise ValueError(f"{field_name} phải đúng định dạng YYYY-MM-DD, nhận được {value!r}.") from exc


def resolve_policy(
    submitted_date: str,
    policies: Sequence[PolicyRules] = DEFAULT_POLICIES,
) -> PolicyRules:
    """Chọn phiên bản chính sách có hiệu lực tại `submitted_date`.

    Args:
        submitted_date: Ngày nộp hồ sơ dạng "YYYY-MM-DD".
        policies: Danh sách các phiên bản chính sách.

    Returns:
        Phiên bản `PolicyRules` khớp ngày nộp.

    Raises:
        ValueError: Nếu ngày nộp sai định dạng hoặc không có chính sách hiệu lực.
    """
    target = _parse_iso_date(submitted_date, "submitted_date")
    matches: list[PolicyRules] = []
    for policy in policies:
        start = _parse_iso_date(policy.effective_date, f"effective_date({policy.version})")
        end = _parse_iso_date(policy.expiry_date, f"expiry_date({policy.version})") if policy.expiry_date else None
        if target >= start and (end is None or target <= end):
            matches.append(policy)
    if not matches:
        raise ValueError(f"Không có phiên bản chính sách nào hiệu lực vào ngày {submitted_date}.")
    if len(matches) > 1:
        versions = ", ".join(p.version for p in matches)
        raise ValueError(f"Ngày {submitted_date} khớp nhiều phiên bản chính sách: {versions}.")
    return matches[0]


def _validate_application(app: Application) -> None:
    if not app.app_id or not app.app_id.strip():
        raise ValueError("app_id không được để trống.")
    if app.age < 0:
        raise ValueError(f"Tuổi không hợp lệ: {app.age}.")
    if app.amount < 0:
        raise ValueError(f"Số tiền vay không hợp lệ: {app.amount}.")
    if app.term_months < 0:
        raise ValueError(f"Kỳ hạn vay không hợp lệ: {app.term_months}.")
    if app.monthly_income < 0 or app.supplementary_income < 0:
        raise ValueError("Thu nhập không được là số âm.")
    if app.existing_debt_monthly is not None and app.existing_debt_monthly < 0:
        raise ValueError(f"Nghĩa vụ nợ hiện tại không được là số âm: {app.existing_debt_monthly}.")


def compute_dti_metrics(
    app: Application,
    policy: PolicyRules,
) -> tuple[float, int, int, float]:
    """Tính (annual_rate, monthly_payment, qualified_income, dti) theo CP-03 và CP-05.

    Raises:
        ValueError: Nếu thiếu khai báo nợ, thu nhập đủ điều kiện <= 0, hoặc kỳ hạn không hợp lệ.
    """
    if app.existing_debt_monthly is None:
        raise ValueError("Chưa khai báo nghĩa vụ nợ hiện tại, không thể tính DTI.")

    annual_rate = policy.annual_rate_for(app.term_months)
    if app.income_type == "salary":
        qualified_income = round(
            policy.salary_main_weight * app.monthly_income
            + policy.salary_supp_weight * app.supplementary_income
        )
    elif app.income_type == "self_employed":
        qualified_income = round(
            policy.self_employed_main_weight * app.monthly_income
            + policy.self_employed_supp_weight * app.supplementary_income
        )
    else:
        raise ValueError(f"Loại thu nhập không hợp lệ: {app.income_type!r}.")

    if qualified_income <= 0:
        raise ValueError(f"Thu nhập đủ điều kiện phải lớn hơn 0, tính được {qualified_income}.")

    monthly_rate = annual_rate / 12.0
    monthly_payment = round(app.amount * monthly_rate / (1.0 - (1.0 + monthly_rate) ** (-app.term_months)))
    dti = round((monthly_payment + app.existing_debt_monthly) / qualified_income, 4)
    return annual_rate, monthly_payment, qualified_income, dti


def evaluate(
    app: Application,
    policies: Sequence[PolicyRules] = DEFAULT_POLICIES,
) -> RuleResult:
    """Đánh giá một hồ sơ vay bằng luật cứng theo đúng thứ tự CP-04 mục 2.

    Args:
        app: Hồ sơ vay cần đánh giá.
        policies: Danh sách phiên bản chính sách (mặc định dùng `DEFAULT_POLICIES`).

    Returns:
        `RuleResult` chứa quyết định chuẩn, mã lý do, trích dẫn, cấp duyệt và các số liệu DTI (nếu tới bước 3).

    Raises:
        ValueError: Nếu dữ liệu đầu vào bất hợp lệ (số âm, ngày sai định dạng, loại thu nhập lạ...).
    """
    _validate_application(app)
    policy = resolve_policy(app.submitted_date, policies)
    cp01 = f"CP-01@{policy.version}"

    # Bước 1: Điều kiện loại trừ (CP-01, CP-06) -> reject
    exclusion_codes: list[str] = []
    if app.age < policy.min_age or app.age > policy.max_age:
        exclusion_codes.append("AGE")
    if app.amount < policy.min_amount or app.amount > policy.max_amount:
        exclusion_codes.append("AMOUNT_RANGE")
    if app.term_months < policy.min_term_months or app.term_months > policy.max_term_months:
        exclusion_codes.append("TERM_RANGE")
    if app.overdue_30d_12m:
        exclusion_codes.append("OVERDUE")

    if exclusion_codes:
        cited = [cp01]
        if "OVERDUE" in exclusion_codes:
            cited.append("CP-06")
        return RuleResult(
            app_id=app.app_id,
            policy_version=policy.version,
            decision="reject",
            reason_codes=tuple(exclusion_codes),
            cited_docs=tuple(cited),
        )

    # Bước 2: Chứng từ bắt buộc & khai báo nợ (CP-02, CP-05) -> need_info
    required_docs = policy.required_docs_for(app.income_type)
    submitted_docs = {d.strip() for d in app.docs_submitted if isinstance(d, str) and d.strip()}
    missing = tuple(doc for doc in required_docs if doc not in submitted_docs)

    need_info_codes: list[str] = []
    if missing:
        need_info_codes.append("MISSING_DOCS")
    if app.existing_debt_monthly is None:
        need_info_codes.append("MISSING_DEBT_DECLARATION")

    if need_info_codes:
        return RuleResult(
            app_id=app.app_id,
            policy_version=policy.version,
            decision="need_info",
            reason_codes=tuple(need_info_codes),
            cited_docs=(cp01, "CP-02"),
            missing_docs=missing,
        )

    # Bước 3: Lãi suất (CP-03) & DTI (CP-05, CP-01) -> reject nếu vượt trần
    annual_rate, monthly_payment, qualified_income, dti = compute_dti_metrics(app, policy)
    if dti > policy.max_dti:
        return RuleResult(
            app_id=app.app_id,
            policy_version=policy.version,
            decision="reject",
            reason_codes=("DTI_EXCEEDED",),
            cited_docs=(cp01, "CP-02", "CP-03", "CP-05"),
            annual_rate=annual_rate,
            monthly_payment=monthly_payment,
            qualified_income=qualified_income,
            dti=dti,
            max_dti=policy.max_dti,
        )

    # Bước 4: Thẩm quyền phê duyệt (CP-04, CP-06) -> approve | escalate
    escalate_codes: list[str] = []
    if app.is_employee:
        escalate_codes.append("ESCALATE_EMPLOYEE")
    if app.amount > policy.manager_max_amount:
        escalate_codes.append("ESCALATE_COUNCIL")
    elif app.amount > policy.officer_max_amount:
        escalate_codes.append("ESCALATE_MANAGER")

    cited_step4 = [cp01, "CP-02", "CP-03", "CP-05", "CP-04"]
    if app.is_employee:
        cited_step4.append("CP-06")

    if escalate_codes:
        approver: ApproverRole = "council" if (app.is_employee or app.amount > policy.manager_max_amount) else "manager"
        return RuleResult(
            app_id=app.app_id,
            policy_version=policy.version,
            decision="escalate",
            reason_codes=tuple(escalate_codes),
            cited_docs=tuple(cited_step4),
            required_approver=approver,
            annual_rate=annual_rate,
            monthly_payment=monthly_payment,
            qualified_income=qualified_income,
            dti=dti,
            max_dti=policy.max_dti,
        )

    return RuleResult(
        app_id=app.app_id,
        policy_version=policy.version,
        decision="approve",
        reason_codes=("APPROVED",),
        cited_docs=tuple(cited_step4),
        required_approver="officer",
        annual_rate=annual_rate,
        monthly_payment=monthly_payment,
        qualified_income=qualified_income,
        dti=dti,
        max_dti=policy.max_dti,
    )


def compare_with_ai(
    rule: RuleResult,
    ai_decision: str,
    ai_reason_codes: Sequence[str],
) -> CrossCheckResult:
    """So sánh chéo kết quả của AI với kết quả luật cứng (PLAN_NANG_CAP mục 7)."""
    norm_decision = ai_decision.strip().lower()
    norm_codes = tuple(dict.fromkeys(c.strip().upper() for c in ai_reason_codes if isinstance(c, str) and c.strip()))

    if norm_decision != rule.decision:
        return CrossCheckResult(
            status="decision_mismatch",
            rule_decision=rule.decision,
            ai_decision=norm_decision,
            rule_codes=rule.reason_codes,
            ai_codes=norm_codes,
            summary=(
                f"AI đề xuất '{norm_decision}' ({', '.join(norm_codes) or 'không có mã'}), "
                f"nhưng luật cứng xác định '{rule.decision}' ({', '.join(rule.reason_codes)})."
            ),
        )

    if set(norm_codes) != set(rule.reason_codes):
        return CrossCheckResult(
            status="code_mismatch",
            rule_decision=rule.decision,
            ai_decision=norm_decision,
            rule_codes=rule.reason_codes,
            ai_codes=norm_codes,
            summary=(
                f"Cùng quyết định '{rule.decision}', nhưng AI ghi mã ({', '.join(norm_codes) or 'trống'}) "
                f"khác luật cứng ({', '.join(rule.reason_codes)})."
            ),
        )

    return CrossCheckResult(
        status="match",
        rule_decision=rule.decision,
        ai_decision=norm_decision,
        rule_codes=rule.reason_codes,
        ai_codes=norm_codes,
        summary="Đề xuất của AI khớp hoàn toàn với kết quả kiểm tra bằng luật.",
    )


def validate_human_decision(
    rule: RuleResult,
    actor_role: str,
    decision: str,
) -> GuardVerdict:
    """Chốt chặn cứng ở tầng API khi con người ghi quyết định chính thức.

    Quy tắc bắt buộc (CP-04, CP-06, PLAN_NANG_CAP mục 3):
    - Chỉ `officer`, `manager`, `council` được ra quyết định tín dụng.
    - Không cấp nào được `approve` nếu hồ sơ bị luật từ chối (`reject`, gồm vượt trần DTI)
      hoặc thiếu thông tin/chứng từ (`need_info`).
    - Khi `approve`, vai trò người duyệt phải đủ thẩm quyền theo `rule.required_approver`.
    - `council` là cấp cao nhất nên không thể `escalate` lên cấp cao hơn.
    """
    role = actor_role.strip().lower()
    clean_decision = decision.strip().lower()

    if role not in _APPROVAL_RANK:
        return GuardVerdict(False, f"Vai trò '{actor_role}' không có thẩm quyền ra quyết định tín dụng.", "role_forbidden")

    if clean_decision not in REASON_CODES_BY_DECISION:
        return GuardVerdict(False, f"Quyết định '{decision}' không hợp lệ.", "invalid_decision")

    if clean_decision == "approve":
        if rule.decision == "reject":
            return GuardVerdict(
                False,
                f"Không cấp nào được duyệt hồ sơ vi phạm điều kiện từ chối ({', '.join(rule.reason_codes)}).",
                "rule_violation",
            )
        if rule.decision == "need_info":
            return GuardVerdict(
                False,
                f"Không thể duyệt hồ sơ khi còn thiếu thông tin/chứng từ ({', '.join(rule.reason_codes)}).",
                "rule_violation",
            )
        if rule.required_approver is None or _APPROVAL_RANK[role] < _APPROVAL_RANK[rule.required_approver]:
            return GuardVerdict(
                False,
                f"Vai trò '{role}' không đủ thẩm quyền duyệt hồ sơ này (cần tối thiểu '{rule.required_approver}').",
                "insufficient_authority",
            )

    if clean_decision == "escalate" and role == "council":
        return GuardVerdict(False, "Hội đồng tín dụng là cấp cao nhất, không thể chuyển cấp tiếp.", "cannot_escalate")

    return GuardVerdict(True)
