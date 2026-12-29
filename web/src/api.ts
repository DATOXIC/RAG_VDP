import { useEffect, useState } from "react";
import { getToken, signIn } from "./auth";

export type Decision = "approve" | "reject" | "escalate" | "need_info";
export type HumanDecision = Decision | "reopen";
export type Role = "officer" | "manager" | "council" | "compliance" | "admin";
export type Status = "draft" | "officer_review" | "need_info" | "manager_review" | "council_review" | "approved" | "rejected";
export type RunStatus = "queued" | "running" | "succeeded" | "failed";

export type Me = {
  sub?: string;
  username: string;
  role: Role;
  email?: string | null;
  created_at?: string | null;
  last_seen_at?: string | null;
  stats?: { assigned_apps: number; decisions_made: number; ai_runs: number; questions_asked: number };
};
export type ApplicationRow = {
  app_id: string; applicant_name: string; amount: number; term_months: number; income_type: string;
  submitted_date: string; status: Status; assignee: string | null; run_id: string | null; run_status: RunStatus | null; decision: Decision | null;
};
export type RunSummary = {
  id: string; kind: "underwrite" | "question"; app_id: string | null; question: string | null; thread_id?: string | null; status: RunStatus;
  attempt: number; answer: string | null; error_code: string | null; created_at: string; started_at: string | null;
  finished_at: string | null;
};
export type ChatThread = {
  thread_id: string; title: string; last_at: string; turns: number; active: boolean;
};
export type PolicySummary = {
  doc_id: string; version: string; title: string; effective_date: string; expiry_date: string | null;
  owner: string; status: string; supersedes: string | null;
};
export type PolicyDetail = PolicySummary & { body: string };
export type Step = { seq: number; tool: string; args: Record<string, unknown>; result: string };
export type Run = RunSummary & {
  steps: Step[];
  recommendation: { decision: Decision; reason: string; cited_docs: string[]; reason_codes: string[] } | null;
};
/** Phần chuyên viên nhập. */
export type ApplicationData = {
  applicant_name: string; age: number; amount: number; term_months: number;
  income_type: "salary" | "self_employed"; monthly_income: number; supplementary_income: number;
  existing_debt_monthly: number | null; is_employee: boolean; overdue_30d_12m: boolean; note: string;
};
/** Tệp đang dùng của một chứng từ. */
export type DocumentFile = { id: string; code: string; content_type: string; size: number; uploaded_at: string; uploaded_by: string };
export type Figures = { payment: number; income: number; debt: number; total: number; ratio: number };
export type DecisionRecord = {
  id: number; decided_by_name: string; level: Level; decision: HumanDecision; to_status: Status; reason: string;
  differs: boolean; ai_decision: Decision | null; created_at: string;
};
export type Level = "officer" | "manager" | "council";
export type Application = ApplicationData & {
  app_id: string; product: string; submitted_date: string; status: Status; version: number; submitted_at: string;
  docs_submitted: string[]; documents: DocumentFile[]; assignee: string | null; mine: boolean; runs: RunSummary[]; decisions: DecisionRecord[];
  /** Kết quả tính bằng mã theo chính sách; null khi không có chính sách hiệu lực vào ngày nộp. */
  rule: { decision: Decision; reason_codes: string[]; summary: string; cited_docs: string[]; level: Level | null;
    max_dti_percent: number; missing_docs: string[]; figures: Figures | null } | null;
  ai: { run_id: string; decision: Decision; reason_codes: string[] } | null;
  check: "match" | "decision" | "codes" | "no_ai" | "no_rule";
  actions: { decide: { decision: HumanDecision; needs_reason: boolean }[]; escalate_to: Level | null; run: boolean; edit: boolean;
    claim: boolean; assign: boolean; blocked: string | null };
};
export type View = "all" | "mine" | "with_officer" | "unassigned" | "need_info" | "draft" | "manager_review" | "council_review" | "done";
export type LogEntry = {
  id: number; at: string; actor: string; actor_role: Role; action: string; app_id: string;
  detail: { to?: string; code?: string; decision?: HumanDecision; differs?: boolean; first?: boolean; fields?: string[] };
};

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export async function api<T>(path: string, init: { method?: string; body?: unknown; file?: Blob; key?: string } = {}): Promise<T> {
  const token = await getToken();
  let res: Response;
  try {
    res = await fetch("/api" + path, {
      method: init.method ?? "GET",
      headers: {
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(init.body ? { "Content-Type": "application/json" } : {}),
        ...(init.key ? { "Idempotency-Key": init.key } : {}),
      },
      body: init.file ?? (init.body ? JSON.stringify(init.body) : undefined),
    });
  } catch {
    throw new ApiError(0, "Mất kết nối tới máy chủ. Kiểm tra mạng rồi thử lại.");
  }
  if (res.ok) return res.json();
  if (res.status === 401) await signIn();
  const detail = await res.json().then((b) => b.detail, () => null);
  throw new ApiError(res.status, typeof detail === "string" ? detail : "Máy chủ chưa xử lý được yêu cầu. Hãy thử lại sau ít phút.");
}

export const isActive = (s: RunStatus | null | undefined) => s === "queued" || s === "running";

/** Đọc một đường dẫn; đọc lại khi `path` hoặc `version` đổi. */
export function useGet<T>(path: string, version: unknown = 0) {
  const [state, set] = useState<{ path: string; data?: T; at?: number; error?: ApiError }>({ path });
  useEffect(() => {
    let live = true;
    api<T>(path).then(
      (data) => live && set({ path, data, at: Date.now() }),
      (error: ApiError) => live && set((s) => (s.path === path ? { ...s, error } : { path, error })),
    );
    return () => { live = false; };
  }, [path, version]);
  return state.path === path ? state : { path };
}

/** Theo dõi một lượt chạy tới khi xong. Mất mạng giữa chừng thì vẫn tiếp tục hỏi lại. */
export function useRun(id: string | null) {
  const [state, set] = useState<{ id: string | null; run?: Run; error?: ApiError }>({ id });
  useEffect(() => {
    if (!id) return;
    let timer: number | undefined;
    let live = true;
    const tick = async () => {
      try {
        const run = await api<Run>(`/runs/${id}`);
        if (!live) return;
        set({ id, run });
        if (isActive(run.status)) timer = window.setTimeout(tick, 2000);
      } catch (e) {
        if (!live) return;
        const error = e as ApiError;
        set((s) => ({ id, run: s.id === id ? s.run : undefined, error }));
        if (error.status === 0 || error.status >= 500) timer = window.setTimeout(tick, 5000);
      }
    };
    void tick();
    return () => { live = false; window.clearTimeout(timer); };
  }, [id]);
  return state.id === id ? state : { id };
}
