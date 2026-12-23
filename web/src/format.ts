import type { Decision, Step } from "./api";

export const vnd = (n: number) => new Intl.NumberFormat("vi-VN").format(n) + " đ";
export const day = (iso: string) => iso.slice(0, 10).split("-").reverse().join("/");
export const time = (iso: string) =>
  new Intl.DateTimeFormat("vi-VN", { hour: "2-digit", minute: "2-digit", day: "2-digit", month: "2-digit" }).format(new Date(iso));

export const DECISION: Record<Decision, string> = {
  approve: "Duyệt", reject: "Từ chối", escalate: "Chuyển cấp trên", need_info: "Cần bổ sung",
};
export const REASON: Record<string, string> = {
  APPROVED: "Đạt mọi điều kiện",
  AGE: "Ngoài độ tuổi quy định", OVERDUE: "Có nợ quá hạn", AMOUNT_RANGE: "Số tiền ngoài khoảng cho phép",
  TERM_RANGE: "Kỳ hạn ngoài khoảng cho phép", DTI_EXCEEDED: "Vượt trần nợ trên thu nhập",
  MISSING_DOCS: "Thiếu chứng từ", MISSING_DEBT_DECLARATION: "Chưa khai báo nợ hiện tại",
  ESCALATE_MANAGER: "Cần trưởng phòng duyệt", ESCALATE_COUNCIL: "Cần Hội đồng tín dụng duyệt",
  ESCALATE_EMPLOYEE: "Người vay là nhân viên FinCo",
};
export const DOC: Record<string, string> = {
  CCCD: "Căn cước công dân", HDLD: "Hợp đồng lao động", SK_LUONG_3T: "Sao kê lương 3 tháng",
  DKKD: "Đăng ký kinh doanh", SK_TK_6T: "Sao kê tài khoản 6 tháng",
};
export const FAILURE: Record<string, string> = {
  llm_busy: "Dịch vụ AI quá tải và đã thử lại nhiều lần. Hãy chạy lại sau vài phút.",
  llm_config: "Dịch vụ AI từ chối yêu cầu do cấu hình. Hãy báo quản trị viên kiểm tra khóa API.",
  too_large: "Nội dung vượt giới hạn của gói dịch vụ AI. Hãy báo quản trị viên.",
  no_result: "AI không đi tới kết luận. Hãy thẩm định thủ công hoặc chạy lại.",
  timeout: "Lượt chạy quá thời gian cho phép. Hãy chạy lại.",
  internal: "Hệ thống gặp lỗi khi chạy. Hãy chạy lại; nếu vẫn lỗi, báo quản trị viên.",
};

export type Source = { doc: string; version: string; from: string };

/** Các tài liệu trong kết quả search_policy, dòng đầu dạng "[CP-01 v2 · 2025-04-01]". */
export function sources(result: string): Source[] {
  return [...result.matchAll(/^\[(CP-\d+) (v\d+) · (\d{4}-\d{2}-\d{2})\]$/gm)].map(([, doc, version, from]) => ({ doc, version, from }));
}

/** Phần trăm DTI trong kết quả calc_dti: "(DTI): 0.4709 (47.09%)". */
export function dti(steps: Step[]): string | null {
  const hit = steps.findLast((s) => s.tool === "calc_dti" && !s.result.startsWith("Error"));
  return hit?.result.match(/\(DTI\): [\d.]+ \(([\d.]+)%\)/)?.[1].replace(".", ",") ?? null;
}

export function describe(step: Step): string {
  const a = step.args;
  switch (step.tool) {
    case "get_application": return `Đọc hồ sơ ${a.app_id}`;
    case "search_policy": return `Tra chính sách: ${a.query}`;
    case "calc_dti": return "Tính tỷ lệ nợ trên thu nhập";
    case "submit_decision": return "Ghi đề xuất";
    case "get_decision": return "Đọc lại đề xuất đã ghi";
    default: return step.tool;
  }
}
