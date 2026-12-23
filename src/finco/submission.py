"""Bài nộp của agent dựng từ trace: dùng chung cho agent lúc chạy thật và bộ chấm trong eval/."""

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Optional, Union

from finco.types import LogLine


@dataclass
class AgentSubmission:
    """Bài thi thực tế nộp về từ Agent thẩm định."""
    app_id: str
    decision: str                                 # Quyết định AI đưa ra
    reason: str                                   # Lời giải thích của AI
    cited_docs:     list[str] = field(default_factory=list) # Danh sách luật trích dẫn
    reason_codes: list[str] = field(default_factory=list)  # Mã lý do có cấu trúc (submit_decision)
    tool_calls: list[str] = field(default_factory=list) # Thứ tự các tool đã gọi
    calculated_dti: Optional[float] = None        # DTI mà AI tính được (nếu có)
    used_rate: Optional[float] = None             # Lãi suất AI dùng trong calc_dti


# ---------------------------------------------------------------------------
# CẦU NỐI: TRACE (LogLine / dòng jsonl) -> AgentSubmission
# LLM chỉ trả văn bản. Thứ đáng tin là những gì agent đã GỌI qua tool: tên tool, args (JSON đã
# parse ở biên tool) và kết quả tool (chuỗi do code format). Verifier chấm trên những thứ đó.
# ---------------------------------------------------------------------------
TraceStep = Union[LogLine, Mapping[str, Any]]
_DTI_LINE = re.compile(r"\(DTI\):\s*([0-9]*\.?[0-9]+)")


def _step_fields(step: TraceStep) -> tuple[str, dict, str]:
    """Lấy (tool, args, result) từ LogLine hoặc dict, chịu được dữ liệu thiếu/sai kiểu."""
    
    if isinstance(step, LogLine):
        tool, args, result = step.tool, step.args, step.result
    else:
        tool, args, result = step.get("tool"), step.get("args"), step.get("result")
    return (
        str(tool or ""),
        args if isinstance(args, dict) else {},
        result if isinstance(result, str) else "" if result is None else str(result),
    )


def _as_fraction(value: Optional[float]) -> Optional[float]:
    """15.5 (phần trăm) -> 0.155; 0.155 giữ nguyên. Cùng quy ước với tool calc_dti."""
    if value is None:
        return None
    return value / 100.0 if value > 1.0 else value


def _clean_codes(value: Any) -> list[str]:
    """Chuẩn hóa danh sách mã lý do: chuỗi đơn -> list, strip, viết hoa, bỏ trùng, giữ thứ tự."""
    
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(str(c).strip().upper() for c in value if str(c).strip()))


def submission_from_trace(app_id: str, steps: Iterable[TraceStep]) -> AgentSubmission:
    """Dựng bài nộp từ trace của MỘT hồ sơ.
    - Chỉ tính lời gọi tool THÀNH CÔNG (kết quả không bắt đầu bằng "Error:"): lời gọi lỗi không
      phải bằng chứng agent đã tra cứu / ghi / kiểm chứng.
    - submit_decision, get_decision, calc_dti phải đúng app_id đang chấm.
    - Quyết định, lý do, trích dẫn lấy từ args của lần submit_decision thành công cuối cùng.
    - DTI lấy từ kết quả calc_dti cuối (chuỗi do code sinh, không phải văn bản LLM); lãi suất
      lấy từ args agent truyền vào calc_dti.
    """
    
    target = app_id.strip().upper() # App_id muốn tìm
    tool_calls: list[str] = []
    submit_args: Optional[dict] = None
    dti: Optional[float] = None
    rate: Optional[float] = None

    for step in steps:
        tool, args, result = _step_fields(step)
        
        # "__answer__" là dòng ghi câu trả lời + usage cuối mỗi câu (không phải lời gọi tool).
        if not tool or tool.startswith("__") or result.lstrip().startswith("Error:"):
            continue

        if tool in ("submit_decision", "get_decision", "calc_dti"):
            if str(args.get("app_id", "")).strip().upper() != target:
                continue

        tool_calls.append(tool)

        if tool == "submit_decision":
            submit_args = args

        elif tool == "calc_dti":
            m = _DTI_LINE.search(result)
            if m:
                dti = float(m.group(1))
                try:
                    rate = _as_fraction(float(str(args.get("annual_rate")).strip().rstrip("%").strip().replace(",", ".")))
                except (TypeError, ValueError):
                    rate = None

    # Nếu Actor không submit
    if submit_args is None:
        return AgentSubmission(
            app_id=target, 
            decision="NONE", 
            reason="", 
            tool_calls=tool_calls,
            calculated_dti=dti, 
            used_rate=rate,
        )

    cited = submit_args.get("cited_docs")
    if isinstance(cited, str):
        cited = [cited]

    return AgentSubmission(
        app_id=target,
        decision=str(submit_args.get("decision", "")).strip().lower(),
        reason=str(submit_args.get("reason", "")).strip(),
        cited_docs=[str(c).strip() for c in cited if str(c).strip()] if isinstance(cited, list) else [],
        reason_codes=_clean_codes(submit_args.get("reason_codes")),
        tool_calls=tool_calls,
        calculated_dti=dti,
        used_rate=rate,
    )
