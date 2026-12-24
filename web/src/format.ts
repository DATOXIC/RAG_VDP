import type { Figures, HumanDecision, Role, Status, Step, View } from "./api";

export const vnd = (n: number) => new Intl.NumberFormat("vi-VN").format(n) + " đ";
export const day = (iso: string) => iso.slice(0, 10).split("-").reverse().join("/");
export const time = (iso: string) => {
  const d = new Date(iso), two = (n: number) => String(n).padStart(2, "0");
  return `${two(d.getDate())}/${two(d.getMonth() + 1)} ${two(d.getHours())}:${two(d.getMinutes())}`;
};

export const DECISION: Record<HumanDecision, string> = {
  approve: "Duyệt", reject: "Từ chối", escalate: "Chuyển cấp trên", need_info: "Cần bổ sung", reopen: "Mở lại",
};
export const ROLE: Record<Role, string> = {
  officer: "Chuyên viên", manager: "Trưởng phòng", council: "Hội đồng tín dụng", compliance: "Tuân thủ", admin: "Quản trị",
};
export const STATUS: Record<Status, string> = {
  draft: "Nháp", officer_review: "Chờ chuyên viên", need_info: "Cần bổ sung", manager_review: "Chờ trưởng phòng",
  council_review: "Chờ hội đồng", approved: "Đã duyệt", rejected: "Đã từ chối",
};
export const VIEW: Record<View, string> = {
  all: "Tất cả hồ sơ", mine: "Chờ tôi quyết định", with_officer: "Đang ở chuyên viên", unassigned: "Chưa ai nhận",
  need_info: "Cần bổ sung", draft: "Nháp", manager_review: "Chờ trưởng phòng", council_review: "Chờ hội đồng", done: "Đã có kết quả",
};
export const VIEWS: Partial<Record<Role, View[]>> = {
  officer: ["all", "mine", "need_info", "draft", "unassigned", "manager_review", "council_review", "done"],
  manager: ["all", "manager_review", "unassigned", "with_officer", "need_info", "council_review", "done"],
  council: ["all", "council_review", "done"],
};
export const ACTION: Record<string, string> = {
  view: "Xem hồ sơ", denied: "Bị từ chối xem", create: "Tạo hồ sơ", edit: "Sửa hồ sơ", submit: "Nộp hồ sơ",
  assign: "Phân công", run: "Chạy AI", question: "Hỏi AI về hồ sơ", decide: "Ra quyết định",
  doc_add: "Tải chứng từ", doc_view: "Mở chứng từ", doc_remove: "Gỡ chứng từ",
};
export const FIELD: Record<string, string> = {
  applicant_name: "họ tên", age: "tuổi", amount: "số tiền vay", term_months: "kỳ hạn", income_type: "nguồn thu nhập",
  monthly_income: "thu nhập chính", supplementary_income: "thu nhập phụ", existing_debt_monthly: "nợ đang trả",
  is_employee: "nhân viên FinCo", overdue_30d_12m: "nợ quá hạn", docs_submitted: "chứng từ", note: "ghi chú",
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
/** Chứng từ bắt buộc theo nguồn thu nhập (CP-02). */
export const REQUIRED = { salary: ["CCCD", "HDLD", "SK_LUONG_3T"], self_employed: ["CCCD", "DKKD", "SK_TK_6T"] };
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

/** Nội dung chính sách AI đã đọc trong lượt chạy, theo khóa "CP-01 v2". Mỗi đoạn chỉ giữ một lần. */
export function excerpts(steps: Step[]): Map<string, string> {
  const found = new Map<string, string>();
  for (const s of steps) {
    if (s.tool !== "search_policy" || isRefused(s)) continue;
    const parts = s.result.split(/^\[(CP-\d+ v\d+) · \d{4}-\d{2}-\d{2}\]$/m);
    for (let i = 1; i < parts.length; i += 2) {
      const text = parts[i + 1].trim(), old = found.get(parts[i]);
      if (!old?.includes(text)) found.set(parts[i], old ? `${old}\n\n${text}` : text);
    }
  }
  return found;
}

export const isRefused = (s: Step) => s.result.startsWith("Error");

/** Các con số trong lần calc_dti thành công cuối cùng. */
export function figures(steps: Step[]): Figures | null {
  const text = steps.findLast((s) => s.tool === "calc_dti" && !isRefused(s))?.result ?? "";
  const amount = (label: string) => Number(text.match(new RegExp(`^- ${label}.*?: ([\\d,]+) VNĐ`, "m"))?.[1].replaceAll(",", "") ?? NaN);
  const f = {
    payment: amount("Khoản trả hàng tháng"), income: amount("Thu nhập đủ điều kiện"), debt: amount("Nghĩa vụ nợ hiện tại"),
    total: amount("Tổng nghĩa vụ nợ"), ratio: Number(text.match(/\(DTI\): [\d.]+ \(([\d.]+)%\)/)?.[1] ?? NaN),
  };
  return Object.values(f).every(Number.isFinite) ? f : null;
}

/** Dung lượng tệp: "820 KB", "1,2 MB". */
export const fileSize = (bytes: number) =>
  bytes < 1_000_000 ? `${Math.max(1, Math.round(bytes / 1000))} KB` : `${new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 1 }).format(bytes / 1_000_000)} MB`;

export const percent = (n: number) => new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 }).format(n) + "%";
/** Hai chữ cái đầu của phần tên đệm và tên: "Nguyễn Minh An" thành "MA". */
export const initials = (name: string) => name.trim().split(/\s+/).slice(-2).map((w) => w[0]).join("").toUpperCase();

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
