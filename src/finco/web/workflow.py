"""Ai được làm gì với một hồ sơ, và quyết định nào hợp lệ. Hàm thuần: không chạm DB, không gọi AI.

    draft ──nộp──> officer_review ──> approved | rejected | manager_review | council_review | need_info
    need_info ──bổ sung, nộp lại──> officer_review
    manager_review, council_review ──> approved | rejected | need_info (trưởng phòng còn chuyển được lên hội đồng)
    approved, rejected ──cấp cao hơn mở lại──> officer_review
"""

from __future__ import annotations

from typing import Any, Optional

from finco.rules import LEVELS, RuleResult

STAGE = {"officer_review": "officer", "manager_review": "manager", "council_review": "council"}
LEVEL_NAME = {"officer": "Chuyên viên", "manager": "Trưởng phòng", "council": "Hội đồng tín dụng"}
DECISIONS = ("approve", "reject", "need_info", "escalate", "reopen")
MIN_REASON = 10


class Denied(Exception):
    """Không có quyền (HTTP 403)."""


class Conflict(Exception):
    """Hồ sơ đang ở trạng thái khác (HTTP 409)."""


class Invalid(Exception):
    """Thiếu hoặc sai nội dung (HTTP 422)."""


def rank(level: str) -> int:
    return LEVELS.index(level)


def blocked_as_decider(user: str, role: str, app: dict, history: list[dict]) -> Optional[str]:
    """Vì sao người này không được quyết định hồ sơ ở trạng thái hiện tại; None = được."""
    level = STAGE.get(app["status"])
    if level is None:
        return "Hồ sơ không ở bước chờ quyết định."
    if role != level:
        return f"Hồ sơ đang chờ {LEVEL_NAME[level]} quyết định."
    if level == "officer":
        return None if app["assigned_to"] == user else "Hãy nhận hồ sơ trước khi xử lý."
    if app["assigned_to"] == user or any(d["decision"] == "escalate" and d["decided_by"] == user for d in history):
        return "Bạn đã xử lý hồ sơ này ở cấp dưới nên không được quyết định ở cấp trên."
    return None


def next_level(level: str, rule: Optional[RuleResult]) -> Optional[str]:
    """Cấp nhận hồ sơ khi chuyển lên: cấp luật yêu cầu, hoặc cấp kế trên nếu đã đủ thẩm quyền."""
    if rule is None or rule.level is None or level == LEVELS[-1]:
        return None
    return LEVELS[max(rank(level) + 1, rank(rule.level))]


def can_reopen(role: str, app: dict, history: list[dict]) -> bool:
    """CP-07 mục 3.1: chỉ cấp cao hơn cấp đã quyết định mới được cho sửa."""
    if app["status"] not in ("approved", "rejected") or role not in LEVELS or not history:
        return False
    return rank(role) > rank(history[-1]["level"])


def actions(user: str, role: str, app: dict, history: list[dict], rule: Optional[RuleResult], ai: Optional[dict]) -> dict[str, Any]:
    """Các thao tác giao diện được hiện. Máy chủ vẫn kiểm lại từng thao tác khi thực hiện."""
    blocked = blocked_as_decider(user, role, app, history)
    level = STAGE.get(app["status"])
    decide: list[str] = []
    if blocked is None and level:
        if rule and rule.level and rank(level) >= rank(rule.level):
            decide.append("approve")
        decide += ["reject", "need_info"]
        if next_level(level, rule):
            decide.append("escalate")
    if can_reopen(role, app, history):
        decide.append("reopen")
    return {
        "decide": [{"decision": d, "needs_reason": d == "reopen" or differs(d, level, rule, ai)} for d in decide],
        "escalate_to": next_level(level, rule) if "escalate" in decide else None,
        "run": blocked is None,
        "edit": app["status"] in ("draft", "need_info") and role == "officer" and app["assigned_to"] == user,
        "claim": role == "officer" and app["assigned_to"] is None and app["status"] not in ("approved", "rejected"),
        "assign": role == "manager" and app["status"] not in ("approved", "rejected"),
        "blocked": blocked if level and role == level else None,
    }


def expected(decision: Optional[str], level: str, rule: Optional[RuleResult]) -> Optional[str]:
    """Đề xuất viết cho bước chuyên viên, quy về cấp đang xét: "chuyển cấp trên" ở đúng cấp nhận nghĩa là "duyệt"."""
    if decision == "escalate" and rule and rule.level and rank(level) >= rank(rule.level):
        return "approve"
    return decision


def differs(decision: str, level: str, rule: Optional[RuleResult], ai: Optional[dict]) -> bool:
    """Quyết định của người có khác kết quả của luật hoặc khác đề xuất AI không."""
    if rule is None or decision != expected(rule.decision, level, rule):
        return True
    return ai is not None and decision != expected(ai["decision"], level, rule)


def compare(ai: Optional[dict], rule: Optional[RuleResult]) -> str:
    """So đề xuất AI với luật: match | decision (cảnh báo đỏ) | codes (cảnh báo vàng) | no_ai | no_rule."""
    if ai is None:
        return "no_ai"
    if rule is None:
        return "no_rule"
    if ai["decision"] != rule.decision:
        return "decision"
    return "match" if set(ai["reason_codes"]) == set(rule.reason_codes) else "codes"


def decide(*, user: str, role: str, app: dict, history: list[dict], rule: Optional[RuleResult], ai: Optional[dict],
           decision: str, reason: str) -> dict[str, Any]:
    """Kiểm tra một quyết định. Trả level, to_status, reason, differs; không hợp lệ thì ném lỗi."""
    reason = reason.strip()
    if decision == "reopen":
        if not can_reopen(role, app, history):
            raise Denied("Chỉ cấp cao hơn cấp đã quyết định mới được mở lại hồ sơ đã có kết quả.")
        if len(reason) < MIN_REASON:
            raise Invalid("Hãy nêu lý do mở lại hồ sơ.")
        return {"level": role, "to_status": "officer_review", "reason": reason, "differs": False}

    level = STAGE.get(app["status"])
    if level is None:
        raise Conflict("Hồ sơ không ở bước chờ quyết định.")
    if blocked := blocked_as_decider(user, role, app, history):
        raise Denied(blocked)

    if decision == "approve":
        if rule is None:
            raise Denied("Không có chính sách nào hiệu lực vào ngày nộp nên không thể duyệt.")
        if rule.level is None:
            raise Denied(f"Không cấp nào được duyệt hồ sơ này. {rule.summary}")
        if rank(level) < rank(rule.level):
            raise Denied(f"Vượt thẩm quyền: hồ sơ này do {LEVEL_NAME[rule.level]} duyệt.")
        to_status = "approved"
    elif decision == "escalate":
        target = next_level(level, rule)
        if target is None:
            raise Denied("Hồ sơ chưa đạt điều kiện hoặc đã ở cấp cao nhất nên không thể chuyển lên.")
        to_status = f"{target}_review"
    else:
        to_status = {"reject": "rejected", "need_info": "need_info"}[decision]

    other = differs(decision, level, rule, ai)
    if other and len(reason) < MIN_REASON:
        raise Invalid(f"Quyết định khác với đề xuất AI hoặc khác với kiểm tra theo chính sách. Hãy nêu lý do, ít nhất {MIN_REASON} ký tự.")
    # other = False thì chắc chắn có kết quả của luật để làm lý do mặc định.
    return {"level": level, "to_status": to_status, "reason": reason or rule.summary, "differs": other}
